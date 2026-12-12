"""Modell je Aufgabe: Voreinstellung, eigene Wahl, Ausfall eines Servers, und dass immer nur ein lokales Modell
die Grafikkarte belegt. Die Anbieter sind nachgestellt; geprueft wird der Weg durch Einstellungen, Verteiler und Chatliste."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("modellwahl")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.ai.base import DataClass, ProviderUnavailable
from brainmanager.core import aufgaben, chatmodelle, importdienst
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
log, state = [], {"server": True}
STANDARD = f"ollama:{api.ollama.chat_model}"
api.ollama.chat_models = lambda: [{"modell": api.ollama.chat_model, "sehen": True, "aufwand": ["aus", "an"]}, {"modell": "gemma4:e4b", "sehen": True, "aufwand": []}]
api.ollama.unload = lambda keep=(): log.append("ollama entlädt" + (f" ausser {','.join(keep)}" if keep else ""))
api.ollama.extract = lambda text, schema, *, instruction, model=None, effort="", **more: log.append(f"ollama rechnet {model or 'standard'}" + (f" mit Denken {effort}" if effort else "")) or {}
class Server:
    name, is_cloud, known = "llamacpp", False, []
    def chat_models(self):
        if not state["server"]: raise ProviderUnavailable("aus")
        self.known = ["Qwen 4 35B", "Bonsai 2.5 27B"]
        return [{"modell": "qwen4-35b", "name": "Qwen 4 35B", "sehen": False, "aufwand": ["aus", "medium", "high"], "hinweis": "gross"},
                {"modell": "bonsai-2.5-27b", "name": "Bonsai 2.5 27B", "sehen": True, "aufwand": ["aus", "medium", "high"], "hinweis": "langsam"}]
    def unload(self, keep=""): log.append(f"server entlädt ausser {keep or 'nichts'}")
    def extract(self, text, schema, *, instruction, model=None, effort="", **more): log.append(f"server rechnet {model}" + (f" mit Denken {effort}" if effort else "")); return {}
api.llamacpp.servers = [Server()]; api.llamacpp._home = {}
api.router._note = lambda *a, **k: None
def fresh(): chatmodelle.reset_cache(); log.clear()
def tasks(): return {t["schluessel"]: t for t in c.get("/api/einstellungen/modelle").json()["aufgaben"]}

# 1. Voreinstellung: jede Aufgabe bekommt das Modell aus der Messung, das Gespraech waehlt Qwen 4 vor
fresh(); t = tasks()
check([t[k]["vorgabe"] for k in ("briefe", "mails", "vertraege", "chat")] == ["llamacpp:qwen4-35b", "ollama:gemma4:e4b", STANDARD, "llamacpp:qwen4-35b"], f"vorgabe {t}")
check(all(t[k]["wert"] == "" and t[k]["gilt"] == t[k]["vorgabe"] for k in t), "nichts gewaehlt: es gilt die Vorgabe")
chat = c.get("/api/chat/modelle").json()
check(chat["standard"] == "llamacpp:qwen4-35b", f"chat vorgewaehlt {chat['standard']}")
check([m["id"] for m in chat["modelle"]] == [STANDARD, "ollama:gemma4:e4b", "llamacpp:qwen4-35b", "llamacpp:bonsai-2.5-27b"], "alle Modelle waehlbar")
check(next(m for m in chat["modelle"] if m["id"] == "llamacpp:qwen4-35b")["hinweis"] == "gross", "hinweis kommt vom Anbieter")
check(api._reader("briefe") == (api.llamacpp, "qwen4-35b") and api._reader("mails") == (api.ollama, "gemma4:e4b"), "leser je aufgabe")
check(api._reader("vertraege") is None and api._reader("") is None, "vertraege und sonstiges: standardmodell")
check(api._reader_name("briefe") == "qwen4-35b" and api._reader_name("vertraege") == api.ollama.chat_model, "name an der karte")

# 2. Es rechnet immer nur einer: Vor dem grossen Modell entlaedt Ollama, vor Ollama der Server
fresh()
api.router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY, task="briefe")
check(log == [f"ollama entlädt ausser {api.settings.ollama_embed_model}", "server entlädt ausser qwen4-35b", "server rechnet qwen4-35b"], f"brief {log}")
log.clear(); api.router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY, task="mails")
check(log == ["server entlädt ausser nichts", "ollama rechnet gemma4:e4b"], f"mail {log}")
log.clear(); api._local_extract("vertraege/dokument/1", "vertraege")("x", {}, instruction="y")
check(log == ["server entlädt ausser nichts", "ollama rechnet standard"], f"vertrag {log}")

# 3. Eigene Wahl je Aufgabe; Unbekanntes wird abgelehnt
r = c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": STANDARD})
check(r.status_code == 200 and tasks()["briefe"]["gilt"] == STANDARD and api._reader("briefe") is None, "briefe auf standard")
check(tasks()["mails"]["gilt"] == "ollama:gemma4:e4b", "andere aufgaben unberuehrt")
check(c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": "llamacpp:gibt-es-nicht"}).status_code == 400, "unbekanntes modell")
check(c.post("/api/einstellungen/modelle", json={"aufgabe": "kochen", "wert": ""}).status_code == 400, "unbekannte aufgabe")
c.post("/api/einstellungen/modelle", json={"aufgabe": "chat", "wert": "ollama:gemma4:e4b"})
check(c.get("/api/chat/modelle").json()["standard"] == "ollama:gemma4:e4b", "chat-vorgabe folgt der einstellung")
c.post("/api/einstellungen/modelle", json={"aufgabe": "chat", "wert": ""}); c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": "llamacpp:bonsai-2.5-27b"})
check(api._reader("briefe") == (api.llamacpp, "bonsai-2.5-27b"), "briefe mit bonsai")

# 4. Der Server faellt aus: Die Arbeit bleibt nicht liegen, die Seite sagt, was fehlt, und die Wahl bleibt gemerkt
state["server"] = False; fresh()
data = c.get("/api/einstellungen/modelle").json(); t = {x["schluessel"]: x for x in data["aufgaben"]}
check(t["briefe"]["gespeichert"] == "llamacpp:bonsai-2.5-27b" and t["briefe"]["wert"] == "" and t["briefe"]["gilt"] == STANDARD, f"ausfall {t['briefe']}")
check(t["chat"]["gilt"] == STANDARD and data["fehlt"] == [{"name": "Qwen 4 35B, Bonsai 2.5 27B", "grund": "der llama.cpp-Server läuft nicht"}], f"fehlt {data['fehlt']}")
check(api._reader("briefe") is None and c.get("/api/chat/modelle").json()["standard"] == STANDARD, "standardmodell springt ein")
check(api._second_reader() is None, "ohne grosses modell keine zweite lesung")
state["server"] = True; fresh()
check(api._reader("briefe") == (api.llamacpp, "bonsai-2.5-27b"), "server wieder da: die wahl gilt wieder")

# 5. Zweite Lesung: das grosse Modell fuer neue Schreiben, sonst das beste erreichbare; es liest nur, was ein anderes ablegte
extract, name = api._second_reader()
check(name == "bonsai-2.5-27b", f"zweitleser {name}")
c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": STANDARD})
extract, name = api._second_reader()
log.clear(); extract("x", {}, instruction="y")
check(name == "qwen4-35b" and log == [f"ollama entlädt ausser {api.settings.ollama_embed_model}", "server entlädt ausser qwen4-35b", "server rechnet qwen4-35b"], f"zweitleser {name} {log}")
with connect() as conn:
    importdienst.ensure_schema(conn)
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Modellwahl%'"); conn.execute("DELETE FROM import_lauf WHERE titel LIKE 'Modellwahl%'"); conn.commit()
    ids = {}
    for model in ("gemma4:e4b", "qwen4-35b", ""):
        ids[model] = umgebung.aufgabe(conn, f"Modellwahl {model or 'alt'}")
        conn.execute("UPDATE aufgabe SET status = 'abgelegt', modell = %s, empfehlung = empfehlung || '{\"vermutung\": \"Zahlung?\"}' WHERE id = %s", (model, ids[model]))
    conn.commit()
    found = aufgaben.unproven(conn, "qwen4-35b", 50)
    check(ids["gemma4:e4b"] in found and ids["qwen4-35b"] not in found and ids[""] not in found, f"unbelegt {found} {ids}")
    # 6. Woher ein Dokument kam, entscheidet die Aufgabe: Scan = neues Schreiben, Ordner und Mail-Anhang = Sammelarbeit
    for number, kind in ((990001, "scan"), (990002, "ordner"), (990003, "mail")):
        run = importdienst.new_run(conn, kind, f"Modellwahl {kind}")
        conn.execute("INSERT INTO import_datei (lauf_id, quelle, name, paperless_id) VALUES (%s, 'test', 'x.pdf', %s)", (run, number))
    conn.commit()
    check([api._document_task(conn, n) for n in (990001, 990002, 990003, 990004)] == ["briefe", "mails", "mails", "briefe"], "aufgabe nach herkunft")
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Modellwahl%'"); conn.execute("DELETE FROM import_lauf WHERE titel LIKE 'Modellwahl%'"); conn.commit()
# 7. Nachdenken je Hintergrundaufgabe: nur Stufen, die das Modell der Aufgabe kennt; im Gespraech waehlst du an der Eingabe
for key in ("briefe", "mails", "vertraege", "chat"):
    c.post("/api/einstellungen/modelle", json={"aufgabe": key, "wert": ""})
fresh(); t = tasks()
check([l["wert"] for l in t["briefe"]["denkstufen"]] == ["aus", "medium", "high"] and t["briefe"]["denken"] == "aus", f"stufen von qwen 4: {t['briefe']}")
check(t["mails"]["denkstufen"] == [] and t["mails"]["denken"] == "" and t["chat"]["denkstufen"] == [], "gemma kennt keine stufe; gespraech hat hier keine")
check([l["wert"] for l in t["vertraege"]["denkstufen"]] == ["aus", "an"], "standardmodell: an oder aus")
check(c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "denken": "high"}).json()["aufgaben"][0]["denken"] == "high", "stufe gespeichert")
check(c.post("/api/einstellungen/modelle", json={"aufgabe": "mails", "denken": "high"}).status_code == 400, "stufe, die das modell nicht kennt")
check(api._reader("briefe") == (api.llamacpp, "qwen4-35b", "high"), f"leser mit stufe {api._reader('briefe')}")
log.clear(); api.router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY, task="briefe")
check(log[-1] == "server rechnet qwen4-35b mit Denken high", f"brief mit nachdenken {log}")
c.post("/api/einstellungen/modelle", json={"aufgabe": "vertraege", "denken": "an"})
check(api._reader("vertraege") == (api.ollama, api.ollama.chat_model, "an"), "standardmodell mit nachdenken")
log.clear(); api.router.extract("x", {}, instruction="y", data_class=DataClass.LOCAL_ONLY, task="vertraege")
check(log[-1] == f"ollama rechnet {api.ollama.chat_model} mit Denken an", f"vertrag mit nachdenken {log}")
# die Aufgabe wechselt das Modell: Die gemerkte Stufe gilt nur, wenn das neue sie kennt
c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": "ollama:gemma4:e4b"})
check(api._reader("briefe") == (api.ollama, "gemma4:e4b") and tasks()["briefe"]["denken"] == "", "anderes modell ohne stufen: ohne nachdenken")
c.post("/api/einstellungen/modelle", json={"aufgabe": "briefe", "wert": ""})
check(api._reader("briefe") == (api.llamacpp, "qwen4-35b", "high"), "zurueck: die stufe gilt wieder")
for key in ("briefe", "vertraege"):
    c.post("/api/einstellungen/modelle", json={"aufgabe": key, "denken": "aus"})
check(api._reader("briefe") == (api.llamacpp, "qwen4-35b") and api._reader("vertraege") is None, "aus: wie vorher")

# 8. Gespraech hat Vorrang: die Bereitzeit ist einstellbar, und der Eingang sagt, wenn der Hintergrund wartet
local = c.get("/api/einstellungen/lokal").json()
check(local["bereit"] == 5 and local["bereit_wahl"] == [0, 2, 5, 10, 15, 30], f"bereitzeit {local.get('bereit')}")
check(c.post("/api/einstellungen/lokal", json={"bereit": 15}).json()["bereit"] == 15 and c.post("/api/einstellungen/lokal", json={"bereit": 7}).status_code == 400, "bereitzeit setzen")
check(api.gpu.ready() == 900.0, "die grafikkarte liest die einstellung")
c.post("/api/einstellungen/lokal", json={"bereit": 5})
check(c.get("/api/aufgaben").json()["wartet_sekunden"] == 0, "niemand wartet")
api.gpu._held = api.gpu.clock() + 200
check(199 <= c.get("/api/aufgaben").json()["wartet_sekunden"] <= 201, "der eingang erfaehrt, wie lange der hintergrund wartet")
api.gpu._held = None
print("modellwahl ok", ok)
