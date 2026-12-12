import json

import httpx
import pytest

from brainmanager.ai.base import ProviderUnavailable
from brainmanager.ai.llamacpp import LlamaCppProvider
from brainmanager.core import chatmodelle


def provider(handler) -> LlamaCppProvider:
    p = LlamaCppProvider("http://bonsai.test")
    p._http = httpx.Client(base_url="http://bonsai.test", transport=httpx.MockTransport(handler))
    return p


def test_models_and_effort_levels_reach_the_server():
    seen = []

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "bonsai-2.5-27b"}]})
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"antwort": "ja"}', "reasoning_content": "..."}}]})
    p = provider(handler)
    listed = p.chat_models()
    assert "langsamer" in listed[0].pop("hinweis")
    assert listed == [{"modell": "bonsai-2.5-27b", "name": "Bonsai 2.5 27B", "sehen": False, "hoeren": False, "sprechen": False,
                       "aufwand": ["aus", "medium", "high"], "kontext": 8192}]
    schema = {"type": "object"}
    assert p.extract("Hallo", schema, instruction="Antworte.", model="bonsai-2.5-27b", document=False, effort="aus") == {"antwort": "ja"}
    p.extract("Hallo", schema, instruction="Antworte.", model="bonsai-2.5-27b", document=False, effort="medium")
    p.extract("Hallo", schema, instruction="Antworte.", model="bonsai-2.5-27b", document=False, effort="high")
    off, medium, high = seen
    assert off["chat_template_kwargs"] == {"enable_thinking": False} and "reasoning_effort" not in off and off["max_tokens"] == 2000
    assert medium["chat_template_kwargs"] == {"enable_thinking": True} and medium["reasoning_effort"] == "medium" and medium["max_tokens"] == 700
    assert high["reasoning_effort"] == "xhigh" and high["max_tokens"] == 1400   # "hoch" ist die Vorgabe des Modells; je Stufe eine Grenze
    assert off["response_format"]["json_schema"]["schema"] == schema and off["messages"][0]["content"] == "Antworte."


def test_a_server_that_is_down_or_answers_nonsense_is_reported():
    def down(request):
        raise httpx.ConnectError("aus")
    with pytest.raises(ProviderUnavailable):
        provider(down).chat_models()
    assert provider(down).available() is False
    half = provider(lambda request: httpx.Response(200, json={"choices": [{"message": {"content": '{"antwort": "ab'}}]}))
    with pytest.raises(ProviderUnavailable, match="keine lesbare Antwort"):
        half.extract("x", {}, instruction="y", effort="high")


class Local:
    name, is_cloud = "ollama", False

    def chat_models(self):
        return [{"modell": "qwen3.5:4b", "sehen": True, "aufwand": ["aus", "an"]}]


def test_catalog_lists_the_second_local_model_or_says_why_not():
    chatmodelle.reset_cache()
    up = provider(lambda request: httpx.Response(200, json={"data": [{"id": "bonsai-2.5-27b"}]}))
    found = chatmodelle.catalog(Local(), None, ocr=False, cloud_ready=False, more_local=(up,))
    assert [m["id"] for m in found["modelle"]] == ["ollama:qwen3.5:4b", "llamacpp:bonsai-2.5-27b"] and found["standard"] == "ollama:qwen3.5:4b"
    bonsai = found["modelle"][1]
    assert bonsai["ort"] == "lokal" and [level["wert"] for level in bonsai["faehigkeiten"]["aufwand"]] == ["aus", "medium", "high"]
    assert "langsamer" in bonsai["hinweis"] and bonsai["faehigkeiten"]["bilder"] == 0

    def down(request):
        raise httpx.ConnectError("aus")
    chatmodelle.reset_cache()
    missing = chatmodelle.catalog(Local(), None, ocr=False, cloud_ready=False, more_local=(provider(down),))
    assert [m["id"] for m in missing["modelle"]] == ["ollama:qwen3.5:4b"]
    assert missing["gesperrt"] == [{"name": "Weitere lokale Modelle", "grund": "der llama.cpp-Server läuft nicht"}]
    up._http = httpx.Client(base_url="http://bonsai.test", transport=httpx.MockTransport(down))   # lief schon einmal: Die Auswahl nennt, was fehlt
    chatmodelle.reset_cache()
    assert chatmodelle.catalog(Local(), None, ocr=False, cloud_ready=False, more_local=(up,))["gesperrt"][0]["name"] == "Bonsai 2.5 27B"
    chatmodelle.reset_cache()


def test_vision_and_sleep_are_read_from_the_server():
    def handler(request):
        if request.url.path == "/props":
            return httpx.Response(200, json={"modalities": {"vision": True}, "is_sleeping": True})
        return httpx.Response(200, json={"data": [{"id": "bonsai-2.5-27b"}]})
    p = provider(handler)
    assert p.chat_models()[0]["sehen"] is True and p.sleeping() is True
    chatmodelle.reset_cache()
    entry = chatmodelle.catalog(Local(), None, ocr=False, cloud_ready=False, more_local=(p,))["modelle"][1]
    assert entry["faehigkeiten"]["bilder_art"] == "sehen" and entry["hinweis"].startswith("Sieht angehängte Bilder direkt.")
    chatmodelle.reset_cache()


def test_the_router_reads_each_task_with_its_model_and_alone_on_the_card():
    from contextlib import contextmanager

    from brainmanager.ai.base import DataClass
    from brainmanager.ai.router import AIRouter
    calls, held = [], []

    class Fake:
        is_cloud = False

        def __init__(self, name):
            self.name = name

        def extract(self, text, schema, *, instruction, model=None):
            calls.append((self.name, model, list(held)))
            return {}
    local, other = Fake("ollama"), Fake("llamacpp")
    router = AIRouter(local=local)
    router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY)

    @contextmanager
    def exclusive(provider, model):
        held.append((provider.name, model))
        yield
        held.pop()
    router.exclusive = exclusive
    router.reader = lambda task: {"briefe": (other, "qwen4-35b"), "mails": (local, "gemma4:e4b")}.get(task)
    for task in ("briefe", "mails", "vertraege", ""):
        router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY, task=task)
    assert calls == [("ollama", None, []), ("llamacpp", "qwen4-35b", [("llamacpp", "qwen4-35b")]),
                     ("ollama", "gemma4:e4b", [("ollama", "gemma4:e4b")]), ("ollama", None, [("ollama", None)]),
                     ("ollama", None, [("ollama", None)])]
    assert held == []


ROUTED = {"data": [
    {"id": "gemma4-26b-a4b", "status": {"value": "unloaded", "args": ["llama-server.exe", "--model", "g.gguf"]}},
    {"id": "qwen4-35b", "status": {"value": "loaded", "args": ["llama-server.exe", "--model", "q.gguf", "--mmproj", "q-mm.gguf"]}},
    {"id": "neu-9b", "status": {"value": "loading", "args": []}}]}


def test_a_server_in_router_mode_offers_all_its_models_and_unloads_on_request():
    posted = []

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json=ROUTED)
        posted.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"success": True})
    p = provider(handler)
    models = {m["modell"]: m for m in p.chat_models()}
    assert list(models) == ["gemma4-26b-a4b", "qwen4-35b", "neu-9b"]   # auch die nicht geladenen
    assert models["qwen4-35b"]["name"] == "Qwen 4 35B" and models["qwen4-35b"]["sehen"] is True   # Bildteil steht im Aufruf
    assert models["gemma4-26b-a4b"]["sehen"] is False and models["qwen4-35b"]["aufwand"] == ["aus", "medium", "high"]
    assert models["gemma4-26b-a4b"]["aufwand"] == ["aus"] and models["neu-9b"]["aufwand"] == ["aus"]   # nicht gemessen: ohne Nachdenken
    assert models["neu-9b"]["name"] == "neu-9b" and "llama.cpp-Server" in models["neu-9b"]["hinweis"]   # unbekanntes Modell: trotzdem waehlbar
    p.unload(keep="qwen4-35b")
    assert posted == [("/models/unload", {"model": "neu-9b"})]
    posted.clear()
    p.unload()
    assert [body["model"] for _, body in posted] == ["qwen4-35b", "neu-9b"]
    alone = provider(lambda request: httpx.Response(200, json={"data": [{"id": "bonsai-2.5-27b"}]}))
    alone.unload()   # ein Server mit nur einem Modell kennt das nicht: nichts passiert, kein Fehler


def test_the_group_sends_each_request_to_the_server_that_has_the_model():
    from brainmanager.ai.llamacpp import LlamaCppGroup
    asked = []

    def server(host, names):
        def handler(request):
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": name, "status": {"value": "loaded", "args": []}} for name in names]})
            asked.append((host, request.url.path, json.loads(request.content).get("model")))
            return httpx.Response(200, json={"success": True, "choices": [{"message": {"content": '{"antwort": "ja"}'}}]})
        p = LlamaCppProvider(f"http://{host}")
        p._http = httpx.Client(base_url=f"http://{host}", transport=httpx.MockTransport(handler))
        return p

    def down(request):
        raise httpx.ConnectError("aus")
    assert LlamaCppGroup.from_urls(" ") is None and len(LlamaCppGroup.from_urls("http://a:1, http://b:2").servers) == 2
    off = LlamaCppProvider("http://aus")
    off._http = httpx.Client(base_url="http://aus", transport=httpx.MockTransport(down))
    group = LlamaCppGroup([server("gross", ["qwen4-35b", "gemma4-26b-a4b"]), off, server("bonsai", ["bonsai-2.5-27b"])])
    assert [m["modell"] for m in group.chat_models()] == ["qwen4-35b", "gemma4-26b-a4b", "bonsai-2.5-27b"]   # einer aus: die anderen bleiben
    assert group.extract("x", {}, instruction="y", model="bonsai-2.5-27b") == {"antwort": "ja"}
    assert group.extract("x", {}, instruction="y", model="qwen4-35b", document=False) == {"antwort": "ja"}
    assert asked == [("bonsai", "/v1/chat/completions", "bonsai-2.5-27b"), ("gross", "/v1/chat/completions", "qwen4-35b")]
    with pytest.raises(ProviderUnavailable, match="Kein llama.cpp-Server"):
        group.extract("x", {}, instruction="y", model="gibt-es-nicht")
    asked.clear()
    group.unload(keep="qwen4-35b")   # alle anderen geben die Grafikkarte frei, auch auf dem anderen Server
    assert asked == [("gross", "/models/unload", "gemma4-26b-a4b"), ("bonsai", "/models/unload", "bonsai-2.5-27b")]
    with pytest.raises(ProviderUnavailable):
        LlamaCppGroup([off]).chat_models()


def test_only_one_local_model_holds_the_graphics_card():
    from brainmanager.ai.grafikkarte import Grafikkarte
    done = []

    class Ollama:
        def unload(self):
            done.append("ollama entladen")

    class Servers:
        def unload(self, keep=""):
            done.append(f"server entladen ausser {keep!r}")
    ollama, servers = Ollama(), Servers()
    card = Grafikkarte(ollama, servers)
    with card.use(servers, "qwen4-35b"):
        with card.use(servers, "qwen4-35b"):   # dieselbe Anfrage darf noch einmal hinein (zweiter Anlauf)
            pass
    with card.use(ollama, "gemma4:e4b"):
        pass
    with card.use(object()):   # Online-Modelle belegen die Karte nicht
        pass
    assert done == ["ollama entladen", "server entladen ausser 'qwen4-35b'", "ollama entladen", "server entladen ausser 'qwen4-35b'",
                    "server entladen ausser ''"]
    with Grafikkarte(ollama, None).use(ollama):   # ohne llama.cpp-Server gibt es nichts zu raeumen
        pass
    assert len(done) == 5


def test_foreign_script_in_an_answer_is_asked_again_and_removed_if_it_stays():
    from brainmanager.ai import schrift
    assert schrift.foreign({"a": "Bitte bis 15.01. zahlen", "b": ["über", "Straße", "€ 12,50 – „so“"]}) == set()
    assert schrift.foreign({"a": "Die Frist 截止 endet", "b": [{"c": "Привет"}]}, given="Absender: Привет GmbH") == {"截", "止"}
    assert schrift.strip({"a": "Die Frist 截止 endet 。", "n": 3, "b": ["ok"]}, {"截", "止", "。"}) == {"a": "Die Frist endet", "n": 3, "b": ["ok"]}
    answers = ['{"antwort": "Die Frist 截止日期 endet am 15.01."}', '{"antwort": "Die Frist endet am 15.01."}']
    seen = []

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen4-35b"}]})
        seen.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": answers[min(len(seen), len(answers)) - 1]}}]})
    p = provider(handler)
    assert p.extract("Brief", {}, instruction="Lies.", model="qwen4-35b", document=False) == {"antwort": "Die Frist endet am 15.01."}
    assert len(seen) == 2 and "fremden Schriftzeichen" in seen[1] and "fremden Schriftzeichen" not in seen[0]
    answers[1] = answers[0]   # auch der zweite Anlauf rutscht aus: Die Zeichen kommen heraus
    seen.clear()
    assert p.extract("Brief", {}, instruction="Lies.", model="qwen4-35b", document=False) == {"antwort": "Die Frist endet am 15.01."}
    seen.clear()   # stehen die Zeichen im Schreiben selbst, ist es kein Ausrutscher
    assert p.extract("Betreff: 截止日期", {}, instruction="Lies.", model="qwen4-35b") == {"antwort": "Die Frist 截止日期 endet am 15.01."}
    assert len(seen) == 1


def test_qwen4_thinks_within_a_budget_the_server_enforces():
    sent = []

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen4-35b"}]})
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"antwort": "19.12."}', "reasoning_content": "14 Tage ab Zugang"}}]})
    p = provider(handler)
    assert p.extract("Brief", {}, instruction="Lies.", model="qwen4-35b", effort="medium") == {"antwort": "19.12."}
    assert p.extract("Brief", {}, instruction="Lies.", model="qwen4-35b", effort="high") == {"antwort": "19.12."}
    assert p.extract("Brief", {}, instruction="Lies.", model="qwen4-35b") == {"antwort": "19.12."}
    assert p.extract("Brief", {}, instruction="Lies.", model="gemma4-26b-a4b", effort="high") == {"antwort": "19.12."}   # kennt keine Stufe: ohne
    medium, high, off, unknown = sent
    assert medium["chat_template_kwargs"] == {"enable_thinking": True} and medium["thinking_budget_tokens"] == 300 and medium["max_tokens"] == 2300
    assert "reasoning_effort" not in medium   # das lehnt der Server bei diesem Modell ab
    assert high["thinking_budget_tokens"] == 1000 and high["max_tokens"] == 3000
    for plain in (off, unknown):
        assert plain["chat_template_kwargs"] == {"enable_thinking": False} and "thinking_budget_tokens" not in plain and plain["max_tokens"] == 2000


class _Clock:
    """Eine Uhr zum Vorstellen: sleep() laesst die Zeit vergehen und merkt sich, wie lange gewartet wurde."""
    def __init__(self):
        self.now, self.slept = 1000.0, 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.slept += seconds


def _card(minutes=5):
    from brainmanager.ai.grafikkarte import Grafikkarte
    done, clock = [], _Clock()

    class Ollama:
        chat_model = "qwen3.5:4b"

        def unload(self):
            done.append("ollama entladen")

    class Servers:
        def unload(self, keep=""):
            done.append(f"server entladen ausser {keep!r}")
    ollama, servers = Ollama(), Servers()
    return Grafikkarte(ollama, servers, ready=lambda: minutes * 60.0, clock=clock, sleep=clock.sleep), ollama, servers, clock, done


def test_background_work_waits_while_the_model_of_the_conversation_stands_ready():
    card, ollama, servers, clock, done = _card(minutes=5)
    with card.use(servers, "qwen4-35b", talk=True):   # eine Antwort im Gespraech
        clock.now += 20
    done.clear()
    clock.now += 60   # eine Minute spaeter will der Hintergrund Mails mit einem anderen Modell lesen
    with card.background():
        assert card.waiting() == 0
        with card.use(ollama, "gemma4:e4b"):
            waited = clock.slept
    assert 239 <= waited <= 241 and done == ["server entladen ausser ''"]   # er wartet die restlichen vier Minuten, erst dann wird entladen
    # dasselbe Modell wie das Gespraech: kein Warten, es ist ja geladen
    with card.use(servers, "qwen4-35b", talk=True):
        pass
    clock.slept = 0.0
    with card.background(), card.use(servers, "qwen4-35b"):
        pass
    assert clock.slept == 0.0
    # was du selbst anstoesst (kein Hintergrund), wartet nie
    with card.use(ollama, "gemma4:e4b"):
        pass
    assert clock.slept == 0.0
    # Bereitzeit 0: Der Hintergrund wartet nicht
    card, ollama, servers, clock, done = _card(minutes=0)
    with card.use(servers, "qwen4-35b", talk=True):
        pass
    with card.background(), card.use(ollama, "gemma4:e4b"):
        pass
    assert clock.slept == 0.0


def test_waiting_background_work_says_how_long_and_a_new_question_extends_it():
    card, ollama, servers, clock, done = _card(minutes=2)
    with card.use(ollama, None, talk=True):   # Gespraech mit dem Standardmodell in Ollama (Laptop)
        pass
    seen = []
    real = clock.sleep

    def sleep(seconds):   # waehrend der Hintergrund wartet: nachsehen, was die Oberflaeche erfaehrt, und einmal nachfragen
        seen.append(card.waiting())
        real(seconds)
        if len(seen) == 3:
            card._talk = (ollama, "qwen3.5:4b", clock.now)   # eine neue Antwort im Gespraech: Die Bereitzeit beginnt von vorn
    card.sleep = sleep
    with card.background(), card.use(ollama, "gemma4:e4b"):
        pass
    assert seen[0] in (120, 121) and seen[1] < seen[0] and clock.slept >= 15 + 119 and card.waiting() == 0
    with card.background(), card.use(ollama, None):   # der Hintergrund mit dem Standardmodell: dasselbe wie im Gespraech
        pass


def test_big_models_are_released_when_their_time_is_up():
    card, ollama, servers, clock, done = _card(minutes=10)
    assert card.tidy() is False   # nach dem Start: erst nach drei Minuten
    clock.now += 181
    assert card.tidy() is True and done == ["server entladen ausser ''"] and card.tidy() is False   # was ein Neustart geladen zurueckliess
    done.clear()
    with card.background(), card.use(servers, "qwen4-35b"):   # Hintergrundarbeit: drei Minuten danach
        pass
    done.clear()
    clock.now += 170
    assert card.tidy() is False
    clock.now += 15
    assert card.tidy() is True and done == ["server entladen ausser ''"]
    done.clear()
    with card.use(servers, "qwen4-35b", talk=True):   # nach einem Gespraech: erst mit dem Ende der Bereitzeit
        pass
    done.clear()
    clock.now += 9 * 60
    assert card.tidy() is False and done == []
    clock.now += 61
    assert card.tidy() is True
    with card.use(ollama, "gemma4:e4b", talk=True):   # ein Gespraech in Ollama: Dort regelt Ollama die Haltezeit selbst
        pass
    clock.now += 3600
    assert card.tidy() is False
    with card.use(servers, "qwen4-35b"):   # rechnet gerade etwas, passiert nichts
        clock.now += 3600
        import threading
        result = []
        worker = threading.Thread(target=lambda: result.append(card.tidy()))
        worker.start(); worker.join()
        assert result == [False]


def test_the_search_model_stays_next_to_a_big_model():
    from brainmanager.ai.ollama import OllamaProvider
    posted = []

    def handler(request):
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "bge-m3:latest"}, {"name": "gemma4:e4b"}]})
        posted.append(json.loads(request.content)["model"])
        return httpx.Response(200, json={})
    ollama = OllamaProvider("http://ollama.test", "qwen3.5:4b", "bge-m3")
    ollama._http = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    ollama.unload(keep=("bge-m3",))
    assert posted == ["gemma4:e4b"]
    posted.clear()
    ollama.unload()
    assert posted == ["bge-m3:latest", "gemma4:e4b"]


def test_big_pictures_are_shrunk_before_they_go_to_the_model():
    import base64
    import io

    from PIL import Image

    from brainmanager.ai.llamacpp import IMAGE_SIDE
    def picture(width, height):
        out = io.BytesIO()
        Image.new("RGB", (width, height), "white").save(out, format="PNG")
        return out.getvalue()
    sent = []

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen4-35b"}]})
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"antwort": "ok"}'}}]})
    p = provider(handler)
    small = picture(800, 600)
    p.extract("Bild", {}, instruction="Lies.", model="qwen4-35b", images=[(picture(1240, 1754), "image/png"), (small, "image/png")])
    first, second = [part["image_url"]["url"] for part in sent[0]["messages"][1]["content"][1:]]
    assert first.startswith("data:image/jpeg;base64,") and second == "data:image/png;base64," + base64.b64encode(small).decode()
    with Image.open(io.BytesIO(base64.b64decode(first.split(",", 1)[1]))) as seen:
        assert max(seen.size) == IMAGE_SIDE and seen.size == (905, 1280)


def test_fit_keeps_everything_inside_the_window():
    from brainmanager.ai import llamacpp
    short = "Frage?"
    assert llamacpp.fit("Anweisung", short, 0, 2000) == (short, 2000)
    # wenig Platz: zuerst wird die Antwort kuerzer
    text = "x" * int((llamacpp.CONTEXT - 1500) * llamacpp.CHARS_PER_TOKEN)
    same, room = llamacpp.fit("", text, 0, 2000)
    assert same == text and llamacpp.MIN_ANSWER <= room < 2000
    # zu wenig Platz: ein Stueck aus dem vorderen Drittel faellt weg, die Frage am Ende bleibt
    long = "STAND " + "a" * 30000 + " NUTZER: Was nun?"
    cut, room = llamacpp.fit("Anweisung " * 300, long, 2, 2000)
    assert room == llamacpp.MIN_ANSWER and cut.startswith("STAND") and cut.endswith("NUTZER: Was nun?") and "gekürzt" in cut
    assert llamacpp.tokens("Anweisung " * 300) + llamacpp.tokens(cut) + 2 * llamacpp.IMAGE_TOKENS + room <= llamacpp.CONTEXT
    # nur noch Frage und kein Platz: lieber eine klare Meldung als eine abgeschnittene Antwort
    try:
        llamacpp.fit("A" * 30000, "Frage", 0, 2000)
        raise AssertionError("zu lang")
    except llamacpp.ProviderUnavailable as exc:
        assert "zu lang" in str(exc)


def test_refused_explains_a_full_window():
    import httpx
    from brainmanager.ai import llamacpp
    full = httpx.Response(400, json={"error": {"code": 400, "type": "exceed_context_size_error", "message": "request (9000 tokens) exceeds the available context size (8192 tokens)"}})
    try:
        llamacpp.refused(full)
        raise AssertionError("abgelehnt")
    except llamacpp.ProviderUnavailable as exc:
        assert "zu lang für das Fenster" in str(exc)
    llamacpp.refused(httpx.Response(400, json={"error": {"type": "invalid_request_error", "message": "bad"}}))   # anderes bleibt
    llamacpp.refused(httpx.Response(200, json={}))


def test_window_per_model():
    from brainmanager.ai import llamacpp
    assert llamacpp.context_of("qwen4-35b") == 16384 and llamacpp.context_of("gemma4-26b-a4b") == llamacpp.CONTEXT
    long = "a" * 30000 + " Frage?"
    assert llamacpp.fit("Anweisung", long, 0, 2000, llamacpp.context_of("qwen4-35b")) == (long, 2000)   # passt in 16k
    assert "gekürzt" in llamacpp.fit("Anweisung", long, 0, 2000)[0]                                     # nicht in 8k
