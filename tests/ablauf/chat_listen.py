"""Listenfragen im Gespraech: Die App holt alle passenden Briefe aus dem Steckbrief-Index und legt sie dem Modell
und dir vor. Geprueft wird der Weg durch die Datenbank und das Gespraech; das Modell ist nachgestellt."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("chatlisten")
umgebung.datenbank()
from datetime import date
from brainmanager import api
from brainmanager.core import einstellungen, listen, vertraege
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
C = api.api_chat
CAT = {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}},
                   {"id": "claude:haiku", "name": "Haiku", "ort": "online", "modell": "haiku", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}}], "standard": "ollama:klein"}
C._chat_models = lambda: CAT
seen = {}
def fake_chat(converse, history, text, picture_text, today, context, images, knowledge, archive, calc, referenced, named, opened="", **more):
    seen.update(block=calc)
    return {"antwort": "ok", "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [], "zahlungen": []}
C.auftrag.chat = fake_chat; C.auftrag.proposal_note = lambda out: ""
api.router._note = lambda *a, **k: None
def ask(text, model="ollama:klein", **more):
    return C.chat(C.ChatBody(text=text, modell=model, **more), "test")
BASE = 970000
DOCS = [  # Nummer, Titel, Absender, Art, Kategorie, Datum, Kurzfassung
    (1, "Listentest Standmitteilung Rentenversicherung 2024", "Listentest Alpha Leben", "Standmitteilung", "Versicherung", "2024-03-01", "Stand zum Jahresende."),
    (2, "Listentest Standmitteilung 2025", "Listentest Alpha Leben", "Standmitteilung Rentenversicherung", "Versicherung", "2025-03-01", "Stand zum Jahresende."),
    (3, "Listentest Renteninformation 2025", "Listentest Rentenkasse Bund", "Information", "Rente", "2025-06-10", "Ihre voraussichtliche Altersrente."),
    (4, "Listentest Zulage Riester", "Listentest Beta Vorsorge", "Bescheinigung", "Versicherung", "2025-02-02", "Bescheinigung zur Zulage."),
    (5, "Listentest Beitragsrechnung", "Listentest Gamma Schutz", "Rechnung", "Versicherung", "2025-01-15", "Beitrag zur Haftpflichtversicherung."),
    (6, "Listentest Einkommensteuerbescheid 2024", "Listentest Finanzamt Musterstadt", "Bescheid", "Steuer", "2025-08-20", "Erstattung von 312 EUR; Beiträge zur Rentenversicherung sind berücksichtigt."),   # erwaehnt die Sparte nur: zaehlt nicht
    (7, "Listentest Vorauszahlungsbescheid", "Listentest Finanzamt Musterstadt", "Bescheid", "Steuer", "2026-01-12", "Vorauszahlungen 2026."),
    (8, "Listentest Jahresbeitrag", "Listentest Delta Kasse", "Rechnung", "Sonstiges", "2025-11-11", "Jahresbeitrag wird abgebucht."),   # nennt die Sparte nicht, haengt aber am Renten-Vertrag
]
with connect() as conn:
    vertraege.ensure_schema(conn)
    conn.execute("DELETE FROM vertrag_beobachtung WHERE (ref >= %s AND ref < %s) OR vertrag_id IN (SELECT id FROM vertrag WHERE name LIKE 'Listentest%%')", (BASE, BASE + 100))
    conn.execute("DELETE FROM dokument WHERE paperless_id >= %s AND paperless_id < %s", (BASE, BASE + 100)); conn.execute("DELETE FROM vertrag WHERE name LIKE 'Listentest%'")
    for n, title, sender, kind, category, day, summary in DOCS:
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, kategorie, datum, kurzfassung) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                     (BASE + n, title, sender, kind, category, day, summary))
    contract = vertraege.save(conn, {"name": "Listentest Delta Plan", "anbieter": "Listentest Delta Kasse", "art": "versicherung", "betrag_eur": 50, "turnus": "monatlich",
                                     "laufzeit_ende": None, "frist_wert": None, "frist_einheit": "monate", "verlaengerung_monate": None,
                                     "kundennummer": "", "kontakt": "", "konto": "", "notiz": "", "richtung": "ausgabe"}, status="aktiv")
    conn.execute("UPDATE vertrag SET sparte = 'rente' WHERE id = %s", (contract,))
    conn.execute("INSERT INTO vertrag_beobachtung (art, ref, vertrag_id, belegart) VALUES ('dokument', %s, %s, 'rechnung')", (BASE + 8, contract))
    conn.execute("DELETE FROM eintrag WHERE titel LIKE 'Listentest%'")
    entries = {}
    for key, title, sender, day, meta in (("rente", "Listentest Ihre Rentenversicherung: neue Mitteilung", "Listentest Alpha Leben", "2025-04-04", "{}"),
                                          ("werbung", "Listentest Rentenversicherung jetzt abschließen!", "Listentest Werbung", "2025-05-05", '{"massenmail": "ja"}'),
                                          ("abbuchung", "Listentest Abbuchung im Dezember", "Listentest Delta Kasse", "2025-12-01", "{}"),
                                          ("finanzamt", "Listentest Erinnerung", "Listentest Finanzamt Musterstadt", "2025-09-09", "{}")):
        entries[key] = conn.execute("INSERT INTO eintrag (modul, extern_id, art, titel, absender, text, empfangen, meta) VALUES ('mail', %s, 'mail', %s, %s, 'Text', %s, %s) RETURNING id",
                                    (f"listentest-{key}", title, sender, day, meta)).fetchone()[0]
    conn.execute("INSERT INTO vertrag_beobachtung (art, ref, vertrag_id, belegart) VALUES ('eintrag', %s, %s, 'rechnung')", (entries["abbuchung"], contract))
    conn.commit()
def mine(out): return sorted(p["dokument_id"] - BASE for p in out["liste"]["posten"] if p["quelle"] == "brief" and BASE <= p["dokument_id"] < BASE + 100)
def mails(out): return sorted(p["titel"] for p in out["liste"]["posten"] if p["quelle"] == "mail" and p["titel"].startswith("Listentest"))

# 1. Rentenversicherungen: was die Sparte im Steckbrief nennt, was in der Kategorie Rente liegt, und was am Renten-Vertrag haengt
out = ask("Liste mir bitte alle meine Rentenversicherungen auf.")
check(mine(out) == [1, 2, 3, 4, 8], f"rente: {mine(out)}")
check(mails(out) == ["Listentest Abbuchung im Dezember", "Listentest Ihre Rentenversicherung: neue Mitteilung"], f"mails: Betreff nennt die Sparte oder haengt am Vertrag; Werbung nicht: {mails(out)}")
check(out["liste"]["briefe"] + out["liste"]["mails"] == out["liste"]["anzahl"] and "Schreiben (" in seen["block"] and "Mails)" in seen["block"], "briefe und mails gezaehlt")
check(out["liste"]["thema"] == "Rentenversicherung" and out["liste"]["posten"][0]["datum"] >= out["liste"]["posten"][-1]["datum"], "thema benannt, neueste zuerst")
groups = {g["name"]: g for g in out["liste"]["absender"] if g["name"].startswith("Listentest")}
check(groups["Listentest Alpha Leben"]["anzahl"] == 3 and groups["Listentest Alpha Leben"]["von"] == "2024-03-01" and groups["Listentest Alpha Leben"]["bis"] == "2025-04-04", "nach absender gebuendelt, Briefe und Mails zusammen")
check(groups["Listentest Delta Kasse"]["vertraege"] == [contract] and groups["Listentest Alpha Leben"]["vertraege"] == [], "vertrag erkannt, wo einer haengt")
block = seen["block"]
check(block.startswith("LISTE DER APP:") and "Listentest Alpha Leben: 3, 2024 bis 2025, z. B." in block and f"gehoert zu vertrag:{contract}" in block
      and "dazu ist kein Vertrag erfasst" in block and "MUSS" in block and "kein Vertrag erfasst ist" in block, block[:900])

# 2. Kategorie und Art in einem Wort, mit Jahr
out = ask("Zeig mir alle Steuerbescheide aus 2025")
check(mine(out) == [6] and out["liste"]["jahr"] == 2025 and "Vertrag" not in seen["block"], f"steuerbescheide 2025: {mine(out)}")
check(mails(out) == [], "eine Kategorie allein findet keine Mails")
out = ask("Welche Schreiben habe ich vom Listentest Finanzamt?")
check(mine(out) == [6, 7] and mails(out) == ["Listentest Erinnerung"], f"absender als suchwort, auch in mails: {mails(out)}")
out = ask("und aus 2026?", verlauf=[{"rolle": "du", "text": "Welche Schreiben habe ich vom Listentest Finanzamt?"}, {"rolle": "ki", "text": "Drei."}])
check(mine(out) == [7] and mails(out) == [] and out["liste"]["jahr"] == 2026, f"nachfrage behaelt das thema: {mine(out)}")
check(mine(ask("Alle Rechnungen von Listentest Gamma")) == [5], "art und absender")

# 3. Nichts gefunden: Das Modell erfaehrt es; kein Listenfeld ohne Treffer in der Oberflaeche
out = ask("Welche Unterlagen gibt es zur Pflegeversicherung aus 2019?")
check(out["liste"]["anzahl"] == 0 and "liegt kein Schreiben in der Ablage" in seen["block"], "nichts gefunden")

# 4. Kein Listenwunsch, Summenfrage, Vorgangs-Gespraech: keine Liste
check(ask("Was steht diese Woche an?")["liste"] is None and seen["block"] == "", "normales gespraech")
check(ask("Wie viel habe ich 2025 für Versicherung bezahlt?")["liste"] is None, "summenfrage geht vor")

# 5. Online-Modell: gesperrte Kategorien fehlen, Namen sind geschwaerzt, Vertraege nur mit Freigabe
einstellungen.put("claude.gesperrt", False); einstellungen.put("cloud.vertraege", False)
with connect() as conn:
    plain = listen.compute(conn, {"jahr": None, "kategorie": None, "sparte": "rente", "worte": []}, locked={"Rente"})
check(sorted(p["dokument_id"] - BASE for p in plain["posten"] if p["quelle"] == "brief" and BASE <= p["dokument_id"] < BASE + 100) == [1, 2, 4, 8], "gesperrte kategorie fehlt")
out = ask("Liste mir bitte alle meine Rentenversicherungen auf.", "claude:haiku")
check(all(p["vertrag_id"] is None for p in out["liste"]["posten"]) and all(g["vertraege"] == [] for g in out["liste"]["absender"]), "online ohne freigabe: keine vertraege")
check(out["liste"]["mails"] == 0 and out["liste"]["mit_mails"] is False and all(p["quelle"] == "brief" for p in out["liste"]["posten"]), "online: keine mails")

with connect() as conn:
    conn.execute("DELETE FROM vertrag_beobachtung WHERE ref >= %s AND ref < %s", (BASE, BASE + 100))
    conn.execute("DELETE FROM vertrag_beobachtung WHERE vertrag_id IN (SELECT id FROM vertrag WHERE name LIKE 'Listentest%')"); conn.execute("DELETE FROM eintrag WHERE titel LIKE 'Listentest%'")
    conn.execute("DELETE FROM dokument WHERE paperless_id >= %s AND paperless_id < %s", (BASE, BASE + 100)); conn.execute("DELETE FROM vertrag WHERE name LIKE 'Listentest%'"); conn.commit()
print("chatlisten ok", ok)
