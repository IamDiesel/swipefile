import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import os, sys, json, subprocess, httpx
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core.db import connect
F = umgebung.SPLITWISE_URL
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def setting(**kw):
    e = json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])); e.update(kw); json.dump(e, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
api.api_zahlungen._amazon_mails.update(laeuft=False, gesucht_ab="2026-01-01")   # kein Postfach in der Testumgebung
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'")
    mail_id = conn.execute("INSERT INTO eintrag (modul, art, extern_id, titel, absender, absender_adresse, text, empfangen) VALUES "
                           "('mail','mail','beleg-test/1','Ihr Einkauf bei REWE','REWE','bon@rewe.de','Summe 30,00 EUR','2026-12-01 10:00+01') RETURNING id").fetchone()[0]
    conn.commit()
z = {p["empfaenger"].split()[0]: p for p in c.get("/api/zahlungen").json()["zahlungen"]}
rewe, klarna, gehalt = z["REWE"], z["Klarna"], z["Arbeitgeber"]
march = [p for p in c.get("/api/zahlungen?monat=2026-03").json()["zahlungen"]][0]
check(rewe["karte"] is None and klarna["karte"] is None and march["karte"] is None, "ohne karten")
check(c.get("/api/zahlungen?splitwise=ohne").json()["anzahl"] == 4 and c.get("/api/zahlungen?splitwise=offen").json()["anzahl"] == 3, "filter ohne/offen")
# 1) Die lokale KI schlaegt im Gespraech vor, du bestaetigst: REWE mit Teilbetrag 10,20 -> passt auf eine Ausgabe in Splitwise
offers = api.api_chat._resolve_card_offers(connect().__enter__(), [{"zahlung": rewe["adresse"], "beschreibung": "Einkauf", "notiz": "Wocheneinkauf", "teilbetrag": "10,20", "belege": [f"mail:{mail_id}", "mail:999999"]},
                                                          {"zahlung": gehalt["adresse"], "beschreibung": "x", "notiz": "", "teilbetrag": "", "belege": []},
                                                          {"zahlung": "zahlung:999999", "beschreibung": "x", "notiz": "", "teilbetrag": "", "belege": []}], False)
check(len(offers) == 1 and offers[0]["teilbetrag"] == "10.20" and offers[0]["belege"] == [f"mail:{mail_id}"] and offers[0]["titel"] == "REWE Markt", f"vorschlag geprueft {offers}")
setting(**{"claude.zahlungen": False})
check(api.api_chat._resolve_card_offers(connect().__enter__(), offers, True) == [], "online ohne freigabe nichts")
saved = c.post("/api/auftrag/uebernehmen", json={"splitwise": offers, "ort": "lokal"}).json()
check(saved.get("splitwise") == 1 and not saved.get("fehler"), f"uebernommen {saved}")
d = c.get(f"/api/adressen/{rewe['adresse']}").json()
k = d["karte"]
check(k["vorgelegt_von"] == "lokale_ki" and k["notiz"] == "Wocheneinkauf" and k["teilbetrag"] == "10.20" and k["stand"] == "schon_drin" and k["splitwise_id"] == 904
      and k["entschieden_von"] == "automatisch" and [b["adresse"] for b in k["belege"]] == [f"mail:{mail_id}"], f"karte rewe {k}")
check(d["richtung"] == "ab", "richtung im blatt")
# 2) Du legst Klarna vor, mit Notiz und Teilbetrag; Eingaenge gehen nicht
r = c.post(f"/api/zahlungen/{gehalt['id']}/splitwise", json={}); check(r.status_code == 400 and "Abbuchungen" in r.text, "eingang nicht")
r = c.post(f"/api/zahlungen/{klarna['uuid']}/splitwise", json={"notiz": "Schuhe für beide", "teilbetrag": "20,00"}).json()
kk = r["karte"]; check(r["neu"] and kk["vorgelegt_von"] == "ich" and kk["teilbetrag"] == "20.00" and kk["betrag_splitwise"] == "20.00" and kk["stand"] == "offen"
                       and kk["beschreibung"] == "Klarna Bank AB", f"klarna {kk}")
r = c.post(f"/api/zahlungen/{klarna['id']}/splitwise", json={"notiz": "Schuhe für Anne und mich"}).json(); check(not r["neu"] and r["karte"]["notiz"] == "Schuhe für Anne und mich" and r["karte"]["teilbetrag"] == "20.00", "ergaenzen")
check(c.post(f"/api/splitwise/{kk['id']}/felder", json={"teilbetrag": "abc"}).status_code == 400, "teilbetrag kaputt")
check(c.post(f"/api/splitwise/{kk['id']}/felder", json={"teilbetrag": "50"}).status_code == 400, "teilbetrag zu gross")
check(c.post(f"/api/splitwise/{kk['id']}/felder", json={"teilbetrag": ""}).json()["karte"]["teilbetrag"] is None, "ganzer betrag")
# Belege: nur Briefe und Mails
check(c.post("/api/verknuepfungen", json={"von": gehalt["adresse"], "zu": kk["adresse"]}).status_code == 400, "zahlung ist kein beleg")
out = c.post("/api/verknuepfungen", json={"von": f"mail:{mail_id}", "zu": kk["adresse"]}).json(); check(out["weg"] == "beleg", f"beleg {out}")
# 3) Teilen mit Teilbetrag: in Splitwise steht nur der Teil
d = c.post(f"/api/splitwise/{kk['id']}/entscheidung", json={"aktion": "teilen", "teilbetrag": "20,00", "notiz": "Schuhe", "trotzdem": True}).json()
e = httpx.get(F + "_state", headers={"Authorization": "Bearer geheim"}).json()["expenses"][-1]
check(d["ok"] and d["uebertragen"] and e["cost"] == "20.00" and e["users__0__owed_share"] == "10.00" and e["users__0__paid_share"] == "20.00", f"geteilt {e}")
k = c.get(f"/api/adressen/{klarna['adresse']}").json()["karte"]
check(k["stand"] == "geteilt" and k["entschieden_von"] == "ich" and k["teilbetrag"] == "20.00" and k["notiz"] == "Schuhe" and len(k["anteile"]) == 2 and k["belege"], f"in der zahlung {k}")
check(c.post(f"/api/zahlungen/{klarna['id']}/splitwise", json={}).status_code == 400, "entschiedene nicht noch einmal")
check(c.get("/api/zahlungen?splitwise=drin").json()["anzahl"] >= 3, "filter drin")
# 4) Claude legt auf Zuruf vor: nur mit beiden Freigaben
check(c.post(f"/cloud/zahlungen/{march['id']}/splitwise", json={}).status_code == 403, "claude ohne freigabe")
setting(**{"claude.zahlungen": True})
r = c.post(f"/cloud/zahlungen/{march['id']}/splitwise", json={})
check(r.status_code == 403 and "vorschlagen" in r.json()["detail"], "claude ohne vorschlagen")
setting(**{"claude.vorschlagen": True})
r = c.post(f"/cloud/zahlungen/{march['uuid']}/splitwise", json={"notiz": "Ladekabel", "belege": [f"mail:{mail_id}"]}).json()
check(r["ok"] and r["karte"]["vorgelegt_von"] == "claude" and r["karte"]["notiz"] == "Ladekabel" and r["belege"] == [f"mail:{mail_id}"], f"claude legt vor {r}")
check(r["karte"]["stand"] == "schon_drin", "gleich abgeglichen (7,77 stand schon drin)")
# Stichtag spaeter: selbst vorgelegte Karten bleiben
c.post("/api/splitwise/stichtag", json={"tag": "2026-11-01"})
check(c.get(f"/api/adressen/{march['adresse']}").json()["karte"] is not None, "vorgelegte bleibt beim stichtag")
c.post("/api/splitwise/stichtag", json={"tag": "2026-05-01"})
# 5) Claude entscheidet: wird vermerkt
setting(**{"claude.splitwise": True})
open_card = c.get("/api/splitwise").json()["offen"][0]
r = c.post(f"/cloud/splitwise/{open_card['uuid']}/entscheidung", json={"aktion": "nicht", "notiz": "nur für mich"}).json()
check(r["karte"]["entschieden_von"] == "claude" and r["karte"]["notiz"] == "nur für mich", f"claude entscheidet {r['karte']}")
ent = [x for x in c.get("/api/splitwise").json()["entschieden"] if x["id"] == open_card["id"]][0]
check(ent["entschieden_von"] == "claude", "in der liste")
cz = c.get("/cloud/splitwise").json(); check(cz["darf_vorlegen"] is True, "darf vorlegen")
# Zurueck in den Stapel: wer entschieden hat, ist wieder leer
r = c.post(f"/api/splitwise/{open_card['id']}/entscheidung", json={"aktion": "zurueck"}).json(); check(r["karte"]["entschieden_von"] is None, "zurueck")
setting(**{"claude.zahlungen": False, "claude.vorschlagen": False, "claude.splitwise": False})
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'"); conn.commit()
print("payflow4 ok", ok)
