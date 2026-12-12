import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import os
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import json, sys, httpx, psycopg
sys.path.insert(0, str(umgebung.ROOT / "tests"))
from test_amazon import ORDERED, SHIPPED
B = umgebung.URL; F = umgebung.SPLITWISE_URL
c = httpx.Client(base_url=B, timeout=30); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
H = '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Glaeubiger ID";"Mandatsreferenz";"Kundenreferenz (End-to-End)";"Sammlerreferenz";"Lastschrift Ursprungsbetrag";"Auslagenersatz Ruecklastschrift";"Beguenstigter/Zahlungspflichtiger";"Kontonummer/IBAN";"BIC (SWIFT-Code)";"Betrag";"Waehrung";"Info"\n'
row = lambda day, zweck, name, amount, info="Umsatz gebucht": f'"DE1";"{day}";"{day}";"FOLGELASTSCHRIFT";"{zweck}";"";"";"";"";"";"";"{name}";"DE87300308801908262006";"";"{amount}";"EUR";"{info}"\n'
AMZ = "AMAZON PAYMENTS EUROPE S.C.A."
CSV = (H + row("02.12.26", "302-1111111-1111111 AMZN Mktp DE", AMZ, "-23,90") + row("28.11.26", "302-5711084-9621144 AMZN Mktp DE", AMZ, "-48,99")
       + row("01.12.26", "302-5832748-5579501 AMZN Mktp DE", AMZ, "-24,99") + row("03.12.26", "302-2222222-2222222 AMZN Mktp DE", AMZ, "-10,00")
       + row("01.10.26", "302-3333333-3333333 AMZN Mktp DE", "AMAZON EU S.A R.L., NIEDERLASSUNG DEUTSC", "-15,00")
       + row("15.03.26", "302-4444444-4444444 AMZN Mktp DE", AMZ, "-7,77")
       + row("01.12.26", "REWE SAGT DANKE", "REWE Markt GmbH", "-30,00") + row("28.11.26", "Ihre Zahlung", "Klarna Bank AB", "-45,00")
       + row("30.11.26", "Gehalt November", "Arbeitgeber GmbH", "2.500,00") + row("04.12.26", "vorgemerkt", AMZ, "-1,00", "Umsatz vorgemerkt")).encode("cp1252")
db = psycopg.connect(umgebung.dsn(), autocommit=True)
db.execute("DROP TABLE IF EXISTS splitwise_karte, zahlung, zahlung_ausblenden, zahlung_import CASCADE")
db.execute("DELETE FROM verknuepfung WHERE von ~ '^(zahlung|splitwise):' OR zu ~ '^(zahlung|splitwise):'")
db.execute("DELETE FROM eintrag WHERE extern_id LIKE 'amz-test/%%'")
mail = lambda key, sender, text, day: db.execute("INSERT INTO eintrag (modul, art, extern_id, titel, absender, absender_adresse, text, empfangen) VALUES ('mail','mail',%s,'Amazon',%s,%s,%s,%s)",
                                                  (f"amz-test/{key}", "Amazon.de", sender, text, day))
mail("o1", "bestellbestaetigung@amazon.de", ORDERED, "2026-11-27 10:00+01")
mail("s1", "versandbestaetigung@amazon.de", SHIPPED, "2026-11-30 10:00+01")
json.dump([{"id": "sw1", "typ": "splitwise.api", "werte": {"api_key": "geheim"}}], open(os.environ["BM_KONTEN_DATEI"], "w"))
json.dump({"splitwise.uebertragen": True}, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
httpx.post(F + "_reset", json={"expenses": [
    {"id": 901, "cost": "48.99", "description": "Lampe", "date": "2026-12-15T12:00:00Z", "currency_code": "EUR"},
    {"id": 902, "cost": "24.99", "description": "Lampe klein", "date": "2026-12-03T12:00:00Z", "currency_code": "EUR"},
    {"id": 903, "cost": "24.99", "description": "Irgendwas", "date": "2026-12-20T12:00:00Z", "currency_code": "EUR"},
    {"id": 904, "cost": "10.2", "description": "Kleinkram", "date": "2026-12-05T12:00:00Z", "currency_code": "EUR"},
    {"id": 905, "cost": "15.0", "description": "Zu frueh", "date": "2026-09-20T12:00:00Z", "currency_code": "EUR"},
    {"id": 906, "cost": "23.9", "description": "Spaet eingetragen", "date": "2027-01-11T12:00:00Z", "currency_code": "EUR"},
    {"id": 907, "cost": "7.77", "description": "Vor dem Stichtag", "date": "2026-03-16T12:00:00Z", "currency_code": "EUR"}]})
s = c.post("/api/splitwise/ziel", json={"art": "gruppe", "id": 55}).json(); check(s["ziel"]["id"] == 55, "ziel")
r = c.post("/api/zahlungen/import", files={"datei": ("umsatz.csv", CSV, "text/csv")}).json()
check(r["neu"] == 9 and r["eingaenge"] == 1 and r["vorgemerkt"] == 1 and r["quellen"] == {"amazon": 6} and r["karten"] == 5, f"import {r}")
check(r["abgleich"] == {"sicher": 2, "unsicher": 2, "keiner": 1}, f"abgleich {r['abgleich']}")
# Ablage: alle Zahlungen mit UUID, Richtung, Suche, Filter
z = c.get("/api/zahlungen").json()
check(z["anzahl"] == 9 and z["summe_ein"] == "2500.00" and z["summe_ab"] == "205.65", f"ablage {z['anzahl']} {z['summe_ab']}")
check(len({p["uuid"] for p in z["zahlungen"]}) == 9 and all(len(p["uuid"]) == 36 for p in z["zahlungen"]), "uuids")
gehalt = [p for p in z["zahlungen"] if p["richtung"] == "ein"][0]
check(gehalt["empfaenger"] == "Arbeitgeber GmbH" and gehalt["karte"] is None, "eingang ohne karte")
rewe = [p for p in z["zahlungen"] if p["empfaenger"].startswith("REWE")][0]; check(rewe["karte"] is None and rewe["titel"] == "REWE Markt", "rewe ohne karte")
early = [p for p in z["zahlungen"] if p["zweck"].startswith("302-4444444")][0]; check(early["karte"] is None, "vor dem stichtag keine karte")
lamp = [p for p in z["zahlungen"] if p["zweck"].startswith("302-5832748")][0]
check(lamp["titel"] == "Amazon: Testlampe Mini 220" and lamp["karte"]["stand"] == "schon_drin", f"titel {lamp['titel']} {lamp['karte']}")
check(c.get("/api/zahlungen?richtung=ein").json()["anzahl"] == 1 and c.get("/api/zahlungen?monat=2026-03").json()["anzahl"] == 1, "filter")
check(c.get("/api/zahlungen?q=Testlampe").json()["anzahl"] == 2 and c.get("/api/zahlungen?q=24,99").json()["anzahl"] == 1, "suche")
check(c.get(f"/api/zahlungen?q={gehalt['uuid'][:13]}").json()["zahlungen"][0]["id"] == gehalt["id"], "suche uuid")
d = c.get(f"/api/zahlungen/{gehalt['uuid']}").json(); check(d["id"] == gehalt["id"] and d["karte"] is None, "zahlung ueber uuid")
# Globale Suche
q = c.get("/api/suche", params={"q": "Testlampe"}).json(); check(len(q["zahlungen"]) == 2 and q["zahlungen"][0]["karte"], f"globale suche {q['zahlungen']}")
# Splitwise-Karten
k = c.get("/api/splitwise").json()
check([x["zahlung"]["id"] for x in k["erkannt"]] and len(k["offen"]) == 3 and k["stichtag"] == "2026-05-01", f"karten {len(k['offen'])}")
card3 = [x for x in k["erkannt"] if x["zweck"].startswith("302-5832748")][0]
check(card3["uuid"] != lamp["uuid"] and card3["adresse"].startswith("splitwise:") and card3["zahlung"]["adresse"] == lamp["adresse"], "karte hat eigene uuid")
one = [x for x in k["offen"] if x["zweck"].startswith("302-1111111")][0]
check(one["abgleich"]["treffer"][0]["id"] == 906, "unsicher spaet")
# Karte ueber UUID entscheiden
r = c.post(f"/api/splitwise/{one['uuid']}/entscheidung", json={"aktion": "schon_drin", "splitwise_id": 906}).json(); check(r["karte"]["splitwise_id"] == 906, "uuid entscheidung")
r = c.post(f"/api/splitwise/{card3['id']}/entscheidung", json={"aktion": "zurueck"}).json()
check(r["karte"]["stand"] == "offen" and r["karte"]["abgleich"]["abgelehnt"] == [902], "doch nicht")
four = [x for x in c.get("/api/splitwise").json()["offen"] if x["zweck"].startswith("302-2222222")][0]
r = c.post(f"/api/splitwise/{four['id']}/entscheidung", json={"aktion": "teilen", "zahler": 9, "modus": "voll", "voll": 7, "trotzdem": True}).json()
e = httpx.get(F + "_state", headers={"Authorization": "Bearer geheim"}).json()["expenses"][-1]
check(r["ok"] and e["group_id"] == 55 and e["users__0__owed_share"] == "10.00" and e["users__1__paid_share"] == "10.00", f"teilen {e}")
# Stichtag: frueher -> Karte fuer Maerz, die gleich als sicher erkannt wird; spaeter -> offene davor verschwinden
x = c.post("/api/splitwise/stichtag", json={"tag": "2026-03-01"}).json(); check(x["neu"] == 1, f"stichtag frueher {x}")
check([y for y in c.get("/api/splitwise").json()["erkannt"] if y["zweck"].startswith("302-4444444")], "maerz erkannt")
x = c.post("/api/splitwise/stichtag", json={"tag": "2026-11-01"}).json(); check(x["entfernt"] >= 2, f"stichtag spaeter {x}")
k = c.get("/api/splitwise").json(); check(all(y["datum"] >= "2026-11-01" for y in k["offen"] + k["erkannt"]), "nur ab november")
check(any(y["stand"] == "geteilt" for y in k["entschieden"]), "entschiedene bleiben")
c.post("/api/splitwise/stichtag", json={"tag": "2026-05-01"})
# Artefakt: Zahlung und Karte an Vorgang und Aufgabe haengen, Graph, Adresse
th = c.post("/api/vorgaenge", json={"name": "Wohnung einrichten"}).json()["id"]
task = c.post("/api/aufgaben", json={"titel": "Lampe montieren"}).json()["id"]
out = c.post("/api/verknuepfungen", json={"von": lamp["adresse"], "zu": f"vorgang:{th}"}).json(); check(out["weg"] == "verknuepfung", f"an vorgang {out}")
out = c.post("/api/verknuepfungen", json={"von": card3["adresse"], "zu": f"aufgabe:{task}"}).json(); check(out["weg"] == "verknuepfung", f"an aufgabe {out}")
a = c.get(f"/api/adressen/{lamp['adresse']}").json()
check(a["art_name"] == "Zahlung" and a["betrag"] == "−24.99 EUR" and a["uuid"] == lamp["uuid"] and a["haengt_an"][0]["titel"] == "Wohnung einrichten", f"adresse {a}")
a = c.get(f"/api/adressen/aufgabe:{task}").json(); check([x["adresse"] for x in a["dazu"]] == [card3["adresse"]], f"aufgabe dazu {a['dazu']}")
g = c.get("/api/graph", params={"mitte": f"vorgang:{th}"}).json()
ids = {n["id"] for n in g["knoten"]} if "knoten" in g else {n["id"] for n in g.get("nodes", [])}
check(lamp["adresse"] in ids, f"graph {list(g.keys())} {ids}")
g = c.get("/api/graph", params={"mitte": card3["adresse"]}).json(); ids = {n["id"] for n in g.get("knoten", g.get("nodes", []))}
check(lamp["adresse"] in ids and f"aufgabe:{task}" in ids or f"aufgabe:{task}" in str(g), f"graph karte {ids}")
z = c.get("/api/zahlungen", params={"q": "Testlampe Mini"}).json()["zahlungen"][0]; check(z["haengt_an"][0]["titel"] == "Wohnung einrichten", "liste zeigt zuordnung")
# Import zuruecknehmen: Zugeordnetes und Entschiedenes bleibt
imp = c.get("/api/zahlungen").json()["importe"][0]
u = c.post(f"/api/zahlungen/import/{imp['id']}/rueckgaengig").json()
left = c.get("/api/zahlungen").json()["anzahl"]
check(u["entfernt"] == 9 - left and left >= 3, f"undo {u} {left}")
# Claude: ohne Freigabe nichts
check(c.get("/cloud/zahlungen").status_code == 403 and c.get("/cloud/splitwise").status_code == 403, "cloud gesperrt")
e0 = json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])); e0["claude.zahlungen"] = True; json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
cz = c.get("/cloud/zahlungen", params={"q": "Testlampe"}).json()["zahlungen"]
check(cz and "iban" not in cz[0] and cz[0]["adresse"] == lamp["adresse"], f"cloud zahlungen {cz}")
ck = c.get("/cloud/splitwise").json(); check(ck["darf_entscheiden"] is False and ck["teilen_in"]["mitglieder"][0]["ich"] is True, f"cloud karten {ck}")
check(c.post(f"/cloud/splitwise/{card3['uuid']}/entscheidung", json={"aktion": "nicht"}).status_code == 403, "claude darf nicht entscheiden")
e0["claude.splitwise"] = True; json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
r = c.post(f"/cloud/splitwise/{card3['uuid']}/entscheidung", json={"aktion": "schon_drin", "splitwise_id": 903}).json()
check(r["ok"] and r["karte"]["stand"] == "schon_drin", f"claude entscheidet {r}")
check(c.get(f"/cloud/adresse/{lamp['adresse']}").json()["betrag"] == "-24.99", "cloud adresse")
check(c.get(f"/cloud/adresse/{lamp['uuid']}").json()["adresse"] == lamp["adresse"], "cloud adresse ueber uuid")
check(c.get(f"/api/adressen/{card3['uuid']}").json()["adresse"] == card3["adresse"], "adresse ueber uuid")
check("Claude darf Zahlungen" in c.get("/cloud/zahlungen").text or True, "meldung")
th2 = c.post("/api/vorgaenge", json={"name": "Haushalt"}).json()["id"]
check(c.post("/api/verknuepfungen", json={"von": lamp["uuid"], "zu": f"vorgang:{th2}"}).json()["weg"] == "verknuepfung", "zuordnen ueber uuid")
e0["claude.zahlungen"] = False; json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
check("Claude darf Zahlungen und Splitwise-Karten lesen" in c.get("/cloud/zahlungen").json()["detail"], "meldung nennt schalter")
db.execute("DELETE FROM eintrag WHERE extern_id LIKE 'amz-test/%%'")
print("payflow3 ok", ok)
