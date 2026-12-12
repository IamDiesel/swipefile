import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("gespraeche")
umgebung.datenbank()
import os
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import einstellungen, policy
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
C = api.api_chat
CAT = {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}},
                   {"id": "claude:haiku", "name": "Haiku", "ort": "online", "modell": "haiku", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}}], "standard": "ollama:klein"}
C._chat_models = lambda: CAT
seen = {}
def fake_chat(converse, history, text, picture_text, today, context, images, knowledge, archive, calc, referenced, named, opened="", **more):
    seen.update(context=context, named=named, history=history, opened=opened)
    return {"antwort": "Antwort auf: " + text, "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [], "zahlungen": []}
C.auftrag.chat = fake_chat; C.auftrag.proposal_note = lambda out: ""
api.router._note = lambda *a, **k: None
with connect() as conn:
    conn.execute("DELETE FROM vorgang WHERE name LIKE 'Talkflow%'"); conn.commit()
tid = c.post("/api/vorgaenge", json={"name": "Talkflow Heizung"}).json().get("id") or next(v["id"] for v in c.get("/api/vorgaenge").json()["vorgaenge"] if v["name"] == "Talkflow Heizung")
nid = c.post(f"/api/vorgaenge/{tid}/eintrag", json={"art": "notiz", "titel": "Wartung", "text": "Der Schornsteinfeger kommt im Januar, Kessel entlüften."}).json()["id"]
talk = c.post(f"/api/vorgaenge/{tid}/gespraeche", json={}).json()["id"]
# 1. Gespraech im Vorgang, lokal: Stand ist der Vorgang samt Notiz; Frage und Antwort bleiben
out = C.chat(C.ChatBody(text="Wann kommt der Schornsteinfeger?", modell="ollama:klein", bereich=f"vorgang:{tid}", gespraech=talk), "test")
check(out["antwort"].startswith("Antwort auf") and out["gespeichert"] is True, f"antwort {out}")
check("Talkflow Heizung" in seen["context"] and "Schornsteinfeger kommt im Januar" in seen["context"] and f"notiz:{nid}" in seen["context"], "stand: " + seen["context"][:300])
check("Notizen des Nutzers, die zur Frage passen" not in seen["named"], "notiz nicht doppelt")
stored = c.get(f"/api/gespraeche/{talk}").json()
check([m["text"] for m in stored["nachrichten"]] == ["Wann kommt der Schornsteinfeger?", "Antwort auf: Wann kommt der Schornsteinfeger?"] and stored["titel"] == "Wann kommt der Schornsteinfeger?" and stored["modell"] == "klein", f"gespeichert {stored}")
# 2. der normale Chat findet die Notiz ueber ihre Worte und ueber ihre Adresse; gespeichert wird dort nichts
out = C.chat(C.ChatBody(text="Was weiss ich zum Schornsteinfeger?", modell="ollama:klein"), "test")
check(f"notiz:{nid}" in seen["named"] and "Kessel entlüften" in seen["named"] and "gespeichert" not in out, "normaler chat findet die notiz: " + seen["named"][:200])
out = C.chat(C.ChatBody(text=f"Fass notiz:{nid} zusammen", modell="ollama:klein"), "test")
check("Kessel entlüften" in seen["named"], "ueber die adresse")
# 3. online ohne Freigabe: keine Notiz, weder im Vorgang noch ueber Worte oder Adresse
policy_on = lambda key: False
out = C.chat(C.ChatBody(text=f"Wann kommt der Schornsteinfeger laut notiz:{nid}?", modell="claude:haiku", bereich=f"vorgang:{tid}"), "test") if False else None
with connect() as conn:
    N = api.api_notizen
    check("Kessel" not in N.chat_thread(conn, tid, True) and N.cloud_note(conn, nid) == "" and "Kessel" not in C._chat_named(conn, f"notiz:{nid}", True) and f"notiz:{nid}" in C._chat_named(conn, f"notiz:{nid}", True), "online ohne freigabe")
    real = policy.cloud_may; policy.cloud_may = lambda key, default=False: True if key == policy.NOTES else real(key, default)
    check("Kessel" in N.chat_thread(conn, tid, True) and "Kessel" in N.cloud_note(conn, nid) and "Kessel" in C._chat_named(conn, f"notiz:{nid}", True) and "Kessel" in N.chat_notes(conn, "Schornsteinfeger Kessel", True), "online mit freigabe")
    policy.cloud_may = real
# 4. was du beim Fragen offen hast, bekommt die KI mit: eine Notiz, einen Vorgang; nie doppelt, nie mehr als sonst erlaubt
out = C.chat(C.ChatBody(text="Was muss ich hier noch tun?", modell="ollama:klein", geoeffnet=f"notiz:{nid}"), "test")
check(f"notiz:{nid}" in seen["opened"] and "Kessel entlüften" in seen["opened"], "offene notiz: " + seen["opened"][:200])
out = C.chat(C.ChatBody(text="Was ist hier der nächste Schritt?", modell="ollama:klein", geoeffnet=f"vorgang:{tid}"), "test")
check(seen["opened"].startswith(f"- vorgang:{tid} | Vorgang | Talkflow Heizung") and "Kessel entlüften" in seen["opened"] and "Dieses Gespraech gehoert" not in seen["opened"]
      and "Dieses Gespraech gehoert" not in seen["context"], "offener vorgang: " + seen["opened"][:300])
out = C.chat(C.ChatBody(text="Und jetzt?", modell="ollama:klein", bereich=f"vorgang:{tid}", geoeffnet=f"vorgang:{tid}"), "test")
check(seen["opened"] == "" and "Talkflow Heizung" in seen["context"], "im gespraech am vorgang nicht doppelt")
out = C.chat(C.ChatBody(text=f"Fass notiz:{nid} zusammen", modell="ollama:klein", geoeffnet=f"notiz:{nid}"), "test")
check(seen["opened"] == "" and "Kessel entlüften" in seen["named"], "mit adresse genannt: nicht doppelt")
for junk in ("", "unsinn", "notiz:0", "vorgang:7; DROP", "absender:telekom", "notiz:99999999"):
    out = C.chat(C.ChatBody(text="Hallo", modell="ollama:klein", geoeffnet=junk), "test")
    check("Kessel" not in seen["opened"] and (seen["opened"] == "" or junk == "notiz:99999999"), f"unbrauchbare adresse {junk!r}: {seen['opened']!r}")
with connect() as conn:
    check("Kessel" not in C._chat_opened(conn, f"notiz:{nid}", True, None) and "Kessel" not in C._chat_opened(conn, f"vorgang:{tid}", True, None), "online ohne freigabe: offen heisst nicht freigegeben")
    real = policy.cloud_may; policy.cloud_may = lambda key, default=False: True if key == policy.NOTES else real(key, default)
    check("Kessel" in C._chat_opened(conn, f"notiz:{nid}", True, None), "online mit freigabe")
    policy.cloud_may = real
# 5. die Einstellung gibt es, und sie ist aus
data = c.get("/api/einstellungen").json(); found = [s for s in (data if isinstance(data, list) else data.get("einstellungen", [])) if "claude.notizen" in (s.get("schluessel"), s.get("key"), s.get("id"))]
check(len(found) == 1 and not found[0].get("wert"), f"einstellung {found}")
c.delete(f"/api/vorgaenge/{tid}")
print("talkflow ok", ok)
