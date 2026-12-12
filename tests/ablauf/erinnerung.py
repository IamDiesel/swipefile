"""Taegliche Erinnerung per Mail: nur mit Schalter, ab 8 Uhr einmal am Tag (auch wenn der Rechner erst spaeter laeuft),
nur Zahlen und Daten, keine Mail, wenn nichts offen ist. Einschalten verlangt Versandfreigabe, Konto und Adresse."""
import sys, json
from datetime import date, datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("erinnerung")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api, api_einstellungen
from brainmanager.core import aufgaben, einstellungen, erinnerung, vertraege
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
T = date(2026, 12, 10)
check(erinnerung.due(datetime(2026, 12, 10, 8, 0), "2026-12-09") and not erinnerung.due(datetime(2026, 12, 10, 7, 59), "2026-12-09")
      and not erinnerung.due(datetime(2026, 12, 10, 15, 0), "2026-12-10") and erinnerung.due(datetime(2026, 12, 11, 9, 30), "2026-12-09"), "ab 8 uhr einmal am tag")
with connect() as conn:
    aufgaben.ensure_schema(conn); vertraege.ensure_schema(conn)
    check(erinnerung.compose({"karten": 0, "fristen": 0, "naechste": None, "ueberfaellig": 0, "heute": 0}, T) is None, "nichts offen: keine mail")
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Erinnerungstest%%'"); conn.commit()
    base = erinnerung.summary(conn, T)   # was andere Tests in der Datenbank liegen liessen
    for title, status, due, planned in [("Erinnerungstest A", "offen", T + timedelta(days=5), None), ("Erinnerungstest B", "offen", None, None),
                                        ("Erinnerungstest C", "angenommen", T - timedelta(days=1), None), ("Erinnerungstest D", "angenommen", None, T)]:
        conn.execute("INSERT INTO aufgabe (titel, grund, status, faellig, geplant, empfehlung) VALUES (%s, '', %s, %s, %s, %s)",
                     (title, status, due, planned, json.dumps({"aktion": "todo", "titel": title})))
    conn.commit()
    found = erinnerung.summary(conn, T)
delta = {key: found[key] - base[key] for key in ("karten", "fristen", "ueberfaellig", "heute")}
check(delta == {"karten": 2, "fristen": 1, "ueberfaellig": 1, "heute": 1}, (found, base))
subject, text = erinnerung.compose({"karten": 2, "fristen": 1, "naechste": T + timedelta(days=5), "ueberfaellig": 1, "heute": 1}, T)
check(subject == "BrainManager: 2 Karten warten, nächste Frist 15.12., 1 überfällig", subject)
check("warten 2 Karten" in text and "die nächste am 15.12.2026 (in 5 Tagen)" in text, text)
check("Erinnerungstest" not in erinnerung.compose(found, T)[1], "keine titel in der mail")
sent = []
send = lambda *args: sent.append(args)
with connect() as conn:
    check(erinnerung.run(conn, send, datetime(2026, 12, 10, 9)) == "aus" and not sent, "ohne schalter nichts")
    einstellungen.put(erinnerung.SWITCH, True); einstellungen.put(erinnerung.ACCOUNT, "imap:1"); einstellungen.put(erinnerung.TO, "ich@example.org")
    einstellungen.put(erinnerung.LAST, "2026-12-09")
    check(erinnerung.run(conn, send, datetime(2026, 12, 10, 7, 30)) == "nicht_faellig", "vor 8 uhr nicht")
    check(erinnerung.run(conn, send, datetime(2026, 12, 10, 9)) == "gesendet" and sent[-1][:2] == ("imap:1", "ich@example.org"), sent)
    check(erinnerung.run(conn, send, datetime(2026, 12, 10, 16)) == "nicht_faellig" and len(sent) == 1, "nur einmal am tag")
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Erinnerungstest%%'"); conn.commit()
# Einstellungen: einschalten nur mit Versandfreigabe
einstellungen.put(erinnerung.SWITCH, False)
d = c.get("/api/einstellungen/erinnerung").json()
check(d["an"] is False and d["versand_erlaubt"] is False and d["uhrzeit"] == 8, d)
r = c.post("/api/einstellungen/erinnerung", json={"an": True, "konto": "imap:1", "adresse": "ich@example.org"})
check(r.status_code == 400 and "versenden" in r.json()["detail"], r.json())
check(c.post("/api/einstellungen/erinnerung", json={"an": False, "adresse": "kein at"}).status_code == 400, "adresse geprueft")
check(c.post("/api/einstellungen/erinnerung/probe").status_code == 400, "probe nur eingeschaltet")
check(api_einstellungen._remind_tick() == "aus", "takt ohne schalter")
print("erinnerung ok", ok)
