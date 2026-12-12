"""Kartenregeln rueckwirkend: Ein frueher als "zur Kenntnis" abgelegtes Schreiben mit Beitragserhoehung und
Sonderkuendigungsrecht wird zur Karte; die Frist zaehlt ab dem Datum des Schreibens, eine abgelaufene steht nur im Grund.
Andere Schreiben bleiben liegen, und ein zweiter Lauf findet nichts mehr."""
import json
import sys
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("nachtragen")
umgebung.datenbank()
from brainmanager.core import aufgaben
from brainmanager.core.db import connect
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
BASE = 981000
DOCS = [BASE + 1, BASE + 2, BASE + 3, BASE + 4]
TEXTS = {
    BASE + 1: ("2026-03-02", "Ihr Beitrag erhöht sich zum 1. April von 45,10 EUR auf 48,30 EUR. Sie haben ein Sonderkündigungsrecht innerhalb eines Monats nach Zugang."),
    BASE + 2: ("2026-12-01", "Der Beitrag steigt ab 1. Februar auf 21,90 EUR. Ihr Sonderkündigungsrecht können Sie bis zum 31.12.2026 ausüben."),
    BASE + 3: ("2026-11-20", "Vielen Dank für Ihre Anfrage. Unser Angebot ist gültig bis 15.12.2026."),
    BASE + 4: ("2026-05-05", "Anbei Ihre Jahresübersicht. Es ändert sich nichts."),
}
with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE paperless_id = ANY(%s)", (DOCS,)); conn.execute("DELETE FROM dokument WHERE paperless_id = ANY(%s)", (DOCS,))
    for doc, (written, text) in TEXTS.items():
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, datum) VALUES (%s, 'Nachtragen', 'Test AG', %s)", (doc, written))
        conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (%s, 0, 'Steckbrief'), (%s, 1, %s)", (doc, doc, text))
        rec = {"aktion": "ablegen", "titel": "Zur Kenntnis", "begruendung": "Zur Kenntnis.", "faellig": "", "beleg": "", "todo": {"schritte": []}, "zusatz": []}
        conn.execute("INSERT INTO aufgabe (paperless_id, titel, grund, status, empfehlung) VALUES (%s, 'Zur Kenntnis', '', 'abgelegt', %s)", (doc, json.dumps(rec)))
    conn.commit()
    counted = aufgaben.backfill_notices(conn, today=date(2026, 12, 10), only=DOCS)
    status = dict(conn.execute("SELECT paperless_id, status FROM aufgabe WHERE paperless_id = ANY(%s)", (DOCS,)).fetchall())
check([x["dokument"] for x in counted] == [BASE + 1, BASE + 2, BASE + 3], f"gefunden {counted}")
check(set(status.values()) == {"abgelegt"}, "ohne --anlegen bleibt alles liegen")
with connect() as conn:
    aufgaben.backfill_notices(conn, today=date(2026, 12, 10), apply=True, only=DOCS)
    rows = {r[0]: r[1:] for r in conn.execute("SELECT paperless_id, status, faellig, grund, empfehlung FROM aufgabe WHERE paperless_id = ANY(%s)", (DOCS,))}
old, new, offer, nothing = (rows[d] for d in DOCS)
check(old[0] == "offen" and old[1] is None and "kündigen. Die Frist lief am 2.4.2026 ab." in old[2] and "Schreiben vom 2.3.2026" in old[2], f"alte erhoehung {old[:3]}")
check(old[3]["beitrag_neu"] == 48.3 and old[3]["regel"] == "beitragserhoehung" and old[3]["rueckwirkend"] == "2026-12-10", old[3])
check(new[0] == "offen" and new[1] == date(2026, 12, 31) and "bis 31.12.2026" in new[2], f"frist noch offen {new[:3]}")
check(offer[0] == "offen" and offer[3]["regel"] == "angebot" and offer[1] == date(2026, 12, 15), f"angebot {offer[:3]}")
check(nothing[0] == "abgelegt", "ohne regel bleibt es abgelegt")
with connect() as conn:
    check(aufgaben.backfill_notices(conn, today=date(2026, 12, 10), only=DOCS) == [], "zweiter lauf findet nichts")
    conn.execute("DELETE FROM aufgabe WHERE paperless_id = ANY(%s)", (DOCS,)); conn.execute("DELETE FROM dokument WHERE paperless_id = ANY(%s)", (DOCS,)); conn.commit()
print("nachtragen ok", ok)
