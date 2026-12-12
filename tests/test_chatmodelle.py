import json

import httpx
import pytest

from brainmanager.ai.claude import ClaudeProvider
from brainmanager.ai.ollama import OllamaProvider
from brainmanager.core import chatmodelle, einstellungen, policy

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einstellungen.json"))
    chatmodelle.reset_cache()


def ollama(handler):
    provider = OllamaProvider("http://ollama.test", "qwen3.5:4b", "bge-m3")
    provider._http = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    return provider


CAPS = {"qwen3.5:4b": ["completion", "tools"], "gemma4:12b": ["completion", "vision"], "bge-m3": ["embedding"]}


def tags(request):
    if request.url.path == "/api/tags":
        return httpx.Response(200, json={"models": [{"model": name} for name in ("gemma4:12b", "bge-m3", "qwen3.5:4b")]})
    name = json.loads(request.content)["model"]
    return httpx.Response(200, json={"capabilities": CAPS[name]})


def test_local_models_report_what_they_can():
    models = chatmodelle.catalog(ollama(tags), None, ocr=True, cloud_ready=False)
    assert [m["id"] for m in models["modelle"]] == ["ollama:qwen3.5:4b", "ollama:gemma4:12b"]
    assert models["standard"] == "ollama:qwen3.5:4b"
    text_only, sees = (m["faehigkeiten"] for m in models["modelle"])
    assert text_only["bilder"] == 4 and text_only["bilder_art"] == "text" and text_only["stand"]
    assert sees["bilder"] == 4 and sees["bilder_art"] == "sehen" and not sees["sprache_ein"]


def test_without_text_recognition_a_blind_model_takes_no_images():
    models = chatmodelle.catalog(ollama(tags), None, ocr=False, cloud_ready=False)
    assert [m["faehigkeiten"]["bilder"] for m in models["modelle"]] == [0, 4]


def test_online_model_needs_two_separate_releases():
    claude = ClaudeProvider("key", "claude-test")
    pick = lambda: [m for m in chatmodelle.catalog(ollama(tags), claude, ocr=True, cloud_ready=True)["modelle"] if m["ort"] == "online"]
    assert pick() == []
    einstellungen.put(chatmodelle.CLOUD_IMAGES, True)
    assert pick() == []   # Bilder-Freigabe allein schaltet nichts frei
    einstellungen.put(chatmodelle.CLOUD_IMAGES, False)
    einstellungen.put(chatmodelle.CLOUD, True)
    (model,) = pick()
    assert model["id"] == "claude:claude-test" and model["faehigkeiten"]["bilder"] == 0
    assert model["faehigkeiten"]["stand"] and "offene Aufgaben." in model["hinweis"]   # wie ueber MCP: Aufgaben ja, Vertraege erst nach Freigabe
    einstellungen.put("cloud.vorgaenge", False)
    assert not pick()[0]["faehigkeiten"]["stand"] and "kennt dieses Modell nicht" in pick()[0]["hinweis"]
    einstellungen.put("cloud.vorgaenge", True)
    einstellungen.put("cloud.vertraege", True)
    assert "offene Aufgaben und Verträge" in pick()[0]["hinweis"]
    einstellungen.put("cloud.vertraege", False)
    einstellungen.put(chatmodelle.CLOUD_IMAGES, True)
    assert pick()[0]["faehigkeiten"]["bilder"] == 4
    assert chatmodelle.catalog(ollama(tags), claude, ocr=True, cloud_ready=False)["modelle"][-1]["ort"] == "lokal"


def test_unreachable_ollama_gives_an_empty_list_with_a_reason():
    def down(request):
        raise httpx.ConnectError("aus")
    models = chatmodelle.catalog(ollama(down), None, ocr=True, cloud_ready=False)
    assert models["modelle"] == [] and "nicht erreichbar" in models["fehler"]
    assert chatmodelle.find(models, "") is None


def test_ollama_gets_images_model_and_no_document_warning():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": '{"antwort": "ok"}'}})

    out = ollama(handler).extract("Hallo", {"type": "object"}, instruction="Sei hilfreich.", images=[(PNG, "image/png")],
                                  model="gemma4:12b", document=False)
    assert out == {"antwort": "ok"} and sent["model"] == "gemma4:12b"
    assert sent["messages"][0]["content"] == "Sei hilfreich." and len(sent["messages"][1]["images"]) == 1


def test_claude_gets_images_as_blocks():
    sent = {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"content": [{"type": "tool_use", "input": {"antwort": "ok"}}]})

    claude = ClaudeProvider("key", "claude-test")
    claude._http = httpx.Client(transport=httpx.MockTransport(handler))
    assert claude.extract("Hallo", {"type": "object"}, instruction="Sei hilfreich.", images=[(PNG, "image/png")], document=False) == {"antwort": "ok"}
    blocks = sent["messages"][0]["content"]
    assert blocks[0]["source"]["media_type"] == "image/png" and blocks[1] == {"type": "text", "text": "Hallo"}
    assert sent["system"] == "Sei hilfreich."


def test_locked_models_say_why():
    claude = ClaudeProvider("", "claude-test")
    locked = lambda ready: chatmodelle.catalog(ollama(tags), claude, ocr=True, cloud_ready=ready)["gesperrt"]
    assert locked(True) == [{"name": "Claude", "grund": "in den Einstellungen freigeben"}]
    einstellungen.put(chatmodelle.CLOUD, True)
    assert locked(False) == [{"name": "Claude", "grund": "kein Schlüssel hinterlegt"}]
    assert chatmodelle.catalog(ollama(tags), None, ocr=True, cloud_ready=False)["gesperrt"] == []


def test_claude_lists_the_models_of_the_key_with_their_effort_levels():
    asked = []

    def handler(request):
        asked.append(str(request.url))
        yes, no = {"supported": True}, {"supported": False}
        return httpx.Response(200, json={"data": [
            {"id": "claude-big", "display_name": "Claude Big", "lifecycle": "active", "capabilities": {
                "image_input": yes, "effort": {"supported": True, "low": yes, "medium": yes, "high": yes, "xhigh": yes, "max": yes}}},
            {"id": "claude-test", "display_name": "Claude Test", "lifecycle": "active", "capabilities": {
                "image_input": no, "effort": {"supported": False, "low": no, "medium": no, "high": no, "max": no}}},
            {"id": "claude-old", "display_name": "Claude Old", "lifecycle": "deprecated", "capabilities": None}]})

    claude = ClaudeProvider("key", "claude-test")
    claude._http = httpx.Client(transport=httpx.MockTransport(handler))
    models = claude.chat_models()
    assert [m["modell"] for m in models] == ["claude-test", "claude-big"]   # eingestelltes Modell zuerst, abgekuendigte fehlen
    assert models[1]["aufwand"] == ["low", "medium", "high"] and models[0]["aufwand"] == [] and not models[0]["sehen"]
    claude.chat_models()
    assert len(asked) == 1   # gemerkt
    einstellungen.put(chatmodelle.CLOUD, True)
    online = [m for m in chatmodelle.catalog(ollama(tags), claude, ocr=True, cloud_ready=True)["modelle"] if m["ort"] == "online"]
    assert online[1]["name"] == "Claude Big" and online[1]["modell"] == "claude-big"
    assert [l["wert"] for l in online[1]["faehigkeiten"]["aufwand"]] == ["", "low", "medium", "high"]
    assert online[0]["faehigkeiten"]["aufwand"] == []


def test_claude_falls_back_to_the_configured_model_when_the_list_fails():
    claude = ClaudeProvider("key", "claude-test")
    claude._http = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(500)))
    assert [m["modell"] for m in claude.chat_models()] == ["claude-test"]


def test_claude_effort_and_retry_without_forced_tool():
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if body["tool_choice"]["type"] == "tool":
            return httpx.Response(400, json={"error": {"message": "tool_choice forces tool use"}})
        return httpx.Response(200, json={"content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": "Frei geantwortet."}]})

    claude = ClaudeProvider("key", "claude-test")
    claude._http = httpx.Client(transport=httpx.MockTransport(handler))
    out = claude.extract("Hallo", {"type": "object"}, instruction="Hilf.", document=False, effort="high", text_key="antwort")
    assert out == {"antwort": "Frei geantwortet."} and len(sent) == 2
    assert sent[0]["output_config"] == {"effort": "high"} and sent[0]["max_tokens"] == 16000 and sent[1]["tool_choice"] == {"type": "auto"}
    with pytest.raises(Exception, match="tool_choice forces tool use"):   # Dokumente: kein stiller zweiter Versuch
        claude.extract("Brief", {"type": "object"}, instruction="Lies.")
    assert "output_config" not in sent[-1] and sent[-1]["max_tokens"] == 2048


def test_ollama_thinking_is_offered_only_where_reported_and_off_by_default():
    caps = dict(CAPS, **{"qwen3.5:4b": ["completion", "thinking"]})

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"model": name} for name in caps]})
        return httpx.Response(200, json={"capabilities": caps[json.loads(request.content)["model"]]})

    models = chatmodelle.catalog(ollama(handler), None, ocr=True, cloud_ready=False)["modelle"]
    assert [[l["wert"] for l in m["faehigkeiten"]["aufwand"]] for m in models] == [["aus", "an"], []]
    sent = []

    def chat(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    provider = ollama(chat)
    provider.extract("x", {}, instruction="i", effort="an"); provider.extract("x", {}, instruction="i")
    assert [body["think"] for body in sent] == [True, False]
