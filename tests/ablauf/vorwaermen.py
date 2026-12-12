"""Vorwaermen: Ein grosses lokales Modell laedt, sobald du ins Eingabefeld gehst; nicht, wenn es schon geladen ist,
gerade etwas anderes rechnet oder es ein Ollama- bzw. Online-Modell ist. Danach gilt die Bereitzeit des Gespraechs."""
import sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("vorwaermen")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api, api_chat
from brainmanager.ai.grafikkarte import Grafikkarte
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
class Server:
    name, servers = "llamacpp", []
    def __init__(self): self.loaded, self.calls, self.gate = set(), [], threading.Event()
    def state(self, model): return "loaded" if model in self.loaded else "unloaded"
    def warm(self, model): self.calls.append(model); self.gate.wait(5); self.loaded.add(model)
    def unload(self, keep=""): self.loaded &= {keep}
class Ollama:
    def unload(self, keep=()): pass
server = Server()
api.llamacpp, api.gpu = server, Grafikkarte(Ollama(), server, ready=lambda: 300.0)
model = lambda i, ort="lokal": {"id": i, "name": i.split(":")[1], "ort": ort, "modell": i.split(":")[1], "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "", "aufwand": [], "stand": True}}
api_chat._chat_models = lambda: {"modelle": [model("llamacpp:qwen4"), model("ollama:klein"), model("claude:sonnet", "online")], "standard": "llamacpp:qwen4"}
warm = lambda m: c.post("/api/chat/vorwaermen", json={"modell": m}).json()
check(warm("ollama:klein")["status"] == "nicht_noetig" and warm("claude:sonnet")["status"] == "nicht_noetig", "nur grosse lokale modelle")
check(warm("llamacpp:qwen4") == {"status": "laedt", "name": "qwen4"}, "laedt")
time.sleep(0.2)
check(warm("llamacpp:qwen4")["status"] == "laedt" and server.calls == ["qwen4"], "kein zweites laden")
server.gate.set(); time.sleep(0.3)
check(server.loaded == {"qwen4"} and api.gpu._talk is not None and api.gpu._talk[1] == "qwen4", "geladen, bereitzeit gilt")
api_chat._warming.clear()
check(warm("llamacpp:qwen4")["status"] == "bereit", "schon geladen")
server.loaded.clear()
with api.gpu._lock:   # eine andere Anfrage rechnet gerade
    out = {}
    t = threading.Thread(target=lambda: out.update(warm("llamacpp:qwen4"))); t.start(); t.join()
check(out["status"] == "belegt" and server.calls == ["qwen4"], f"draengt nichts beiseite {out}")
print("vorwaermen ok", ok)
