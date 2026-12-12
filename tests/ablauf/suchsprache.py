"""Suchsprache in der Suche und beim Nachschlagen der KI: Wortfolge, Ausschluss, ODER, *, absender:, jahr:, kategorie:, art:.
Die lokale KI ist im Test nicht erreichbar: Die Briefe kommen nach Datum, mit Hinweis."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("suchsprache")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import nachschlagen
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
BASE = 982000
LETTERS = [  # nr, absender, datum, kategorie, art, text
    (1, "Suchtest Versicherung AG", "2024-03-01", "Versicherung", "Beitragsanpassung", "Ihre Hausratversicherung: Kündigung zum\nJahresende ist möglich. Quaxzulage 12,00 EUR."),
    (2, "Suchtest Versicherung AG", "2025-03-01", "Versicherung", "Werbung", "Gewinnspiel! Quaxzulage jetzt sichern."),
    (3, "Suchtest Finanzamt", "2024-06-01", "Steuer", "Bescheid", "Bescheid über Quaxzulage für 2023."),
    (4, "Suchtest Finanzamt", "2022-06-01", "Steuer", "Bescheid", "Bescheid über Haftpflichtquax."),
]
with connect() as conn:
    conn.execute("DELETE FROM dokument WHERE paperless_id BETWEEN %s AND %s", (BASE, BASE + 99))
    conn.execute("DELETE FROM eintrag WHERE modul = 'mail' AND extern_id LIKE 'suchtest-%%'")
    for n, sender, day, cat, kind, text in LETTERS:
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, datum, kategorie, dokumenttyp) VALUES (%s, %s, %s, %s, %s, %s)",
                     (BASE + n, f"Suchtest {n}", sender, day, cat, kind))
        conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (%s, 0, 'Steckbrief'), (%s, 1, %s)", (BASE + n, BASE + n, text))
    conn.execute("INSERT INTO eintrag (modul, extern_id, art, titel, absender, text, empfangen) VALUES "
                 "('mail', 'suchtest-1', 'mail', 'Quaxzulage Info', 'Suchtest Versicherung AG', 'Mail zur Quaxzulage', '2024-05-01')")
    conn.commit()
ids = lambda d: sorted(x["id"] - BASE for x in d["dokumente"] if BASE < x["id"] < BASE + 99)
d = c.get("/api/suche", params={"q": "Quaxzulage"}).json()
check(not d["syntax"] and len(d["mails"]) == 1, f"einfache suche wie bisher {d['frage']} {d['mails']}")
d = c.get("/api/suche", params={"q": "Quaxzulage -Gewinnspiel"}).json()
check(d["syntax"] and ids(d) == [1, 3] and d["hinweis"], f"ausschluss im ganzen text {ids(d)}")
d = c.get("/api/suche", params={"q": '"Kündigung zum Jahresende"'}).json()
check(ids(d) == [1] and "Kündigung zum" in d["dokumente"][0]["auszug"], f"wortfolge ueber zeilenumbruch {ids(d)}")
d = c.get("/api/suche", params={"q": "Quaxzulage absender:Finanzamt"}).json()
check(ids(d) == [3] and d["mails"] == [], f"absender {ids(d)}")
d = c.get("/api/suche", params={"q": "Quax* jahr:2024"}).json()
check(ids(d) == [1, 3] and len(d["mails"]) == 1, f"jahr und stern {ids(d)} {len(d['mails'])}")
d = c.get("/api/suche", params={"q": "absender:suchtest jahr:2022-2024 kategorie:steuer"}).json()
check(ids(d) == [3, 4] and d["mails"] == [] and d["vertraege"] == [], f"nur filter {ids(d)}")
d = c.get("/api/suche", params={"q": "art:Bescheid Haftpflichtquax ODER Hausratversicherung"}).json()
check(ids(d) == [4] and d["frage"] == "Haftpflichtquax ODER Hausratversicherung art:Bescheid", f"oder und art {ids(d)} {d['frage']}")
check(c.get("/api/suche", params={"q": "x"}).status_code == 400, "zu kurz")
with connect() as conn:
    out = nachschlagen._search(conn, "Quaxzulage absender:Finanzamt")
    check(f"brief:{BASE + 3}#1" in out and f"brief:{BASE + 1}" not in out and "mail:" not in out, out)
    out = nachschlagen._search(conn, "Quaxzulage -Gewinnspiel jahr:2024")
    check(f"brief:{BASE + 1}#1" in out and f"brief:{BASE + 2}" not in out and "mail:" in out, out)
    conn.execute("DELETE FROM dokument WHERE paperless_id BETWEEN %s AND %s", (BASE, BASE + 99))
    conn.execute("DELETE FROM eintrag WHERE modul = 'mail' AND extern_id LIKE 'suchtest-%%'"); conn.commit()
print("suchsprache ok", ok)
