"""Eintraege an die KI geben (Sammelkorb) und aus dem Chat Eintraege anlegen: neuer Vorgang, Zuordnen, Notiz, Termin,
Gespraech an einen Vorgang haengen. Das Modell ist nachgestellt; geprueft wird der Weg durch App und Datenbank."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("chateintraege")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import auftrag, gespraeche, vertraege, vorgaenge
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
C = api.api_chat
C._chat_models = lambda: {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "",
                                       "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}}], "standard": "ollama:klein"}
api.router._note = lambda *a, **k: None
seen, answer = {}, {}
real = auftrag.chat
def fake_chat(converse, history, text, picture_text, today, context, images, knowledge, archive, calc, referenced, named, opened="", **more):
    seen.update(named=named, opened=opened)
    return real(lambda *a, **k: dict(answer), history, text, picture_text, today)
C.auftrag.chat = fake_chat
def ask(text, **more):
    return c.post("/api/chat", json={"text": text, "modell": "ollama:klein", **more}).json()
EMPTY = {"antwort": "Vorschlag.", "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "zahlungen": [], "splitwise": [],
         "vorgaenge": [], "zuordnen": [], "notizen": [], "termine": []}
with connect() as conn:
    vertraege.ensure_schema(conn); vorgaenge.ensure_schema(conn); gespraeche.ensure_schema(conn)
    for table, column in (("vertrag", "name"), ("vorgang", "name"), ("aufgabe", "titel")):
        conn.execute(f"DELETE FROM {table} WHERE {column} LIKE 'Korbtest%'")
    conn.commit()
    contract = vertraege.save(conn, {"name": "Korbtest Hausrat", "anbieter": "Korbtest AG", "art": "versicherung", "betrag_eur": 12.4, "turnus": "monatlich",
                                     "laufzeit_ende": None, "frist_wert": None, "frist_einheit": "monate", "verlaengerung_monate": None,
                                     "kundennummer": "", "kontakt": "", "konto": "", "notiz": "", "richtung": "ausgabe"}, status="aktiv")
    thread = vorgaenge.find_or_create(conn, "Korbtest Dach"); conn.commit()
    task = conn.execute("INSERT INTO aufgabe (titel, grund, status) VALUES ('Korbtest Rinne', 'test', 'angenommen') RETURNING id").fetchone()[0]
    conn.commit()

# 1. Sammelkorb: alle mitgegebenen Eintraege kommen beim Modell an, auch ohne Adresse im Text
answer.update(EMPTY)
ask("Vergleich die beiden", bezug=[f"vertrag:{contract}", f"aufgabe:{task}", "kaputt:1"], geoeffnet=f"vorgang:{thread}")
check("Korbtest Hausrat" in seen["named"] and "Korbtest Rinne" in seen["named"], f"korb beim modell: {seen['named'][:300]}")
check("Korbtest Dach" in seen["opened"], "geoeffneter vorgang kommt weiter mit")

# 2. Vorschlaege: neuer Vorgang, zuordnen (an Vertrag, an neuen Vorgang per Name), Notiz, Termin; Erfundenes faellt weg
answer.update(EMPTY, vorgaenge=[{"name": "Korbtest Garten"}, {"name": "Korbtest Dach"}],
              zuordnen=[{"adresse": f"aufgabe:{task}", "ziel": f"vertrag:{contract}", "vorgang": ""},
                        {"adresse": f"aufgabe:{task}", "ziel": "", "vorgang": "Korbtest Garten"},
                        {"adresse": "aufgabe:999999", "ziel": f"vertrag:{contract}", "vorgang": ""}],
              notizen=[{"vorgang": f"vorgang:{thread}", "titel": "Korbtest Angebot", "text": "1.390 EUR"}],
              termine=[{"titel": "Korbtest Dachdecker", "datum": "2026-12-16", "uhrzeit": "08:40", "notiz": ""}])
out = ask("Leg das alles an")
check(out["vorgaenge"] == [{"name": "Korbtest Garten"}], f"nur der neue vorgang: {out['vorgaenge']}")
check(len(out["zuordnen"]) == 2 and out["zuordnen"][0]["ziel_titel"] == "Vertrag „Korbtest Hausrat“" and out["zuordnen"][1]["ziel_titel"] == "Vorgang „Korbtest Garten“ (neu)"
      and out["zuordnen"][0]["titel"].endswith("„Korbtest Rinne“"), f"zuordnen: {out['zuordnen']}")
check(out["notizen"][0]["vorgang"] == "Korbtest Dach" and out["notizen"][0]["vorgang_id"] == thread, f"notiz: {out['notizen']}")
check(out["termine"] == [{"titel": "Korbtest Dachdecker", "datum": "2026-12-16", "uhrzeit": "08:40", "notiz": ""}], "termin")
check("Neuer Vorgang: Korbtest Garten" in out["notiz"] and "Termin: Korbtest Dachdecker" in out["notiz"], "fuer die naechste runde vermerkt")

# 3. Uebernehmen, was du bestaetigst
saved = c.post("/api/auftrag/uebernehmen", json={"vorgaenge": out["vorgaenge"], "zuordnen": out["zuordnen"], "notizen": out["notizen"]}).json()
check(saved.get("vorgaenge") == 1 and saved.get("zugeordnet") == 2 and saved.get("notizen") == 1 and not saved.get("fehler"), f"gespeichert {saved}")
with connect() as conn:
    garden = conn.execute("SELECT id FROM vorgang WHERE name = 'Korbtest Garten'").fetchone()
    in_garden = conn.execute("SELECT count(*) FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id = %s", (garden[0], task)).fetchone()[0]
    note = conn.execute("SELECT count(*) FROM vorgang_eintrag WHERE vorgang_id = %s AND art = 'notiz' AND titel = 'Korbtest Angebot'", (thread,)).fetchone()[0]
check(garden and in_garden == 1 and note == 1, "vorgang angelegt, aufgabe darin, notiz am vorgang")
check(c.post("/api/auftrag/uebernehmen", json={"zuordnen": [{"adresse": "aufgabe:999999", "ziel": f"vertrag:{contract}", "vorgang": ""}]}).json().get("fehler"), "fehler wird genannt")

# 4. Gespraech an einen Vorgang haengen (auch an einen neuen); danach geht es dort weiter
turns = [{"rolle": "du", "text": "Was kostet die Rinne?"}, {"rolle": "ki", "text": "1.390 EUR."}, {"rolle": "du", "text": "Und ohne Montage?"}]
talk = c.post("/api/gespraeche/anhaengen", json={"vorgang": f"vorgang:{thread}", "verlauf": turns, "modell": "klein"}).json()
check(talk["vorgang"] == thread and talk["name"] == "Korbtest Dach", f"angehaengt {talk}")
with connect() as conn:
    rows = conn.execute("SELECT rolle, text FROM gespraech_nachricht WHERE gespraech_id = %s ORDER BY id", (talk["id"],)).fetchall()
check([tuple(r) for r in rows] == [("du", "Was kostet die Rinne?"), ("ki", "1.390 EUR.")], f"verlauf gespeichert, die offene frage nicht {rows}")
fresh = c.post("/api/gespraeche/anhaengen", json={"vorgang": "Korbtest Neu", "verlauf": turns[:2]}).json()
check(fresh["name"] == "Korbtest Neu" and fresh["vorgang"] != thread, "neuer vorgang per name")
check(c.post("/api/gespraeche/anhaengen", json={"vorgang": " ", "verlauf": turns}).status_code == 400, "ohne vorgang")

with connect() as conn:
    for table, column in (("vertrag", "name"), ("vorgang", "name"), ("aufgabe", "titel")):
        conn.execute(f"DELETE FROM {table} WHERE {column} LIKE 'Korbtest%'")
    conn.commit()
print("chateintraege ok", ok)
