import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
umgebung.datenbank()
import os, json
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
api.api_zahlungen._amazon_mails.update(laeuft=False, gesucht_ab="2026-01-01")
c = TestClient(api.app)
with connect() as conn:
    conn.execute("DROP TABLE IF EXISTS splitwise_karte, zahlung, zahlung_import CASCADE"); conn.commit()
H = '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Glaeubiger ID";"Mandatsreferenz";"Kundenreferenz (End-to-End)";"Sammlerreferenz";"Lastschrift Ursprungsbetrag";"Auslagenersatz Ruecklastschrift";"Beguenstigter/Zahlungspflichtiger";"Kontonummer/IBAN";"BIC (SWIFT-Code)";"Betrag";"Waehrung";"Info"\n'
row = lambda day, zweck, name, amount, mandat="M1", ref="R1": f'"DE1";"{day}";"{day}";"FOLGELASTSCHRIFT";"{zweck}";"";"{mandat}";"{ref}";"";"";"";"{name}";"DE87300308801908262006";"";"{amount}";"EUR";"Umsatz gebucht"\n'
a = row("05.11.26", "Miete", "Vermieter", "-900,00"); b = row("06.11.26", "Kaffee", "Baecker", "-3,20"); cc = row("07.11.26", "Strom", "Stadtwerke", "-80,00")
imp = lambda text, name="x.csv": c.post("/api/zahlungen/import", files={"datei": (name, text.encode("cp1252"), "text/csv")}).json()
r1 = imp(H + a + b + b); r2 = imp(H + b + b + cc); r3 = imp(H + b); r4 = imp(H + b + b + b); r5 = imp(H + cc + b + b + b + a)
print("1 a,b,b      neu", r1["neu"], "doppelt", r1["doppelt"])
print("2 b,b,c      neu", r2["neu"], "doppelt", r2["doppelt"])
print("3 b          neu", r3["neu"], "doppelt", r3["doppelt"])
print("4 b,b,b      neu", r4["neu"], "doppelt", r4["doppelt"])
print("5 alles, andere Reihenfolge neu", r5["neu"], "doppelt", r5["doppelt"], "| gesamt", c.get("/api/zahlungen").json()["anzahl"])
# anderes Exportformat: ohne Mandat/Referenz-Spalten, Datum vierstellig, Betrag ohne Vorzeichen-Spalte gleich
H2 = '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Beguenstigter/Zahlungspflichtiger";"Kontonummer";"BLZ";"Betrag";"Waehrung";"Info"\n'
r6 = imp(H2 + '"DE1";"05.11.2026";"05.11.2026";"FOLGELASTSCHRIFT";"Miete";"Vermieter";"DE87300308801908262006";"";"-900,00";"EUR";"Umsatz gebucht"\n')
print("6 anderes Format neu", r6["neu"], "vermutlich", r6["vermutlich_doppelt"], r6["vermutlich_beispiele"])
r6b = c.post("/api/zahlungen/import", files={"datei": ("x.csv", (H2 + '"DE1";"05.11.2026";"05.11.2026";"FOLGELASTSCHRIFT";"Miete";"Vermieter";"DE87300308801908262006";"";"-900,00";"EUR";"Umsatz gebucht"\n').encode("cp1252"), "text/csv")}, data={"doppelte": "einlesen"}).json()
print("6b trotzdem einlesen neu", r6b["neu"], "vermutlich", r6b["vermutlich_doppelt"])
# gleicher Umsatz, Verwendungszweck von der Bank anders umbrochen/gekuerzt
r7 = imp(H + row("07.11.26", "Strom Abschlag November", "Stadtwerke", "-80,00"))
print("7 anderer Verwendungszweck neu", r7["neu"], "vermutlich", r7["vermutlich_doppelt"])
r7b = imp(H + row("08.11.26", "302-A", "Amazon", "-9,99")); r7c = imp(H + row("08.11.26", "302-B", "Amazon", "-9,99") + row("08.11.26", "302-A", "Amazon", "-9,99"))
print("7c zweite Bestellung gleicher Preis am selben Tag neu", r7c["neu"], "doppelt", r7c["doppelt"], "vermutlich", r7c["vermutlich_doppelt"])
# Verwaiste Verknuepfungen: Karte mit Beleg und Kommentar, dann Import zuruecknehmen
with connect() as conn:
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'")
    mid = conn.execute("INSERT INTO eintrag (modul, art, extern_id, titel, absender, text, empfangen) VALUES ('mail','mail','beleg-test/9','Bon','X','t','2026-11-06 10:00+01') RETURNING id").fetchone()[0]; conn.commit()
r8 = imp(H + row("10.11.26", "Einkauf", "REWE", "-30,00"))
pay = [p for p in c.get("/api/zahlungen").json()["zahlungen"] if p["empfaenger"] == "REWE"][0]
card = c.post(f"/api/zahlungen/{pay['id']}/splitwise", json={"belege": [f"mail:{mid}"]}).json()["karte"]
cm = c.post(f"/api/adressen/{pay['adresse']}/kommentare", json={"text": "Testkommentar"})
u = c.post(f"/api/zahlungen/import/{r8['id']}/rueckgaengig").json()
with connect() as conn:
    orphan = conn.execute("SELECT von, zu FROM verknuepfung WHERE zu = %s OR von = %s", (card["adresse"], card["adresse"])).fetchall()
    kom = conn.execute("SELECT to_regclass('kommentar')").fetchone()[0] and conn.execute("SELECT count(*) FROM kommentar WHERE adresse = %s", (pay["adresse"],)).fetchone()[0]
    conn.execute("DELETE FROM verknuepfung WHERE zu = %s", (card["adresse"],)); conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'"); conn.commit()
print("8 undo entfernt", u.get("entfernt"), "behalten", u.get("behalten"), "| verwaiste Belege:", orphan, "| Kommentare ohne Zahlung:", kom, "(Kommentar-Status", cm.status_code, ")")
