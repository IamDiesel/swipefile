import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import os, sys, json, subprocess, zipfile, io, csv, shutil
shutil.rmtree(os.environ["BM_SICHERUNG_DIR"], ignore_errors=True)
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
api.api_zahlungen._amazon_mails.update(laeuft=False, gesucht_ab="2026-01-01")
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'")
    mail_id = conn.execute("INSERT INTO eintrag (modul, art, extern_id, titel, absender, text, empfangen) VALUES ('mail','mail','beleg-test/1','Bon REWE','REWE','30,00','2026-12-01 10:00+01') RETURNING id").fetchone()[0]
    conn.commit()
z = {p["empfaenger"].split()[0]: p for p in c.get("/api/zahlungen").json()["zahlungen"]}
card = c.post(f"/api/zahlungen/{z['REWE']['id']}/splitwise", json={"notiz": "Wocheneinkauf", "teilbetrag": "12,00", "belege": [f"mail:{mail_id}"]}).json()["karte"]
before = c.get("/api/zahlungen").json(); cards_before = c.get("/api/splitwise").json()
# 1) Sicherung enthaelt Zahlungen und Karten
b = c.post("/api/sicherung", json={"zugaenge": False, "anhaenge": False}).json()
names = zipfile.ZipFile(f"{os.environ['BM_SICHERUNG_DIR']}/{b['name']}").namelist()
check(all(f"db/{t}.csv" in names for t in ("zahlung", "zahlung_import", "splitwise_karte", "verknuepfung")) and "dateien/einstellungen.json" in names, f"inhalt {names}")
listing = c.get("/api/sicherung").json()["sicherungen"][0]
check(listing["zahlungen"] == 9 and listing["karten"] == 6, f"liste {listing}")
# 2) Neuer Rechner: die Tabellen fuer Zahlungen gibt es noch nicht -> Wiederherstellen legt sie an und uebernimmt alles
with connect() as conn:
    conn.execute("DROP TABLE IF EXISTS splitwise_karte, zahlung, zahlung_ausblenden, zahlung_import CASCADE"); conn.commit()
r0 = c.post("/api/sicherung/wiederherstellen", json={"name": b["name"], "bestaetigt": True}); print(r0.status_code, r0.text[:600]); out = r0.json()
check(not out["uebersprungen"] and out["tabellen"]["zahlung"] == 9 and out["tabellen"]["splitwise_karte"] == 6, f"wiederhergestellt {out.get('uebersprungen')} {out['tabellen'].get('zahlung')}")
after = c.get("/api/zahlungen").json()
check([p["uuid"] for p in after["zahlungen"]] == [p["uuid"] for p in before["zahlungen"]] and after["summe_ab"] == before["summe_ab"], "zahlungen gleich, uuids gleich")
d = c.get(f"/api/adressen/{z['REWE']['adresse']}").json()["karte"]
check(d["uuid"] == card["uuid"] and d["notiz"] == "Wocheneinkauf" and d["teilbetrag"] == "12.00" and d["vorgelegt_von"] == "ich" and [x["adresse"] for x in d["belege"]] == [f"mail:{mail_id}"], f"karte gleich {d}")
cards_after = c.get("/api/splitwise").json()
check(len(cards_after["offen"]) == len(cards_before["offen"]) and len(cards_after["erkannt"]) == len(cards_before["erkannt"]), "stapel gleich")
new = c.post(f"/api/zahlungen/{z['Klarna']['id']}/splitwise", json={}).json(); check(new["karte"]["id"] > max(x["id"] for x in cards_before["offen"] + cards_before["erkannt"]), "zaehler weiter")
# 3) Sicherung von vor den Splitwise-Karten: Entscheidungen an der Zahlung ziehen auf Karten um
src = zipfile.ZipFile(f"{os.environ['BM_SICHERUNG_DIR']}/{b['name']}")
oldname = "brainmanager-sicherung-2026-12-01_120000.zip"
with zipfile.ZipFile(f"{os.environ['BM_SICHERUNG_DIR']}/{oldname}", "w") as dst:
    for entry in src.namelist():
        if entry == "db/splitwise_karte.csv":
            continue
        data = src.read(entry)
        if entry == "db/zahlung.csv":
            rows = list(csv.reader(io.StringIO(data.decode())))
            h = rows[0]; i = {n: k for k, n in enumerate(h)}
            for r in rows[1:]:
                if r[i["zweck"]].startswith("302-2222222"):
                    r[i["stand"]] = "nicht_teilen"; r[i["beschreibung"]] = "Alt entschieden"
            buf = io.StringIO(); csv.writer(buf, lineterminator="\n").writerows(rows); data = buf.getvalue().encode()
        if entry == "manifest.json":
            m = json.loads(data); m["tabellen"].pop("splitwise_karte", None); data = json.dumps(m).encode()
        dst.writestr(entry, data)
out = c.post("/api/sicherung/wiederherstellen", json={"name": oldname, "bestaetigt": True}).json()
check(out.get("splitwise_karten", 0) >= 5, f"karten aus alten zahlungen {out.get('splitwise_karten')}")
k = c.get("/api/splitwise").json()
old = [x for x in k["entschieden"] if x["zweck"].startswith("302-2222222")]
check(old and old[0]["stand"] == "nicht_teilen" and old[0]["beschreibung"] == "Alt entschieden" and old[0]["entschieden_von"] == "ich", f"alte entscheidung {old}")
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'"); conn.commit()
print("backupflow ok", ok)
