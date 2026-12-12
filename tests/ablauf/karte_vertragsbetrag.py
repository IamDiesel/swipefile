"""Karte zu einer Beitragserhoehung: Der neue Beitrag geht mit einem Klick in den Vertrag, auch wenn das Schreiben
noch keinem Vertrag zugeordnet ist."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("kartebetrag")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import vertraege
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
DOC = 980001
with connect() as conn:
    vertraege.ensure_schema(conn)
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Kartebetrag%'"); conn.execute("DELETE FROM vertrag_beobachtung WHERE ref = %s", (DOC,))
    conn.execute("DELETE FROM dokument WHERE paperless_id = %s", (DOC,)); conn.execute("DELETE FROM vertrag WHERE name LIKE 'Kartebetrag%'")
    conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, kategorie, datum) VALUES (%s, 'Kartebetrag Beitragsanpassung', 'Hausrat AG', 'Mitteilung', 'Versicherung', '2026-12-01')", (DOC,))
    contract = vertraege.save(conn, {"name": "Kartebetrag Hausrat", "anbieter": "Hausrat AG", "art": "versicherung", "betrag_eur": 12.40, "turnus": "monatlich",
                                     "laufzeit_ende": None, "frist_wert": None, "frist_einheit": "monate", "verlaengerung_monate": None,
                                     "kundennummer": "", "kontakt": "", "konto": "", "notiz": "", "richtung": "ausgabe"}, status="aktiv")
    rec = {"aktion": "todo", "titel": "Kartebetrag: Beitragserhöhung prüfen", "regel": "beitragserhoehung", "beitrag_neu": 13.9}
    import json
    task = conn.execute("INSERT INTO aufgabe (paperless_id, titel, grund, status, empfehlung) VALUES (%s, 'Kartebetrag', 'test', 'offen', %s) RETURNING id",
                        (DOC, json.dumps(rec))).fetchone()[0]
    conn.commit()

# 1. noch keinem Vertrag zugeordnet: Vorschlag aus dem Schreiben, alle laufenden Vertraege zur Wahl
d = c.get(f"/api/aufgaben/{task}/vertragsbetrag").json()
check(d["vertrag_id"] is None and d["betrag_neu"] == 13.9 and any(v["id"] == contract and v["betrag_eur"] == 12.4 for v in d["vertraege"]), f"vorschlag {d}")
# 2. uebernehmen: Beitrag gesetzt, Schreiben haengt am Vertrag, der Beitrag gilt als von dir gesetzt
d = c.post(f"/api/aufgaben/{task}/vertragsbetrag", json={"vertrag_id": contract, "betrag_eur": 13.9}).json()
check(d.get("vertrag_id") == contract, f"angehaengt {d}")
with connect() as conn:
    amount, own = conn.execute("SELECT betrag_eur, betrag_eigen_am FROM vertrag WHERE id = %s", (contract,)).fetchone()
check(float(amount) == 13.9 and own is not None, f"betrag {amount} {own}")
check(next(v for v in d["vertraege"] if v["id"] == contract)["betrag_eur"] == 13.9, "liste zeigt den neuen betrag")
# 3. Fehler: unbekannter Vertrag, unsinniger Betrag, unbekannte Karte
check(c.post(f"/api/aufgaben/{task}/vertragsbetrag", json={"vertrag_id": 99999999, "betrag_eur": 13.9}).status_code == 404, "unbekannter vertrag")
check(c.post(f"/api/aufgaben/{task}/vertragsbetrag", json={"vertrag_id": contract, "betrag_eur": 0}).status_code == 422, "betrag null")
check(c.get("/api/aufgaben/99999999/vertragsbetrag").status_code == 404, "unbekannte karte")
with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE id = %s", (task,)); conn.execute("DELETE FROM vertrag_beobachtung WHERE ref = %s", (DOC,))
    conn.execute("DELETE FROM dokument WHERE paperless_id = %s", (DOC,)); conn.execute("DELETE FROM vertrag WHERE name LIKE 'Kartebetrag%'"); conn.commit()
print("kartebetrag ok", ok)
