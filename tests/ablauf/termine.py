import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("termine")
umgebung.datenbank()
import os, json
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import aufgaben, vertraege, vorgaenge, adressen
from brainmanager.core.db import connect
n = {"ok": 0, "fehl": 0}
def ok(cond, text):
    n["ok" if cond else "fehl"] += 1; print(("OK   " if cond else "FEHL ") + text)
api.app.dependency_overrides[api.login] = lambda: "test"; api._mail_due = lambda: False; api._prepare_all = lambda: None
client = TestClient(api.app)
def clean(conn):
    conn.execute("DELETE FROM kommentar WHERE adresse IN (SELECT 'termin:' || id FROM termin WHERE schluessel LIKE 'tf-%')")
    conn.execute("DELETE FROM verknuepfung WHERE von IN (SELECT 'termin:' || id FROM termin WHERE schluessel LIKE 'tf-%')")
    conn.execute("DELETE FROM termin WHERE schluessel LIKE 'tf-%'"); conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'TF:%'"); conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'tf/%'")
    conn.execute("DELETE FROM vorgang WHERE name LIKE 'TF %'"); conn.execute("DELETE FROM vertrag WHERE name LIKE 'TF %'"); conn.commit()
with connect() as conn:
    aufgaben.ensure_schema(conn, force=True); vertraege.ensure_schema(conn, force=True); clean(conn)
    events = [{"uid": "tf-notar", "titel": "Notartermin Kaufvertrag", "beginn": "2026-12-10T09:30", "ganztaegig": False, "ort": "Notariat Müller", "kalender": "Privat"},
              {"uid": "tf-urlaub", "titel": "Urlaub", "beginn": "2026-12-20", "ganztaegig": True, "ort": "", "kalender": "Privat"}]
    adressen.register_events(conn, events); first = [e["adresse"] for e in events]
    adressen.register_events(conn, [{**events[0], "titel": "Notartermin (verschoben)", "beginn": "2026-12-10T11:00"}]); 
    again = conn.execute("SELECT 'termin:' || id, titel, beginn FROM termin WHERE schluessel LIKE 'tf-notar%'").fetchall()
    ok(len(again) == 1 and again[0] == (first[0], "Notartermin (verschoben)", "2026-12-10T11:00"), "ein Termin behält seine Adresse, auch wenn er am selben Tag verschoben und umbenannt wird")
    house = vorgaenge.find_or_create(conn, "TF Hauskauf", "Wohnen")
    eid = conn.execute("INSERT INTO eintrag (modul, art, extern_id, titel, absender, text, empfangen) VALUES ('mail', 'mail', 'tf/1', 'Entwurf Kaufvertrag', 'Notariat', 'Anbei der Entwurf.', now()) RETURNING id").fetchone()[0]
    tid = conn.execute("INSERT INTO aufgabe (titel, grund, status, eintrag_id, empfehlung) VALUES ('TF:Entwurf', '', 'abgelegt', %s, '{}') RETURNING id", (eid,)).fetchone()[0]; conn.commit()
    c1 = vertraege.save(conn, vertraege.normalize({"ist_vertrag": True, "name": "TF Baufinanzierung", "anbieter": "Sparkasse", "art": "vertrag"}), status="aktiv", source="test")
notar, urlaub = first
r = client.get(f"/api/adressen/{notar}").json()
ok(r["art_name"] == "Termin" and r["beginn"] == "2026-12-10T11:00" and r["ort"] == "Notariat Müller" and r["kommentare"] == [] and r["haengt_an"] == [], "die Adresse eines Termins löst sich auf")
c = client.post(f"/api/adressen/{notar}/kommentare", json={"text": "  Ausweis und Finanzierungsbestätigung mitnehmen  "})
ok(c.status_code == 200 and c.json()["text"] == "Ausweis und Finanzierungsbestätigung mitnehmen" and c.json()["nutzer"] == "test", "ein Termin lässt sich kommentieren")
ok(client.post(f"/api/adressen/{notar}/kommentare", json={"text": " "}).status_code == 400 and client.post("/api/adressen/termin:99999999/kommentare", json={"text": "x"}).status_code == 404, "leere Kommentare und unbekannte Termine werden abgelehnt")
client.post(f"/api/adressen/mail:{eid}/kommentare", json={"text": "Seite 3 prüfen"})
ok([k["text"] for k in client.get(f"/api/adressen/mail:{eid}").json()["kommentare"]] == ["Seite 3 prüfen"], "kommentieren geht an jedem Artefakt, hier an einer Mail")
out = [client.post("/api/verknuepfungen", json={"von": a, "zu": f"vorgang:{house}"}).json()["weg"] for a in (notar, f"mail:{eid}", f"vertrag:{c1}")]
ok(out == ["verknuepfung", "karte", "vertrag"], f"anhängen an den Vorgang: Termin über die Verknüpfung, Mail als Karte, Vertrag als Vertrag ({out})")
view = client.get(f"/api/vorgaenge/{house}").json()
by = {e["adresse"]: e for e in view["eintraege"]}
ok(set(by) == {notar, f"mail:{eid}", f"vertrag:{c1}"} and by[notar]["quelle"] == "termin" and by[notar]["kommentare"] == 1 and by[f"mail:{eid}"]["kommentare"] == 1 and by[f"mail:{eid}"]["aufgabe_id"] == tid,
   "die Zeitleiste zeigt Termin, Mail und Vertrag, mit der Zahl ihrer Kommentare")
ok([t["adresse"] for t in client.get(f"/api/adressen/{notar}").json()["haengt_an"]] == [f"vorgang:{house}"] and client.get(f"/api/adressen/mail:{eid}").json()["haengt_an"][0]["titel"] == "TF Hauskauf", "an Termin und Mail steht, an welchem Vorgang sie hängen")
with connect() as conn:
    local = api.api_chat._chat_named(conn, f"Was muss ich zu {notar} mitbringen, und was ist mit mail:{eid} und brief:999999999?", online=False)
    cloud = api.api_chat._chat_named(conn, f"Was ist {notar} und mail:{eid}?", online=True)
ok("Notartermin (verschoben)" in local and "Ausweis und Finanzierungsbestätigung" in local and "Hängt an: vorgang:" in local and "Seite 3 prüfen" in local and "brief:999999999: gibt es nicht" in local, "das lokale Modell bekommt genannte Einträge mit Kommentaren und Verknüpfungen")
ok("Notartermin" not in cloud and "Ausweis" not in cloud and "Nicht freigegeben" in cloud and notar in cloud, "ein Online-Modell bekommt von Terminen, Mails und Kommentaren nichts")
r = client.get(f"/cloud/adresse/{notar}")
ok(r.status_code == 200 and r.json() == {"adresse": notar, "nur_lokal": True, "hinweis": r.json()["hinweis"]}, "über MCP: ein Termin ist adressierbar, sein Inhalt bleibt lokal")
ok(client.get("/cloud/adresse/unsinn").status_code == 400 and client.get(f"/cloud/adresse/vorgang:{house}").status_code in (200, 403), "über MCP: Vorgänge nur mit Freigabe, Unsinn wird abgelehnt")
kid = client.get(f"/api/adressen/{notar}").json()["kommentare"][0]["id"]
ok(client.delete(f"/api/kommentare/{kid}").status_code == 200 and client.delete(f"/api/kommentare/{kid}").status_code == 404 and client.get(f"/api/adressen/{notar}").json()["kommentare"] == [], "ein Kommentar lässt sich löschen")
with connect() as conn:
    vorgaenge.delete(conn, house); clean(conn)
print(f"\n{n['ok']} OK, {n['fehl']} FEHL")
