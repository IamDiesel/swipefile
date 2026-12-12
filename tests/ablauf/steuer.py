import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("steuer", BM_EXPORT_PATH=umgebung.WORK / "export-test", BM_EXPORT_HOST="D:/Dokumente/Steuer")
umgebung.datenbank()
import os, sys, json, shutil
from datetime import date, datetime, timezone
shutil.rmtree(str(umgebung.WORK / "export-test"), ignore_errors=True)
sys.path.insert(0, str(umgebung.ROOT / "tests"))
from test_anhaenge import pdf
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import anhaenge, archiv, aufgaben, steuer, importdienst
from brainmanager.core.db import connect
from brainmanager.core.models import Attachment, Entry
ok = lambda cond, text: print(("OK   " if cond else "FEHL ") + text)
api.app.dependency_overrides[api.login] = lambda: "test"; api._mail_due = lambda: False; api._prepare_all = lambda: None; api.api_import._kick_import = lambda: None
client = TestClient(api.app)
class Paper:
    def download(self, doc_id):
        if doc_id == 9102: raise RuntimeError("Paperless GET /documents/9102/download/: HTTP 404")
        return pdf(f"Dokument {doc_id}")
api.api_import._paperless = lambda: Paper()
with connect() as conn:
    aufgaben.ensure_schema(conn, force=True); importdienst.ensure_schema(conn); steuer.ensure_schema(conn)
    conn.execute("DELETE FROM steuer_beleg"); conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'ST:%'"); conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'st/%'"); conn.execute("DELETE FROM dokument WHERE paperless_id BETWEEN 9100 AND 9199"); conn.commit()
    for pid, titel, absender, typ, datum, betrag, kat in ((9101, "Spendenquittung 2026", "Tierheim Musterstadt e. V.", "Bescheinigung", "2026-03-14", 50, "Finanzen"),
                                                         (9102, "Rechnung Heizungswartung", "Müller Haustechnik", "Rechnung", "2026-05-02", 189.21, "Wohnen"),
                                                         (9103, "Beitragsbescheinigung 2026", "Allianz Versicherung", "Bescheinigung", "2026-01-20", None, "Versicherung"),
                                                         (9104, "Spendenquittung 2025", "Tierheim Musterstadt e. V.", "Bescheinigung", "2025-12-01", 40, "Finanzen")):
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, datum, betrag_eur, kategorie, kurzfassung) VALUES (%s, %s, %s, %s, %s, %s, %s, 'Kurz.')", (pid, titel, absender, typ, datum, betrag, kat))
        conn.execute("INSERT INTO aufgabe (paperless_id, titel, grund, status, empfehlung, schlagworte) VALUES (%s, %s, '', 'abgelegt', %s, %s)",
                     (pid, "ST:" + titel, json.dumps({"aktion": "vormerken_steuer", "vormerken": {"steuerjahr": int(datum[:4]), "hinweis": "Als Sonderausgabe eintragen" if "Spende" in titel else ""}}), [f"Steuer {datum[:4]}"]))
    aufgaben.store_entries(conn, [Entry(module="mail", external_id="st/1", kind="mail", title="Ihre Rechnung: Fachbuch Steuerrecht", text="Vielen Dank für Ihren Kauf. Betrag 39,90 EUR.", received=datetime(2026, 6, 3, 9, 0, tzinfo=timezone.utc),
        meta={"absender": "Buchhandlung Lesezeit", "adresse": "shop@lesezeit.example", "massenmail": "nein", "konto": "GMX", "anhaenge": "Rechnung.pdf"},
        attachments=[Attachment(name="Rechnung R-5512.pdf", content_type="application/pdf", data=pdf("Rechnung R-5512 Fachbuch 39,90 EUR"))])])
    eid = conn.execute("SELECT id FROM eintrag WHERE extern_id = 'st/1'").fetchone()[0]
    conn.execute("INSERT INTO aufgabe (eintrag_id, titel, grund, status, empfehlung, schlagworte) VALUES (%s, 'ST:Fachbuch', '', 'abgelegt', '{}', %s)", (eid, ["Steuer 2026", "Bestellung"]))
    conn.commit()
    tid = {r[0]: r[1] for r in conn.execute("SELECT coalesce(paperless_id, 0), id FROM aufgabe WHERE titel LIKE 'ST:%'")}
ys = client.get("/api/steuer").json()
ok(2026 in ys["jahre"] and 2025 in ys["jahre"] and ys["jahre"] == sorted(ys["jahre"], reverse=True), f"Jahre: {ys['jahre']}")
v = client.get("/api/steuer/2026").json()
ok(v["anzahl"] == 4 and [b["titel"] for b in v["belege"]] == ["Ihre Rechnung: Fachbuch Steuerrecht", "Rechnung Heizungswartung", "Spendenquittung 2026", "Beitragsbescheinigung 2026"], f"vier Belege für 2026, neueste zuerst")
by = {b["titel"]: b for b in v["belege"]}
ok([by[t]["art"] for t in ("Spendenquittung 2026", "Rechnung Heizungswartung", "Beitragsbescheinigung 2026", "Ihre Rechnung: Fachbuch Steuerrecht")] == ["Spende", "Handwerker und Haushalt", "Versicherung", "Lohn und Arbeit"], "Belegarten automatisch erkannt")
ok(by["Spendenquittung 2026"]["hinweis"] == "Als Sonderausgabe eintragen" and by["Ihre Rechnung: Fachbuch Steuerrecht"]["anhaenge"] == 1 and by["Ihre Rechnung: Fachbuch Steuerrecht"]["quelle"] == "mail", "Hinweis der KI und Anhänge der Mail stehen dabei")
ok({a["art"]: (a["anzahl"], a["summe_eur"], a["ohne_betrag"]) for a in v["arten"]} == {"Spende": (1, 50.0, 0), "Lohn und Arbeit": (1, 0.0, 1), "Versicherung": (1, 0.0, 1), "Handwerker und Haushalt": (1, 189.21, 0)}, f"Summen je Belegart")
ok(client.get("/api/steuer/2025").json()["anzahl"] == 1, "2025 hat seinen eigenen Beleg")
mid = by["Ihre Rechnung: Fachbuch Steuerrecht"]["id"]
ok(client.post(f"/api/steuer/beleg/{mid}", json={"betrag_eur": 39.9, "art": "Lohn und Arbeit", "erledigt": True, "notiz": "Arbeitsmittel"}).status_code == 200, "Betrag, Art, Notiz und Haken gespeichert")
b = next(x for x in client.get("/api/steuer/2026").json()["belege"] if x["id"] == mid)
ok(b["betrag_eur"] == 39.9 and b["betrag_von_dir"] and b["art_von_dir"] and b["erledigt"] and b["notiz"] == "Arbeitsmittel", "und sie stehen am Beleg")
ok(client.post(f"/api/steuer/beleg/{mid}", json={"erledigt": False}).status_code == 200 and next(x for x in client.get("/api/steuer/2026").json()["belege"] if x["id"] == mid)["betrag_eur"] == 39.9, "ein Haken allein ändert den Betrag nicht")
ok(client.post(f"/api/steuer/beleg/{mid}", json={"art": "Quatsch"}).status_code == 400 and client.post(f"/api/steuer/beleg/{mid}", json={"betrag_eur": -5}).status_code == 400 and client.post("/api/steuer/beleg/99999999", json={"erledigt": True}).status_code == 404, "unsinnige Angaben werden abgewiesen")
ok(client.get("/api/steuer/1800").status_code == 400, "unsinniges Jahr: abgewiesen")

# Export
plan = client.get("/api/steuer/2026/export").json()
names = [f"{f['ordner']}/{f['name']}" for f in plan["dateien"]]
for n in names: print("     ", n)
ok(plan["ordner"] == "Steuer 2026" and len(names) == 5 and "Lohn und Arbeit/2026-06-03 Buchhandlung Lesezeit - Ihre Rechnung Fachbuch Steuerrecht.txt" in names and any("Anhang Rechnung R-5512.pdf" in n for n in names), "Plan: Briefe als PDF, die Mail als Text mit ihrem Anhang")
r = client.get(f"/api/steuer/2026/export/{names.index(next(n for n in names if n.endswith('.txt')))}")
ok(r.status_code == 200 and "Betreff: Ihre Rechnung: Fachbuch Steuerrecht" in r.content.decode("utf-8-sig") and "39,90 EUR" in r.content.decode("utf-8-sig"), "die Mail als Textdatei")
ok(client.get("/api/steuer/2026/export/99").status_code == 404 and client.get(f"/api/steuer/2026/export/{[i for i, f in enumerate(plan['dateien']) if 'Heizung' in f['name']][0]}").status_code == 502, "fehlende Datei: klare Meldung")
ok(client.post("/api/steuer/2026/export", json={}).status_code == 409, "ohne eingebundenen Ordner: Hinweis statt Fehler")
os.makedirs(str(umgebung.WORK / "export-test"))
out = client.post("/api/steuer/2026/export", json={}).json()
tree = sorted(os.path.relpath(os.path.join(d, f), str(umgebung.WORK / "export-test")) for d, _, fs in os.walk(str(umgebung.WORK / "export-test")) for f in fs)
ok(out["dateien"] == 4 and [f["name"] for f in out["fehler"]] == ["2026-05-02 Müller Haustechnik - Rechnung Heizungswartung.pdf"] and out["ordner"] == "D:/Dokumente/Steuer/Steuer 2026", f"Export: {out['dateien']} Dateien, 1 nicht geholt, Ordner „{out['ordner']}“")
ok("Steuer 2026/Belege 2026.csv" in tree and len(tree) == 5 and open(str(umgebung.WORK / "export-test/Steuer 2026/Spende/2026-03-14 Tierheim Musterstadt e. V. - Spendenquittung 2026.pdf"), "rb").read().startswith(b"%PDF"), f"im Ordner: {len(tree)} Dateien, je Belegart ein Unterordner")
csvtext = open(str(umgebung.WORK / "export-test/Steuer 2026/Belege 2026.csv"), encoding="utf-8-sig", newline="").read()
ok("03.06.2026;Buchhandlung Lesezeit;Ihre Rechnung: Fachbuch Steuerrecht;Lohn und Arbeit;39,90;nein;;Arbeitsmittel;" in csvtext and csvtext.count("\r\n") == 5, "Belegliste mit Betrag, Notiz und Dateinamen")
open(str(umgebung.WORK / "export-test/Steuer 2026/eigene Notiz.txt"), "w").write("bleibt"); client.post("/api/steuer/2026/export", json={})
ok(os.path.exists(str(umgebung.WORK / "export-test/Steuer 2026/eigene Notiz.txt")) and len([1 for d, _, fs in os.walk(str(umgebung.WORK / "export-test")) for f in fs]) == 6, "ein zweiter Export ersetzt nur seine eigenen Dateien")

# Gespräch nur über diese Unterlagen
with connect() as conn:
    src = steuer.sources(conn, 2026)
    ok(("brief", 9101) in src and ("mail", eid) in src and ("brief", 9104) not in src, "Quellen des Jahres: Briefe und Mails von 2026, nicht 2025")
    text = api.api_chat._chat_tax(conn, 2026, False)
    ok("STEUERUNTERLAGEN 2026 (4 vorgemerkt)" in text and "Buchhandlung Lesezeit" in text and "39,90 EUR" in text, "lokal sieht das Gespräch die ganze Belegliste")
    api.api_chat.local_only_categories = lambda: {"Finanzen"}
    online = api.api_chat._chat_tax(conn, 2026, True)
    ok("Buchhandlung" not in online and "Spendenquittung" not in online and "Heizungswartung" in online, "online: keine Mails, keine gesperrte Kategorie")
    conn.execute("DROP TABLE IF EXISTS eintrag_abschnitt"); conn.commit()
    conn.execute(archiv.SCHEMA.replace("vector(1024)", "vector").split("CREATE INDEX IF NOT EXISTS eintrag_abschnitt_embedding")[0]); conn.commit()
    conn.execute("INSERT INTO eintrag_abschnitt (eintrag_id, nr, text) VALUES (%s, 1, 'Vielen Dank für Ihren Kauf. Fachbuch Steuerrecht, Betrag 39,90 EUR.')", (eid,)); conn.commit()
    hits = archiv.passages(conn, "Was hat das Fachbuch gekostet?", None, only=src)
    ok(hits and all((h["art"], h["ref"]) in src for h in hits), f"Fundstellen nur aus den Steuerunterlagen: {[(h['art'], h['titel'][:20]) for h in hits]}")
    ok(archiv.passages(conn, "Was hat das Fachbuch gekostet?", None, only=set()) == [], "leerer Bereich: nichts")
ok(api.api_chat._tax_scope("steuer:2026") == 2026 and api.api_chat._tax_scope("") is None and api.api_chat._tax_scope("steuer:abc") is None and api.api_chat._tax_scope("x:2026") is None, "Bereich wird geprüft")
ok(client.delete(f"/api/steuer/2026/beleg/{mid}").status_code == 200 and client.get("/api/steuer/2026").json()["anzahl"] == 3, "aus dem Steuerjahr genommen")
with connect() as conn:
    ok(conn.execute("SELECT schlagworte FROM aufgabe WHERE id = %s", (mid,)).fetchone()[0] == ["Bestellung"], "die übrigen Schlagworte bleiben, das Schreiben auch")
ok(client.post(f"/api/steuer/2026/beleg/{mid}", json={}).status_code == 200 and client.get("/api/steuer/2026").json()["anzahl"] == 4, "und wieder aufgenommen")
