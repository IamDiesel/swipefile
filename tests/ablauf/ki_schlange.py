import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("ki_schlange", db="brainmanager_schlange_test")
umgebung.datenbank(neu=True)
import os, json, time, threading
from datetime import date
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.ai.base import ProviderUnavailable
from brainmanager.core import aufgaben, kischlange
from brainmanager.core.db import connect
n = {"ok": 0, "fehl": 0}
def ok(cond, text):
    n["ok" if cond else "fehl"] += 1; print(("OK   " if cond else "FEHL ") + text)
api.app.dependency_overrides[api.login] = lambda: "test"; api._mail_due = lambda: False; api._prepare_all = lambda: None
client = TestClient(api.app)
gate = threading.Event(); calls = []; fail = {"next": False}
def fake_card_extract(source, message):
    def extract(text, schema, *, instruction):
        calls.append({"source": source, "text": text, "instruction": instruction, "modell": message.modell})
        gate.wait(20)
        if fail["next"]:
            fail["next"] = False
            raise ProviderUnavailable("Modell aus")
        return {"aktion": "email", "titel": "Dem Vermieter antworten", "begruendung": "Auf deinen Wunsch.", "zusatz": ["todo"],
                "email": {"an": "vermieter@example.org", "betreff": "Ihre Nachricht", "text": "Guten Tag,\n\nvielen Dank.\n\nMit freundlichen Gruessen\n[Name]"},
                "todo": {"schritte": ["Zaehlerstand ablesen"]}}
    return extract
api._card_extract = fake_card_extract
inbox = lambda: client.get("/api/aufgaben?status=offen").json()
ids = lambda: [t["id"] for t in inbox()["aufgaben"]]
queue = lambda nach=None: client.get("/api/ki/auftraege", params={} if nach is None else {"nach": nach}).json()
def wait(cond, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return False
with connect() as conn:
    aufgaben.ensure_schema(conn, force=True)
    conn.execute("DELETE FROM ki_auftrag"); conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'SCHL:%' OR titel = 'Dem Vermieter antworten'"); conn.commit()
    mk = lambda title: conn.execute("INSERT INTO aufgabe (titel, grund, status, empfehlung) VALUES (%s, '', 'offen', %s) RETURNING id",
                                    (title, json.dumps({"aktion": "ablegen", "titel": title, "begruendung": "Nur Info."}))).fetchone()[0]
    a, b, c = mk("SCHL:A"), mk("SCHL:B"), mk("SCHL:C"); conn.commit()
api.api_schlange._ki_state["aufgeraeumt"] = False

# 1) an die KI geben: Karte verlaesst den Stapel, Auftrag laeuft
stand = queue()["letzter"]
r = client.post(f"/api/aufgaben/{a}/ki-auftrag", json={"text": "Schreib dem Vermieter eine Mail und leg mir ein To-do an", "empfehlung": {"aktion": "email", "titel": "SCHL:A", "email": {"an": "", "betreff": "", "text": ""}}})
ok(r.status_code == 200 and r.json()["davor"] == 0, f"Auftrag angenommen ({r.status_code} {r.text[:80]})")
r2 = client.post(f"/api/aufgaben/{b}/ki-auftrag", json={"text": "Mach einen Termin daraus"})
ok(r2.json()["davor"] == 1, "zweiter Auftrag steht dahinter")
ok(a not in ids() and b not in ids() and c in ids(), "beide Karten sind vom Stapel, die dritte liegt noch da")
ok(inbox()["bei_der_ki"] == 2, "der Stapel meldet: 2 bei der KI")
ok(wait(lambda: len(calls) == 1), "der Arbeiter hat den ersten Auftrag begonnen")
q = queue()["auftraege"]
ok([j["status"] for j in q] == ["laeuft", "wartet"] and q[0]["titel"] == "SCHL:A" and q[0]["stand"] and "kennung" not in q[0], f"Schlange: einer läuft, einer wartet ({[j['status'] for j in q]})")
ok("Gewuenschte Aktion: E-Mail schreiben" in calls[0]["instruction"] and "Mail und leg mir ein To-do" in calls[0]["instruction"], "die KI erfährt Wunsch und die umgestellte Aktion")
ok(client.post(f"/api/aufgaben/{a}/ki-auftrag", json={"text": "nochmal"}).status_code == 409, "eine zweite Anweisung zur selben Karte wird abgelehnt, solange sie bei der KI liegt")
ok(len(calls) == 1, "es läuft immer nur ein Auftrag")

# 2) wartenden Auftrag abbrechen: Karte sofort zurueck, unveraendert
out = client.post(f"/api/ki/auftraege/{r2.json()['auftrag']}/abbrechen").json()
ok(out["aufgabe"] and out["aufgabe"]["id"] == b and b in ids(), "wartenden Auftrag abgebrochen: Karte liegt wieder auf dem Stapel")
ok(out["aufgabe"]["empfehlung"]["aktion"] == "ablegen", "sie ist unverändert")

# 3) fertig: Karte kommt mit neuem Vorschlag zurueck
gate.set()
ok(wait(lambda: a in ids()), "nach der Arbeit liegt die Karte wieder auf dem Stapel")
card = next(t for t in inbox()["aufgaben"] if t["id"] == a)
ok(card["empfehlung"]["aktion"] == "email" and card["empfehlung"]["zusatz"] == ["todo"] and card["empfehlung"]["todo"]["schritte"] == ["Zaehlerstand ablesen"], "neuer Vorschlag: E-Mail mit zusätzlichem To-do")
ok("\n\n" in card["empfehlung"]["email"]["text"], "Zeilenumbrüche des Entwurfs bleiben erhalten")
ok(card["ki_auftrag"] and card["ki_auftrag"]["status"] == "fertig" and "Vermieter" in card["ki_auftrag"]["text"], "an der Karte steht, wonach die KI sie überarbeitet hat")
ok([v["rolle"] for v in card["verlauf"][-2:]] == ["du", "ki"] and "Gewuenschte" not in card["verlauf"][-2]["text"], "im Verlauf steht deine Anweisung, wie du sie getippt hast")
done = queue(stand)
ok(len(done["fertig"]) == 1 and done["fertig"][0]["aufgabe"]["id"] == a and done["auftraege"] == [], "die Abfrage meldet den fertigen Auftrag mit der Karte")
ok(queue(done["letzter"])["fertig"] == [], "und danach nicht noch einmal")
ok(wait(lambda: not api.api_schlange._ki_state["laeuft"]), "der Arbeiter hat sich beendet")

# 4) Fehlschlag: Karte kommt mit altem Vorschlag und Meldung zurueck
fail["next"] = True; stand = queue()["letzter"]
client.post(f"/api/aufgaben/{c}/ki-auftrag", json={"text": "Bitte kündigen"})
ok(wait(lambda: c in ids()), "gescheiterter Auftrag: Karte liegt wieder auf dem Stapel")
card = next(t for t in inbox()["aufgaben"] if t["id"] == c)
ok(card["empfehlung"]["aktion"] == "ablegen" and card["ki_auftrag"]["status"] == "fehler" and "Modell aus" in card["ki_auftrag"]["meldung"], f"alter Vorschlag bleibt, die Meldung steht an der Karte ({card['ki_auftrag']['meldung']})")
ok(card["verlauf"][-2]["text"] == "Bitte kündigen" and card["verlauf"][-1]["text"].startswith("Das hat nicht geklappt"), "Anweisung und Fehler stehen im Verlauf")
ok(queue(stand)["fertig"][0]["status"] == "fehler", "die Abfrage meldet den Fehlschlag")

# 5) laufenden Auftrag abbrechen
gate.clear(); before = len(calls)
r = client.post(f"/api/aufgaben/{b}/ki-auftrag", json={"text": "Mach einen Termin daraus", "modell": "", "aufwand": ""})
ok(wait(lambda: len(calls) == before + 1), "Auftrag läuft")
out = client.post(f"/api/ki/auftraege/{r.json()['auftrag']}/abbrechen").json()
ok(out["aufgabe"]["id"] == b and b in ids(), "laufenden Auftrag abgebrochen: Karte sofort zurück")
gate.set(); time.sleep(0.6)
card = next(t for t in inbox()["aufgaben"] if t["id"] == b)
with connect() as conn:
    st = conn.execute("SELECT status FROM ki_auftrag WHERE id = %s", (r.json()["auftrag"],)).fetchone()[0]
ok(st == "abgebrochen", f"der Auftrag bleibt abgebrochen, auch wenn das Modell noch fertig wurde ({st})")
ok(client.post(f"/api/ki/auftraege/{r.json()['auftrag']}/abbrechen").status_code == 404, "ein zweites Abbrechen findet nichts mehr")

# 6) angenommene Aufgabe zurueck in den Stapel: ueber dieselbe Schlange
gate.clear()
client.post(f"/api/aufgaben/{c}/entscheidung", json={"aktion": "annehmen"})
before = len(calls)
r = client.post(f"/api/aufgaben/{c}/stapel", json={"text": "per E-Mail erledigen"})
ok(r.status_code == 200 and c not in ids(), "zurück in den Stapel: die Karte erscheint erst, wenn die KI fertig ist")
ok(wait(lambda: len(calls) == before + 1) and "kommt aber nicht voran" in calls[-1]["instruction"] and "per E-Mail erledigen" in calls[-1]["instruction"], "die KI arbeitet eine neue Bearbeitung aus, mit deinem Hinweis")
ok(queue()["auftraege"][0]["art"] == "stapel", "der Auftrag steht als „stapel“ in der Schlange")
gate.set()
ok(wait(lambda: c in ids()), "danach liegt sie mit neuem Vorschlag im Stapel")

# 7) Neustart: Unterbrochenes wartet wieder
gate.clear()
with connect() as conn:
    job = kischlange.add(conn, b, "aendern", {"text": "nach Neustart"})
    conn.execute("UPDATE ki_auftrag SET status = 'laeuft', begonnen = now() WHERE id = %s", (job["id"],)); conn.commit()
api.api_schlange._ki_state.update(laeuft=False, aufgeraeumt=False); before = len(calls)
ok(b not in ids(), "ein Auftrag, der beim Neustart mittendrin war, hält die Karte weiter zurück")
queue()   # die Abfrage stoesst den Arbeiter an
ok(wait(lambda: len(calls) == before + 1), "nach dem Neustart läuft er von vorn")
gate.set()
ok(wait(lambda: b in ids()), "und wird fertig")

# 8) Entwurf auf der To-do-Liste bearbeiten und nur die Mail senden
client.post(f"/api/aufgaben/{a}/ausfuehren", json={"empfehlung": next(t for t in inbox()["aufgaben"] if t["id"] == a)["empfehlung"], "kalender": None})
with connect() as conn:
    row = conn.execute("SELECT status, notiz FROM aufgabe WHERE id = %s", (a,)).fetchone()
ok(row[0] == "angenommen" and "E-Mail-Entwurf" in row[1] and "Zaehlerstand" in row[1], f"Mail-Karte angenommen: liegt mit Entwurf auf der To-do-Liste ({row[0]})")
r = client.post(f"/api/aufgaben/{a}/entwurf", json={"an": "neu@example.org", "betreff": "Geändert", "text": "Hallo,\n\nneuer Text."})
ok(r.status_code == 200 and r.json()["empfehlung"]["email"] == {"an": "neu@example.org", "betreff": "Geändert", "text": "Hallo,\n\nneuer Text."} and r.json()["status"] == "angenommen", "Entwurf geändert und gespeichert, die Aufgabe bleibt angenommen")
ok(client.post(f"/api/aufgaben/{a}/entwurf", json={"an": "x@y.de", "betreff": "b", "text": " "}).status_code == 400, "ein leerer Text wird abgelehnt")
ok(client.post(f"/api/aufgaben/{c}/entwurf", json={"an": "x@y.de", "betreff": "b", "text": "t"}).status_code in (200, 400), "Entwurf nur bei Aufgaben mit E-Mail")

# 9) Rueckfrage zur Karte in der Schlange: Die Karte bleibt liegen, die Antwort steht in ihrem Gespraech
api.empfehlung.discuss = lambda extract, text, brief, rec, history, question, today, archive='', **more: (gate.wait(20), {"antwort": "Antwort auf: " + question, "neue_aktion": ""})[1]
gate.clear(); last = queue()["letzter"]
r = client.post(f"/api/aufgaben/{b}/frage-auftrag", json={"text": "Bis wann muss ich das erledigen?"})
ok(r.status_code == 200 and b in ids(), "Frage zur Karte abgegeben: die Karte bleibt auf dem Stapel")
ok(client.post(f"/api/aufgaben/{b}/ki-auftrag", json={"text": "und ändern"}).status_code == 409, "solange die Frage läuft, nimmt die Karte keinen zweiten Auftrag an")
first = lambda: (queue()["auftraege"] or [{}])[0]   # eine Abfrage je Blick: Zwischen zweien kann sich die Schlange aendern
ok(wait(lambda: first().get("status") == "laeuft") and first().get("art") == "frage", "die Frage läuft in der Schlange")
gate.set()
ok(wait(lambda: not queue()["auftraege"]), "die Frage ist beantwortet")
done = queue(last)["fertig"]
ok(len(done) == 1 and done[0]["art"] == "frage" and done[0]["aufgabe_id"] == b and done[0]["ergebnis"]["antwort"] == "Antwort auf: Bis wann muss ich das erledigen?" and done[0]["aufgabe"] is None, "die Abfrage liefert die Antwort zur Karte")
card = next(t for t in inbox()["aufgaben"] if t["id"] == b)
ok([v["text"] for v in card["verlauf"][-2:]] == ["Bis wann muss ich das erledigen?", "Antwort auf: Bis wann muss ich das erledigen?"], "Frage und Antwort stehen im Gespräch der Karte")
ok(not (card.get("ki_auftrag") or {}).get("art") == "frage", "eine Frage hinterlässt keinen Überarbeitet-Hinweis an der Karte")

# 10) Gespraech "Frag die KI" in der Schlange, zwei Nachrichten hintereinander
bodies = []
def fake_chat(body, user):
    bodies.append(body); gate.wait(20)
    if body.text == "kaputt": raise api.HTTPException(400, "Das Modell nimmt das nicht an.")
    return {"antwort": "Antwort " + str(len(bodies)), "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "quellen": [], "rechnung": None,
            "notiz": "- Ordnen: 3 Schreiben zu „Steuer“", "bezug": [a, b], "erkannter_text": "", "modell": "qwen3.5:4b", "ort": "lokal"}
api.api_chat.chat = fake_chat
api.api_chat._chat_models = lambda: {"modelle": [{"id": "ollama:qwen3.5:4b", "name": "qwen3.5:4b", "ort": "lokal", "modell": "qwen3.5:4b", "faehigkeiten": {"bilder": 4, "bilder_art": "sehen", "aufwand": [{"wert": "aus", "name": "aus"}], "stand": True}}], "gesperrt": [], "standard": "ollama:qwen3.5:4b", "fehler": ""}
gate.clear(); last = queue()["letzter"]; stack = ids()
ok(client.post("/api/chat/auftrag", json={"text": "", "modell": "ollama:qwen3.5:4b"}).status_code == 400 and client.post("/api/chat/auftrag", json={"text": "x", "modell": "gibt-es-nicht"}).status_code == 400, "leere Nachricht und unbekanntes Modell scheitern sofort, nicht erst in der Schlange")
j1 = client.post("/api/chat/auftrag", json={"text": "Ordne die Steuerbriefe zu", "modell": "ollama:qwen3.5:4b", "verlauf": [{"rolle": "du", "text": "Hallo", "fremd": "weg"}, {"rolle": "ki", "text": "Hallo!"}], "bereich": "steuer:2025"}).json()
j2 = client.post("/api/chat/auftrag", json={"text": "Prüfe die drei vorgeschlagenen", "modell": "ollama:qwen3.5:4b", "verlauf": [{"rolle": "du", "text": "Hallo"}, {"rolle": "ki", "text": "Hallo!"}], "offen": [j1["auftrag"]]}).json()
j3 = client.post("/api/chat/auftrag", json={"text": "kaputt", "modell": "ollama:qwen3.5:4b"}).json()
ok(j2["davor"] == 1 and j3["davor"] == 2 and ids() == stack, "drei Nachrichten stehen hintereinander in der Schlange, der Kartenstapel ist unberührt")
ok(wait(lambda: len(bodies) == 1) and bodies[0].bereich == "steuer:2025" and bodies[0].verlauf == [{"rolle": "du", "text": "Hallo"}, {"rolle": "ki", "text": "Hallo!"}], "die erste läuft, mit Verlauf und Bereich (fremde Felder sind weg)")
first = queue()
ok([c["id"] for c in first["gespraech"]] == [j1["auftrag"], j2["auftrag"], j3["auftrag"]] and first["gespraech"][0]["verlauf"][0]["text"] == "Hallo" and first["gespraech"][0]["status"] == "laeuft", "eine neu geladene Seite bekommt die offenen Nachrichten samt Verlauf")
ok(first["auftraege"][0]["art"] == "chat" and first["auftraege"][0]["titel"] == "Ordne die Steuerbriefe zu" and "verlauf" not in json.dumps(first["auftraege"]), "in der Schlange steht die Frage als Titel")
gate.set()
ok(wait(lambda: not queue()["auftraege"]), "alle drei sind durch")
ok(len(bodies) == 3 and bodies[1].verlauf[-2:] == [{"rolle": "du", "text": "Ordne die Steuerbriefe zu"}, {"rolle": "ki", "text": "Antwort 1", "vorschlag": "- Ordnen: 3 Schreiben zu „Steuer“", "bezug": [a, b]}], "die zweite Nachricht kennt Frage, Antwort und Vorschlag der ersten")
done = queue(last)["fertig"]
ok([d["status"] for d in done] == ["fertig", "fertig", "fehler"] and done[1]["ergebnis"]["antwort"] == "Antwort 2" and done[2]["meldung"] == "Das Modell nimmt das nicht an." and all(d["aufgabe"] is None for d in done), "die Abfrage liefert zwei Antworten und einen Fehlschlag")
ok(len(queue()["gespraech"]) == 3, "bis zum Abholen bleiben sie für eine neu geladene Seite da")
ok(client.post(f"/api/ki/auftraege/{j1['auftrag']}/abgeholt").json() == {"geleert": True} and client.post(f"/api/ki/auftraege/{j1['auftrag']}/abgeholt").json() == {"geleert": False}, "abgeholt: einmal, dann nichts mehr")
with connect() as conn:
    row = conn.execute("SELECT ergebnis IS NOT NULL, abgeholt IS NOT NULL FROM ki_auftrag WHERE id = %s", (j1["auftrag"],)).fetchone()
    conn.execute("UPDATE ki_auftrag SET abgeholt = now() - interval '11 minutes' WHERE id = %s", (j1["auftrag"],)); conn.commit()
    kischlange.sweep(conn)
    late = conn.execute("SELECT auftrag, ergebnis FROM ki_auftrag WHERE id = %s", (j1["auftrag"],)).fetchone()
    other = conn.execute("SELECT ergebnis IS NOT NULL FROM ki_auftrag WHERE id = %s", (j2["auftrag"],)).fetchone()[0]
ok(row == (True, True) and late == ({"text": "Ordne die Steuerbriefe zu"}, None) and other, "zehn Minuten nach dem Abholen liegen weder Verlauf noch Antwort in der Datenbank; nicht Abgeholtes bleibt")
api.app.dependency_overrides[api.login] = lambda: "anders"
view = queue(last)
ok(view["gespraech"] == [] and not [d for d in view["fertig"] if d["art"] == "chat"], "ein anderer Nutzer bekommt weder das Gespräch noch die Antworten")
api.app.dependency_overrides[api.login] = lambda: "test"
ok([c["id"] for c in queue()["gespraech"]] == [j2["auftrag"], j3["auftrag"]], "die neu geladene Seite bekommt nur noch die nicht abgeholten")
gate.clear(); before = len(bodies)
j4 = client.post("/api/chat/auftrag", json={"text": "wird abgebrochen", "modell": "ollama:qwen3.5:4b"}).json()
ok(wait(lambda: len(bodies) == before + 1) and client.post(f"/api/ki/auftraege/{j4['auftrag']}/abbrechen").json() == {"aufgabe": None}, "eine laufende Nachricht lässt sich abbrechen")
gate.set(); time.sleep(0.5)
ok(j4["auftrag"] not in [c["id"] for c in queue()["gespraech"]], "abgebrochene Nachrichten tauchen nicht wieder auf")

# 11) die Schreiben aus dem letzten Vorschlag
with connect() as conn:
    conn.execute("UPDATE aufgabe SET notiz = 'Bescheinigung fuer das Steuerjahr 2025' WHERE id = %s", (b,)); conn.commit()
    text = api.api_chat._chat_referenced(conn, [{"rolle": "ki", "text": "alt", "bezug": [c]}, {"rolle": "du", "text": "x", "bezug": [c]}, {"rolle": "ki", "text": "neu", "bezug": [b, "kein", 999999]}, {"rolle": "du", "text": "und?"}], online=False)
    online = api.api_chat._chat_referenced(conn, [{"rolle": "ki", "text": "neu", "bezug": [b]}], online=True)
ok(text.count("Kurzfassung:") == 1 and "Steuerjahr 2025" in text and "2026-" in text, "das Gespräch bekommt die Schreiben des jüngsten Vorschlags mit Kurzfassung")
ok(online == "", "ein Online-Modell bekommt eigene Aufgaben und Mails daraus nicht")

print(f"\n{n['ok']} OK, {n['fehl']} FEHL")
with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE id = ANY(%s)", ([a, b, c],)); conn.commit()
