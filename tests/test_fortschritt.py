"""Stand einer laufenden KI-Anfrage: was das Chatfenster waehrend des Wartens sieht."""
import json

import httpx
import pytest

from brainmanager.ai import fortschritt, ollama
from brainmanager.ai.base import ProviderUnavailable
from brainmanager.ai.ollama import OllamaProvider

SCHEMA = {"type": "object", "properties": {"antwort": {"type": "string"}}, "required": ["antwort"]}


def lines(*parts):
    return "\n".join(json.dumps(part) for part in parts).encode()


def think(text):
    return {"message": {"role": "assistant", "content": "", "thinking": text}, "done": False}


def write(text):
    return {"message": {"role": "assistant", "content": text}, "done": False}


DONE = {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"}


def provider(handler):
    seen = []

    def serve(request):
        payload = json.loads(request.content)
        seen.append(payload)
        return handler(payload)
    made = OllamaProvider("http://ollama.test", "qwen", "bge")
    made._http = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(serve))
    return made, seen


def test_without_a_token_nothing_is_tracked():
    with fortschritt.track(None):
        assert not fortschritt.active()
        fortschritt.report("denkt", thinking="egal")
    with fortschritt.track("zu kurz"):
        assert not fortschritt.active()
    assert fortschritt.read("zu kurz") is None


def test_progress_shows_phase_last_thoughts_and_stays_readable_after_the_answer():
    with fortschritt.track("kennung-0001"):
        assert fortschritt.active() and fortschritt.read("kennung-0001")["phase"] == "start"
        fortschritt.report("denkt", model="qwen", thinking="Der Nutzer fragt nach der Frist. " * 30)
        state = fortschritt.read("kennung-0001")
        assert state["phase"] == "denkt" and state["modell"] == "qwen" and state["denkzeichen"] == 33 * 30
        assert len(state["denken"]) <= fortschritt.TAIL and state["denken"].endswith("nach der Frist.") and not state["fertig"]
        fortschritt.report("schreibt", written=40, note="Ohne Nachdenken beantwortet.")
    done = fortschritt.read("kennung-0001")
    assert done["fertig"] and done["zeichen"] == 40 and done["hinweis"] == "Ohne Nachdenken beantwortet." and not fortschritt.active()


def test_cancel_only_reaches_a_running_request():
    assert fortschritt.cancel("gibt-es-nicht") is False
    with fortschritt.track("kennung-0002"):
        assert not fortschritt.cancelled() and fortschritt.cancel("kennung-0002") is True and fortschritt.cancelled()
    assert fortschritt.cancel("kennung-0002") is False   # schon fertig


def test_a_waiting_chat_window_reads_along_while_the_model_thinks_and_writes():
    made, seen = provider(lambda payload: httpx.Response(200, content=lines(think("Ich lese den Brief. "), think("Die Frist ist der 20.12."),
                                                                                write('{"antwort": '), write('"Bis zum 20.12."}'), DONE)))
    with fortschritt.track("kennung-0003"):
        out = made.extract("Brief", SCHEMA, instruction="Antworte.", effort="an")
    state = fortschritt.read("kennung-0003")
    assert out == {"antwort": "Bis zum 20.12."} and seen[0]["stream"] is True and seen[0]["think"] is True
    assert state["phase"] == "schreibt" and state["denkzeichen"] == 44 and state["zeichen"] == 29 and state["modell"] == "qwen"


def test_background_work_is_not_streamed():
    made, seen = provider(lambda payload: httpx.Response(200, json={"message": {"content": '{"antwort": "ok"}'}}))
    assert made.extract("Brief", SCHEMA, instruction="Antworte.") == {"antwort": "ok"} and seen[0]["stream"] is False


def test_thinking_gets_a_limit_and_room_for_the_answer():
    made, seen = provider(lambda payload: httpx.Response(200, content=lines(think("kurz überlegt"), write('{"antwort": "Fertig."}'), DONE)))
    with fortschritt.track("kennung-0009"):
        assert made.extract("Brief", SCHEMA, instruction="Antworte.", effort="an") == {"antwort": "Fertig."}
    assert len(seen) == 1 and seen[0]["options"]["num_predict"] == ollama.THINK_TOKENS and fortschritt.read("kennung-0009")["hinweis"] == ""
    with fortschritt.track("kennung-0011"):   # ohne Nachdenken gibt es keine Grenze: Die Antwort ist kurz
        made.extract("Brief", SCHEMA, instruction="Antworte.")
    assert "num_predict" not in seen[1]["options"]


def test_thinking_that_runs_out_of_room_answers_from_its_notes_in_a_second_step():
    def handler(payload):
        if payload["think"]:
            return httpx.Response(200, content=lines(think("Der Brief kommt von der Krankenkasse. "), think("Gefragt ist die Anschrift."), {**DONE, "done_reason": "length"}))
        return httpx.Response(200, content=lines(write('{"antwort": "An die Krankenkasse."}'), DONE))
    made, seen = provider(handler)
    with fortschritt.track("kennung-0004"):
        out = made.extract("Brief", SCHEMA, instruction="Antworte.", effort="an")
    assert out == {"antwort": "An die Krankenkasse."} and [p["think"] for p in seen] == [True, False]
    second = seen[1]["messages"]
    assert second[:2] == seen[0]["messages"] and second[2]["role"] == "assistant" and "Gefragt ist die Anschrift." in second[2]["content"]
    assert second[3] == {"role": "user", "content": "Gib jetzt auf dieser Grundlage die endgültige Antwort."}
    state = fortschritt.read("kennung-0004")
    assert state["phase"] == "schreibt" and "auf Grundlage seiner Überlegungen" in state["hinweis"]


def test_a_letter_that_fills_the_context_is_answered_without_thinking():
    made, seen = provider(lambda payload: httpx.Response(200, content=lines(write('{"antwort": "Kurz."}'), DONE)))
    with fortschritt.track("kennung-0010"):
        out = made.extract("Wort " * 6000, SCHEMA, instruction="Antworte.", effort="an")   # rund 8500 Token: kein Platz zum Nachdenken
    assert out == {"antwort": "Kurz."} and [p["think"] for p in seen] == [False] and len(seen[0]["messages"]) == 2
    assert "kein Platz" in fortschritt.read("kennung-0010")["hinweis"]


def test_thinking_that_takes_too_long_is_cut_off_and_answered_from_the_notes(monkeypatch):
    monkeypatch.setattr(ollama, "THINK_SECONDS", -1)
    def handler(payload):
        if payload["think"]:
            return httpx.Response(200, content=lines(think("erstens"), think("zweitens"), write('{"antwort": "kam nie"}'), DONE))
        return httpx.Response(200, content=lines(write('{"antwort": "Ohne Umweg."}'), DONE))
    made, seen = provider(handler)
    with fortschritt.track("kennung-0005"):
        assert made.extract("Brief", SCHEMA, instruction="Antworte.", effort="an") == {"antwort": "Ohne Umweg."}
    assert [p["think"] for p in seen] == [True, False] and "erstens" in seen[1]["messages"][2]["content"]


def test_without_thinking_an_unreadable_answer_is_an_error_not_a_second_try():
    made, seen = provider(lambda payload: httpx.Response(200, content=lines(write("kein JSON"), DONE)))
    with fortschritt.track("kennung-0006"), pytest.raises(ProviderUnavailable, match="keine lesbare Antwort"):
        made.extract("Brief", SCHEMA, instruction="Antworte.")
    assert len(seen) == 1


def test_cancelling_stops_reading_and_reports_it():
    made, _ = provider(lambda payload: httpx.Response(200, content=lines(think("eins"), think("zwei"), write('{"antwort": "x"}'), DONE)))
    with fortschritt.track("kennung-0007"):
        fortschritt.cancel("kennung-0007")
        with pytest.raises(ProviderUnavailable, match="Abgebrochen"):
            made.extract("Brief", SCHEMA, instruction="Antworte.", effort="an")
    assert fortschritt.read("kennung-0007")["abgebrochen"]


def test_an_error_from_ollama_is_passed_on():
    made, _ = provider(lambda payload: httpx.Response(200, content=lines({"error": "model not found"})))
    with fortschritt.track("kennung-0008"), pytest.raises(ProviderUnavailable, match="model not found"):
        made.extract("Brief", SCHEMA, instruction="Antworte.")


# ---- der zweite lokale Anbieter (llama.cpp) meldet seinen Stand genauso -----------------------

def sse(*parts):
    return ("\n\n".join("data: " + (part if isinstance(part, str) else json.dumps(part)) for part in parts) + "\n\n").encode()


def delta(**fields):
    return {"choices": [{"delta": fields}]}


def big(handler):
    from brainmanager.ai.llamacpp import LlamaCppProvider
    seen = []

    def serve(request):
        seen.append(json.loads(request.content))
        return handler(seen[-1])
    made = LlamaCppProvider("http://llama.test")
    made._http = httpx.Client(base_url="http://llama.test", transport=httpx.MockTransport(serve))
    return made, seen


def test_the_big_model_reports_loading_thinking_and_writing():
    made, seen = big(lambda payload: httpx.Response(200, content=sse(delta(role="assistant"), delta(reasoning_content="Ich prüfe den Absender. "),
                                                                        delta(reasoning_content="Es ist die Krankenkasse."), delta(content='{"antwort": '),
                                                                        delta(content='"An die mhplus."}'), "[DONE]")))
    with fortschritt.track("kennung-0101"):
        assert fortschritt.read("kennung-0101")["phase"] == "start"
        out = made.extract("Brief", SCHEMA, instruction="Antworte.", model="bonsai-2.5-27b", effort="high")
    state = fortschritt.read("kennung-0101")
    assert out == {"antwort": "An die mhplus."} and seen[0]["stream"] is True
    assert state["phase"] == "schreibt" and state["modell"] == "Bonsai 2.5 27B" and state["denkzeichen"] == 48


def test_the_big_model_can_be_cancelled_and_is_not_streamed_in_the_background():
    made, seen = big(lambda payload: httpx.Response(200, content=sse(delta(reasoning_content="eins"), delta(content="{}"), "[DONE]")))
    with fortschritt.track("kennung-0102"):
        fortschritt.cancel("kennung-0102")
        with pytest.raises(ProviderUnavailable, match="Abgebrochen"):
            made.extract("Brief", SCHEMA, instruction="Antworte.")
    made, seen = big(lambda payload: httpx.Response(200, json={"choices": [{"message": {"content": '{"antwort": "ok"}'}}]}))
    assert made.extract("Brief", SCHEMA, instruction="Antworte.") == {"antwort": "ok"} and "stream" not in seen[0]
