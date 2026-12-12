import json

import httpx

from brainmanager.ai import messung, ollama
from brainmanager.ai.llamacpp import LlamaCppProvider
from brainmanager.ai.ollama import OllamaProvider


def test_summary_per_model():
    messung.clear()
    messung.from_ollama("qwen3.5:4b", {"prompt_eval_count": 1000, "prompt_eval_duration": 2_000_000_000, "eval_count": 100,
                                       "eval_duration": 4_000_000_000, "load_duration": 3_000_000_000}, 8192)
    messung.from_ollama("qwen3.5:4b", {"prompt_eval_count": 7600, "prompt_eval_duration": 6_000_000_000, "eval_count": 300,
                                       "eval_duration": 12_000_000_000, "load_duration": 20_000_000}, 8192)
    messung.from_llamacpp("bonsai-2.5-27b", {"prompt_n": 200, "cache_n": 800, "prompt_ms": 4000, "predicted_n": 85, "predicted_ms": 10000})
    messung.from_llamacpp("bonsai-2.5-27b", None)
    messung.from_ollama("leer", {}, 8192)   # ohne Zahlen: nicht gezaehlt
    small, big = messung.summary()
    assert small["modell"] == "qwen3.5:4b" and small["anfragen"] == 2 and small["einlesen_tempo"] == 1075 and small["schreiben_tempo"] == 25.0
    assert small["neu_geladen"] == 1 and small["prompt_max"] == 7600 and small["kontext"] == 8192 and small["knapp"] == 1
    assert big["anfragen"] == 1 and big["einlesen_tempo"] == 50 and big["schreiben_tempo"] == 8.5 and big["aus_cache_anteil"] == 0.8
    messung.clear()
    assert messung.summary() == []


def test_ollama_sends_keep_alive_and_context_from_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "e.json"))
    from brainmanager.core import einstellungen
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": '{"a": 1}'}, "done_reason": "stop", "prompt_eval_count": 10,
                                         "prompt_eval_duration": 1_000_000_000, "eval_count": 5, "eval_duration": 1_000_000_000}
                              if request.url.path == "/api/chat" else {"embeddings": [[0.1]]})
    p = OllamaProvider("http://ollama.test", "qwen3.5:4b", "bge-m3")
    p._http = httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    messung.clear()
    assert p.extract("Brief", {"type": "object"}, instruction="Lies.") == {"a": 1}
    assert seen[0]["keep_alive"] == "30m" and seen[0]["options"]["num_ctx"] == 8192
    einstellungen.put(ollama.KEEP_SETTING, "60"); einstellungen.put(ollama.CTX_SETTING, "16384")
    p.extract("Brief", {"type": "object"}, instruction="Lies."); p.embed(["x"])
    assert seen[1]["keep_alive"] == "60m" and seen[1]["options"]["num_ctx"] == 16384 and seen[2]["keep_alive"] == "60m"
    einstellungen.put(ollama.KEEP_SETTING, "7"); einstellungen.put(ollama.CTX_SETTING, "kaputt")   # Unsinn: Vorgabe
    assert ollama.keep_alive() == "30m" and ollama.num_ctx() == 8192
    assert messung.summary()[0]["anfragen"] == 2 and messung.summary()[0]["kontext"] == 16384
    messung.clear()


def test_llamacpp_records_timings():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                                         "timings": {"prompt_n": 100, "cache_n": 0, "prompt_ms": 2000, "predicted_n": 20, "predicted_ms": 2000}})
    p = LlamaCppProvider("http://bonsai.test")
    p._http = httpx.Client(base_url="http://bonsai.test", transport=httpx.MockTransport(handler))
    messung.clear()
    p.extract("Hallo", {"type": "object"}, instruction="Antworte.", model="bonsai-2.5-27b", document=False, effort="aus")
    out = messung.summary()[0]
    assert out["modell"] == "bonsai-2.5-27b" and out["einlesen_tempo"] == 50 and out["schreiben_tempo"] == 10.0
    messung.clear()
