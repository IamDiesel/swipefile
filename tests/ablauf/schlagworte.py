import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("schlagworte")
umgebung.datenbank()
import os, json
from datetime import date
if os.path.exists(str(umgebung.WORK / "einst-tag.json")): os.remove(str(umgebung.WORK / "einst-tag.json"))
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import aufgaben, vertraege, schlagworte, vorgaenge
from brainmanager.core.db import connect
ok = lambda cond, text: print(("OK   " if cond else "FEHL ") + text)
api.app.dependency_overrides[api.login] = lambda: "test"; api._mail_due = lambda: False
calls = []
def fake(text, schema, *, instruction, **k):
    calls.append(text)
    if "aktion" in schema.get("properties", {}):
        if "Zuteilung" in text:   # das Modell dramatisiert: Widerspruch
            return {"aktion": "email", "titel": "Widerspruch einlegen", "begruendung": "Frist läuft.", "faellig": "2026-12-20",
                    "beleg": "Gegen diesen Bescheid kann innerhalb eines Monats Einspruch eingelegt werden", "vorgang": "Erfundener Vorgang",
                    "email": {"an": "fa@example.org", "betreff": "Widerspruch", "text": "Hiermit widerspreche ich."}}
        if "Rechnung" in text:
            return {"aktion": "todo", "titel": "120,00 EUR überweisen", "begruendung": "Rechnung offen.", "faellig": "2026-12-15",
                    "beleg": "Bitte überweisen Sie den Betrag von 120,00 EUR bis zum 15.12.2026", "vorgang": "hausbau", "todo": {"schritte": ["Überweisen"]}}
        return {"aktion": "todo", "titel": "Termin machen", "begruendung": "Befund auffällig.", "faellig": "", "beleg": "Sie sollten dringend einen Termin vereinbaren", "todo": {"schritte": ["Anrufen"]}}
    return {"ist_vertrag": False}
api.router.extract = fake
MAILS = [("Bestellt: USB-Kabel und 2 weitere Artikel", "Amazon.de", "bestellung@amazon.de", "Vielen Dank für Ihre Bestellung.", {}),
         ("Geliefert: USB-Kabel", "Amazon.de", "versand@amazon.de", "Ihr Paket wurde zugestellt.", {}),
         ("GMX Sicherheitshinweis: Neues Passwort", "GMX", "service@gmx.net", "Es wurde ein Passwort erstellt.", {}),
         ("Vereinsnachrichten Dezember", "TV Musterstadt", "news@tv.example", "Neuigkeiten", {"massenmail": "ja"}),
         ("Zuteilung Steuernummer", "Finanzamt", "poststelle@fa.example", "Ihre Steuernummer lautet 12/345. Gegen diesen Bescheid kann innerhalb eines Monats Einspruch eingelegt werden.", {}),
         ("Rechnung 2026-114", "Schreinerei Holz", "info@schreinerei.example", "Sehr geehrter Kunde, bitte überweisen Sie den Betrag von 120,00 EUR bis zum 15.12.2026.", {}),
         ("Ihr Befund", "Praxis Dr. Gut", "praxis@gut.example", "Alle Werte sind unauffällig. Mit freundlichen Grüßen", {})]
with connect() as conn:
    conn.execute("DROP TABLE IF EXISTS schlagwort_regel, aufgabe, eintrag, vertrag, vertrag_pruefung, vorgang, vorgang_eintrag CASCADE"); conn.commit()
    aufgaben.ensure_schema(conn, force=True); vertraege.ensure_schema(conn, force=True)
    vorgaenge.find_or_create(conn, "Hausbau", "") if hasattr(vorgaenge, "find_or_create") else None
    conn.commit()
    ids = []
    for n, (title, sender, addr, text, meta) in enumerate(MAILS):
        ids.append(conn.execute("INSERT INTO eintrag (modul, extern_id, art, titel, absender, absender_adresse, text, empfangen, meta) VALUES ('mail', %s, 'mail', %s, %s, %s, %s, now(), %s) RETURNING id",
                                (str(n), title, sender, addr, text, json.dumps(meta))).fetchone()[0])
    conn.commit()
    status = [aufgaben.prepare_entry(conn, api.router.extract, i, today=date(2026, 12, 1)) for i in ids]
    rows = conn.execute("SELECT e.titel, a.status, a.schlagworte, a.titel, a.grund, a.empfehlung->>'vorgang', a.empfehlung->>'hinweis', a.empfehlung->>'beleg', a.id FROM aufgabe a JOIN eintrag e ON e.id = a.eintrag_id ORDER BY a.id").fetchall()
for r in rows: print("  ", r[0][:34].ljust(34), r[1].ljust(9), r[2], "|", r[3][:26], "|", r[4][:44], "| vorgang:", r[5], "|", r[6])
by = {r[0]: r for r in rows}
ok(status[:4] == ["abgelegt"] * 4, "Bestellung, Lieferung, Konto-Hinweis und Newsletter werden ohne Karte abgelegt")
ok(sum("AUFGABE" in c.upper() or "aktion" in c for c in calls) >= 0 and len([c for c in calls if "Bestellt" in c or "Geliefert" in c or "Sicherheitshinweis" in c]) == 0, "… und die KI wird dafür nicht gefragt")
ok(by[MAILS[0][0]][2] == ["Bestellung", "Amazon"] and by[MAILS[2][0]][2][0] == "Konto-Hinweis" and by[MAILS[3][0]][2] == ["Newsletter"], "automatische Schlagworte")
ok(by[MAILS[4][0]][1] == "abgelegt" and by[MAILS[4][0]][3] == "Zur Kenntnis" and "Widerspruch wäre möglich bis 20.12.2026" in (by[MAILS[4][0]][6] or ""), "Rechtsbehelfsbelehrung: keine Karte, Einspruch nur als Hinweis")
ok(by[MAILS[4][0]][5] == "", "erfundener Vorgangsname wird nicht übernommen")
ok(by[MAILS[5][0]][1] == "offen" and by[MAILS[5][0]][7].startswith("Bitte überweisen"), "Rechnung mit Belegsatz wird eine Karte")
ok(by[MAILS[5][0]][5] in ("Hausbau", ""), f"Vorgang nur aus den vorhandenen: {by[MAILS[5][0]][5]!r}")
ok(by[MAILS[6][0]][1] == "abgelegt" and by[MAILS[6][0]][3] == "Zur Kenntnis", "Befund: erfundener Satz steht nicht im Schreiben, also keine Karte")
c = TestClient(api.app)
tid = by[MAILS[0][0]][8]
r = c.post(f"/api/aufgaben/{tid}/schlagworte", json={"schlagworte": ["Einkauf", "amazon", "Amazon"]}); ok(r.status_code == 200 and r.json()["schlagworte"] == ["Einkauf", "amazon"], f"eigene Schlagworte setzen: {r.json()}")
with connect() as conn:
    i = conn.execute("INSERT INTO eintrag (modul, extern_id, art, titel, absender, absender_adresse, text, empfangen) VALUES ('mail', 'neu', 'mail', 'Bestellt: Buch', 'Amazon.de', 'x@amazon.de', 'Danke', now()) RETURNING id").fetchone()[0]; conn.commit()
    aufgaben.prepare_entry(conn, api.router.extract, i, today=date(2026, 12, 1))
    ok(conn.execute("SELECT schlagworte FROM aufgabe WHERE eintrag_id = %s", (i,)).fetchone()[0] == ["Einkauf", "amazon"], "die Korrektur gilt für die nächste Mail desselben Absenders")
r = c.get("/api/schlagworte"); ok(r.status_code == 200 and {t["name"] for t in r.json()} >= {"Einkauf", "Newsletter"}, f"Liste der Schlagworte: {r.json()}")
r = c.get("/api/ablage", params={"tage": 0}); ok(r.status_code == 200 and len(r.json()["eintraege"]) == 7, f"heute abgelegt: {len(r.json()['eintraege'])}")
r = c.get("/api/ablage", params={"schlagwort": "Einkauf"}); ok(len(r.json()["eintraege"]) == 2, "Ablage nach Schlagwort")
r = c.get("/api/ablage", params={"frage": "amazon geliefert"}); ok(len(r.json()["eintraege"]) == 1, "Ablage nach Suchwörtern")
gid = by[MAILS[1][0]][8]
r = c.post(f"/api/aufgaben/{gid}/als-karte"); ok(r.status_code == 200, "abgelegtes Schreiben doch als Karte")
r = c.get("/api/aufgaben"); cards = r.json() if isinstance(r.json(), list) else r.json().get("aufgaben", [])
ok(any(t["id"] == gid and t["schlagworte"] == ["Bestellung", "Amazon"] for t in cards), f"die Karte liegt im Eingang, mit Schlagworten ({len(cards)} Karten)")
ok(c.post(f"/api/aufgaben/{gid}/als-karte").status_code == 400, "eine offene Karte lässt sich nicht noch einmal holen")
r = c.get("/api/suche", params={"q": "Einkauf"}); hits = r.json().get("aufgaben", [])
ok(any("Einkauf" in h.get("schlagworte", []) for h in hits), f"Suche findet über Schlagworte ({len(hits)} Treffer)")
# Claude
r = c.post("/cloud/ordnen", json={"aufgabe_ids": [tid], "vorgang": "Amazon"}); ok(r.status_code == 403, f"Ordnen ohne Freigabe gesperrt: {r.status_code}")
r = c.post("/api/einstellungen", json={"schluessel": "claude.ordnen", "wert": True}); 
if r.status_code != 200: print("  Einstellungen:", r.status_code, r.text[:200])
r = c.get("/cloud/ablage", params={"frage": "amazon"}); ok(r.status_code == 200 and len(r.json()) == 2 and "text" not in r.json()[0], f"Claude sieht die Ablage ohne Inhalte: {r.json()[:1]}")
allids = [x["aufgabe_id"] for x in r.json()]
r = c.post("/cloud/ordnen", json={"aufgabe_ids": allids + [99999], "schlagworte_hinzu": ["Amazon"], "schlagworte_weg": ["amazon", "Einkauf"]})
ok(r.status_code == 200 and r.json()["schlagworte_geaendert"] >= 2 and r.json()["uebersprungen"] == [{"aufgabe_id": 99999, "grund": "nicht gefunden"}], f"Claude ändert Schlagworte in einem Rutsch: {r.json()}")
r = c.post("/cloud/ordnen", json={"aufgabe_ids": allids[:2], "vorgang": "Amazon Retoure"}); ok(r.status_code == 200 and r.json()["zugeordnet"] == 2 and c.get("/cloud/ablage", params={"frage": "amazon"}).status_code == 200, f"Claude ordnet einem Vorgang zu: {r.json()}")
r = c.get("/cloud/vorgangs-vorschlaege"); ok(r.status_code == 200, f"Vorschläge für Claude: {len(r.json())}")
r = c.post("/cloud/ordnen", json={"aufgabe_ids": allids}); ok(r.status_code == 400, "ohne Auftrag: Fehler")
# Chat in der App: Stand und Ordnen mit Bestaetigung
xid = by[MAILS[2][0]][8]
with connect() as conn:
    conn.execute("UPDATE aufgabe SET empfehlung = jsonb_set(empfehlung, '{vorgang}', '\"Amazon Bestellung\"') WHERE id = %s", (xid,)); conn.commit()
    lines = api.api_chat._chat_filing(conn, False); print("\n".join("   " + l for l in lines))
    ok(any("nicht zugeordnete" in l for l in lines) and any("GMX: 1" in l for l in lines), "der Chat sieht die nicht zugeordneten Schreiben, nach Absender")
    found = api.api_chat._resolve_ordering(conn, [{"suche": "gmx", "bereich": "vorschlaege", "vorgang": "", "schlagworte": ["Paket"], "ablehnen": True},
                                         {"suche": "gibtsnicht", "bereich": "ablage", "vorgang": "X", "schlagworte": [], "ablehnen": False}], False)
ok(found[0]["anzahl"] == 1 and found[0]["aufgabe_ids"] == [xid] and found[1]["anzahl"] == 0, f"die App sucht die Schreiben zum Suchwort heraus: {found[0]['beispiele']}")
r = c.post("/api/auftrag/uebernehmen", json={"ordnen": [found[0]]}); ok(r.status_code == 200 and r.json().get("geordnet") == 1, f"bestätigt: geordnet {r.json()}")
with connect() as conn:
    ok("Paket" in conn.execute("SELECT schlagworte FROM aufgabe WHERE id = %s", (xid,)).fetchone()[0] and not any("GMX" in l for l in api.api_chat._chat_filing(conn, False)), "Schlagwort gesetzt, Vorschlag abgelehnt")
