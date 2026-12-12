import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import os, sys, json, time, subprocess
sys.path.insert(0, str(umgebung.ROOT)); sys.path.insert(0, str(umgebung.ROOT / "tests"))
from test_mail import mail
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core.db import connect
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
# Ausgangslage: Import aus payflow3 (Karten ohne Mails), dann die Mails der Testbestellungen entfernen
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'amz-test/%%' OR extern_id LIKE 'imap-test/%%'"); conn.commit()
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app)
ORDER = mail(subject="Bestellt", sender="Amazon.de <bestellbestaetigung@amazon.de>",
             body="Bestellt\n302-2222222-2222222\n* Gartenschere Profi, rostfrei | 21 cm\n Menge: 1\n 10.00 EUR\nSumme\n 10.00 EUR\n")
calls = []
class FakeMail:
    def status(self): return {"zustand": "bereit"}
    def sync(self, known=frozenset()): return []
    def fetch_from(self, senders, since, before, known=frozenset(), limit=600):
        calls.append((senders, since, before)); time.sleep(0.5)
        from brainmanager.modules.mail.imap import parse_message
        e = parse_message(ORDER, "imap-test/INBOX/1/41", "Test"); e.meta["nur_archiv"] = "ja"
        return ([] if e.external_id in known else [e]), {}
api.modules["mail"] = FakeMail()
e0 = json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])); e0.pop("splitwise.mails_ab", None); e0.pop("splitwise.mails_bis", None); json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
api.api_zahlungen._amazon_mails.update(laeuft=False, gesucht_ab=None, gesucht_bis=None, neu=0, gefunden=0, fehler="")
k = c.get("/api/splitwise").json()
check(k["mails"]["laeuft"] is True, f"startet beim oeffnen {k['mails']}")
card = [x for x in k["offen"] if x["zweck"].startswith("302-2222222")][0]
check(not (card["bestellung"] or {}).get("artikel"), "noch ohne produkt")
for _ in range(40):
    m = c.get("/api/splitwise/mails").json()
    if not m["laeuft"]: break
    time.sleep(0.2)
check(m["neu"] == 1 and m["gefunden"] >= 1 and m["gesucht_ab"] == "2026-04-24" and not m["fehler"], f"ergebnis {m}")
check(calls[0][0] == api.api_zahlungen.amazon.SENDERS and str(calls[0][1]) == "2026-04-24", f"aufruf {calls}")
k = c.get("/api/splitwise").json()
card = [x for x in k["offen"] if x["zweck"].startswith("302-2222222")][0]
check(card["bestellung"]["artikel"][0]["name"].startswith("Gartenschere Profi") and card["beschreibung"] == "Amazon: Gartenschere Profi", f"karte {card['beschreibung']} {card['bestellung']}")
check(k["mails"]["laeuft"] is False and len(calls) == 1, "kein zweiter lauf beim naechsten oeffnen")
with connect() as conn:
    meta = conn.execute("SELECT meta FROM eintrag WHERE extern_id = 'imap-test/INBOX/1/41'").fetchone()[0]
check(meta["nur_archiv"] == "ja", "als archiv gespeichert")
# Stichtag frueher -> sucht erneut ab dem neuen Tag
c.post("/api/splitwise/stichtag", json={"tag": "2026-03-01"})
k = c.get("/api/splitwise").json()
for _ in range(40):
    m = c.get("/api/splitwise/mails").json()
    if not m["laeuft"]: break
    time.sleep(0.2)
check(len(calls) == 2 and str(calls[1][1]) == "2026-02-22" and m["neu"] == 0, f"frueherer stichtag {calls} {m}")
# Luecke: letzte Suche vor 20 Tagen -> beim Oeffnen wird die Zeit seither nachgeholt, sonst nichts
from datetime import date, timedelta
check(json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"]))["splitwise.mails_bis"] == date.today().isoformat(), "bis gemerkt")
n = len(calls); c.get("/api/splitwise"); time.sleep(0.3); check(len(calls) == n, "frisch gesucht: kein neuer lauf")
old_day = (date.today() - timedelta(days=20)).isoformat()
api.api_zahlungen._amazon_mails["gesucht_bis"] = old_day
c.get("/api/splitwise")
for _ in range(40):
    if not c.get("/api/splitwise/mails").json()["laeuft"]: break
    time.sleep(0.2)
check(len(calls) == n + 1 and str(calls[-1][1]) == (date.today() - timedelta(days=22)).isoformat(), f"luecke nachgeholt {calls[-1]}")
m = c.get("/api/splitwise/mails").json(); check(m["gesucht_ab"] == "2026-02-22" and m["gesucht_bis"] == date.today().isoformat(), f"zeitraum {m}")
calls.pop()
# Erneut suchen von Hand
r = c.post("/api/splitwise/mails", json={"erneut": True}).json(); check(r["laeuft"] is True, "von hand")
for _ in range(40):
    if not c.get("/api/splitwise/mails").json()["laeuft"]: break
    time.sleep(0.2)
check(len(calls) == 3, "drei laeufe")
# kein Postfach -> Meldung
api.modules.pop("mail")
check(c.post("/api/splitwise/mails", json={"erneut": True}).status_code == 400, "ohne postfach")
c.post("/api/splitwise/stichtag", json={"tag": "2026-05-01"})
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'imap-test/%%'"); conn.commit()
print("mailjob ok", ok)
