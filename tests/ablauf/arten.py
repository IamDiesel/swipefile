"""Feste Art: Beim Start bekommen alte Briefe einmalig eine Art aus der Auswahl (die alte bleibt als genaue
Bezeichnung), "Korrigieren" setzt sie, und der Start laeuft wieder ganz durch (bis 10.12. brach er an abschnitte ab)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("arten")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api, api_import
from brainmanager.core import arten
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
BASE = 983000
with connect() as conn:
    arten.ensure_schema(conn)
    conn.execute("DELETE FROM dokument WHERE paperless_id BETWEEN %s AND %s", (BASE, BASE + 9))
    for n, kind, title in [(1, "Lohnsteuerbescheinigung", "Lohnsteuer 2025"), (2, "Versicherung", "Beitragsanpassung Hausrat"), (3, "Rechnung", "Strom")]:
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp) VALUES (%s, %s, 'Artentest', %s)", (BASE + n, title, kind))
    conn.commit()
api_import._import_state["schema"] = False
api._prepare_database()
check(api_import._import_state["schema"] is True, "start laeuft ganz durch")
with connect() as conn:
    rows = dict((r[0] - BASE, r[1:]) for r in conn.execute("SELECT paperless_id, dokumenttyp, art_frei FROM dokument WHERE paperless_id BETWEEN %s AND %s", (BASE, BASE + 9)))
check(rows == {1: ("Bescheinigung", "Lohnsteuerbescheinigung"), 2: ("Beitragsänderung", "Versicherung"), 3: ("Rechnung", "")}, rows)
d = c.get(f"/api/dokument/{BASE + 1}/korrektur").json()
check(d["art"] == "Bescheinigung" and d["art_frei"] == "Lohnsteuerbescheinigung" and len(d["arten"]) == len(arten.ARTEN), d)
check(c.post(f"/api/dokument/{BASE + 2}", json={"art": "Werbeprospekt"}).status_code == 400, "nur feste arten")
d = c.post(f"/api/dokument/{BASE + 2}", json={"art": "Mitteilung"}).json()
check(d["art"] == "Mitteilung" and d["kategorie"] is None or d["art"] == "Mitteilung", d)
d = c.get("/api/suche", params={"q": "art:Lohnsteuerbescheinigung"}).json()
check([x["id"] for x in d["dokumente"]] == [BASE + 1], "art: findet auch die genaue bezeichnung")
with connect() as conn:
    conn.execute("DELETE FROM dokument WHERE paperless_id BETWEEN %s AND %s", (BASE, BASE + 9)); conn.commit()
print("arten ok", ok)
