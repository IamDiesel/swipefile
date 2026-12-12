import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import os, sys, json, subprocess
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
from datetime import date
from fastapi.testclient import TestClient
from brainmanager import api
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
api.api_zahlungen._amazon_mails.update(laeuft=False, gesucht_ab="2026-01-01", gesucht_bis=date.today().isoformat())
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
today = date.today().isoformat()
n = c.get("/api/zahlungen").json()["anzahl"]
for bad in ({"datum": today, "betrag": "", "empfaenger": "x"}, {"datum": "2031-01-01", "betrag": "2", "empfaenger": "x"}, {"datum": today, "betrag": "2"}, {"datum": today, "betrag": "0", "empfaenger": "x"}):
    check(c.post("/api/zahlungen", json=bad).status_code == 400, f"unsinn {bad}")
r = c.post("/api/zahlungen", json={"datum": today, "betrag": "2,00", "empfaenger": "Bäckerei Schmidt", "zweck": "Brötchen"}).json()
z = r["zahlung"]; check(z["quelle"] == "manuell" and z["betrag"] == "2.00" and z["titel"] == "Bäckerei Schmidt" and r["karte"] is None and len(z["uuid"]) == 36, f"eingetragen {z}")
check(c.get("/api/zahlungen").json()["anzahl"] == n + 1 and c.get("/api/zahlungen?q=Brötchen").json()["anzahl"] == 1, "in der ablage und suche")
check(c.get(f"/api/adressen/{z['adresse']}").json()["von_hand"] is True, "blatt kennt von hand")
# Teilbetrag groesser als der Betrag: nichts bleibt zurueck
check(c.post("/api/zahlungen", json={"datum": today, "betrag": "2", "empfaenger": "X", "splitwise": True, "teilbetrag": "5"}).status_code == 400 and c.get("/api/zahlungen").json()["anzahl"] == n + 1, "nichts halbes")
# die KI schlaegt vor, du bestaetigst: Zahlung + Karte
offers = api.api_chat._resolve_manual_payments([{"datum": today, "betrag": "2 €", "empfaenger": "Kiosk", "zweck": "Zeitung", "splitwise": True, "teilbetrag": ""},
                                       {"datum": today, "betrag": "abc", "empfaenger": "x", "zweck": "", "splitwise": False, "teilbetrag": ""},
                                       {"datum": "2031-05-05", "betrag": "3", "empfaenger": "x", "zweck": "", "splitwise": False, "teilbetrag": ""}])
check(len(offers) == 1 and offers[0]["betrag"] == "2.00", f"geprueft {offers}")
saved = c.post("/api/auftrag/uebernehmen", json={"zahlungen": offers, "ort": "online"}).json()
check(saved.get("zahlungen") == 1 and saved.get("splitwise") == 1 and not saved.get("fehler"), f"uebernommen {saved}")
kiosk = c.get("/api/zahlungen?q=Kiosk").json()["zahlungen"][0]
check(kiosk["karte"]["stand"] == "offen", "karte offen")
card = c.get(f"/api/adressen/{kiosk['adresse']}").json()["karte"]
check(card["vorgelegt_von"] == "online_ki" and card["notiz"] == "Zeitung", f"karte {card}")
# Loeschen: Kontoauszug nein, von Hand ja (mit offener Karte), geteilte nein
csv_pay = [p for p in c.get("/api/zahlungen").json()["zahlungen"] if p["quelle"] != "manuell"][0]
check(c.delete(f"/api/zahlungen/{csv_pay['id']}").status_code == 400, "kontoauszug nicht loeschbar")
check(c.delete(f"/api/zahlungen/{kiosk['uuid']}").status_code == 200 and c.get("/api/zahlungen?q=Kiosk").json()["anzahl"] == 0, "von hand geloescht")
e0 = json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])); e0["splitwise.uebertragen"] = True; json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
r = c.post("/api/zahlungen", json={"datum": today, "betrag": "8,00", "empfaenger": "Eisdiele", "splitwise": True}).json()
d = c.post(f"/api/splitwise/{r['karte']['id']}/entscheidung", json={"aktion": "teilen", "trotzdem": True}).json(); check(d["uebertragen"], "geteilt")
check(c.delete(f"/api/zahlungen/{r['zahlung']['id']}").status_code == 400, "geteilte bleibt")
# spaeter im Kontoauszug: als vermutlich doppelt gemeldet
H = '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Beguenstigter/Zahlungspflichtiger";"Kontonummer";"BLZ";"Betrag";"Waehrung";"Info"\n'
d8 = date.today().strftime("%d.%m.%Y")
out = c.post("/api/zahlungen/import", files={"datei": ("k.csv", (H + f'"DE1";"{d8}";"{d8}";"KARTENZAHLUNG";"Baeckerei 123";"Bäckerei Schmidt";"";"";"-2,00";"EUR";"Umsatz gebucht"\n').encode("cp1252"), "text/csv")}).json()
check(out["neu"] == 0 and out["vermutlich_doppelt"] == 1, f"spaeter im auszug {out['neu']} {out['vermutlich_doppelt']}")
print("manualflow ok", ok)
