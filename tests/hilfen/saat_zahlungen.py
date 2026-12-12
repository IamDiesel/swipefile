"""Saat fuer die Tests rund um Zahlungen und Splitwise: raeumt deren Tabellen, legt Amazon-Mails, ein Splitwise-Konto
und Ausgaben in der Attrappe an und liest einen Kontoauszug ein (mit --ohne-import nur als Datei bereitgelegt)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import os
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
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
if "--ohne-import" in sys.argv:   # der Test laedt den Auszug selbst ueber die Oberflaeche hoch
    open(umgebung.WORK / "umsatz.csv", "wb").write(CSV)
else:
    print(json.dumps(c.post("/api/zahlungen/import", files={"datei": ("umsatz.csv", CSV, "text/csv")}).json()["abgleich"]))
