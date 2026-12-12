"""Eine Karte sieht das ganze Archiv: Fragt man im Kartengespraech nach anderen Briefen ("alle Briefe der WWK zum Thema
Kinder"), sucht die App auch im vollen Brieftext und gibt die Stelle mit. Dasselbe beim Zuruecklegen und Ueberarbeiten.
Die Briefe sind erfunden; das Modell ist nachgestellt und zeigt nur, was es bekommen hat."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("kartearchiv")
umgebung.datenbank()
from datetime import date
from brainmanager import api
from brainmanager.core import aufgaben, empfehlung, listen
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False
api._search_ollama.embed = None   # keine Suche nach Bedeutung im Test: die Textsuche reicht
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
BASE = 975000
DOCS = [  # Nummer, Titel, Absender, Kurzfassung, Text
    (1, "Archivtest Standmitteilung Riester", "Archivtest WWK Leben", "Stand des Vertrags zum Jahresende.",
     "Sehr geehrter Kunde, anbei Ihre Standmitteilung. Fuer die Kinderzulage benoetigen wir noch die Geburtsurkunde Ihres Kindes. "
     "Bitte senden Sie diese an Archivtest WWK Leben, Postfach 1234. Mit freundlichen Gruessen"),
    (2, "Archivtest Beitragsanpassung", "Archivtest WWK Leben", "Der Beitrag steigt.", "Ihr Beitrag steigt ab Januar um 3 Euro."),
    (3, "Archivtest Elternbrief", "Archivtest Grundschule", "Ausflug.", "Die Kinder fahren am Freitag in den Zoo."),
]
with connect() as conn:
    aufgaben.ensure_schema(conn)
    conn.execute("DELETE FROM dokument WHERE paperless_id >= %s AND paperless_id < %s", (BASE, BASE + 100))
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Archivtest%'")
    for n, title, sender, summary, text in DOCS:
        conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, kategorie, datum, kurzfassung) VALUES (%s, %s, %s, 'Mitteilung', 'Versicherung', %s, %s)",
                     (BASE + n, title, sender, date(2025, n, 1), summary))
        conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (%s, 0, %s), (%s, 1, %s)", (BASE + n, summary, BASE + n, text))
    conn.commit()

# 1. Die Frage des Nutzers, wie er sie gestellt hat: Fuellwoerter fallen weg, gesucht wird auch im Text
QUESTION = "Kannst du bitte alle Briefe durchsuchen ob da was von der Archivtest WWK zum Thema Kinder drin ist?"
wanted = listen.detect(QUESTION, date(2026, 12, 8))
check(wanted and wanted["worte"] == ["archivtest", "wwk", "kinder"], f"suchwoerter {wanted}")
with connect() as conn:
    result = listen.compute(conn, wanted)
    check([item["dokument_id"] for item in result["posten"]] == [BASE + 1], f"nur der WWK-Brief, der Kinder im Text nennt: {result['posten']}")
    hit = result["posten"][0]
    check(hit.get("im_text") and "Kinderzulage" in hit["fundstelle"] and "Geburtsurkunde" in hit["fundstelle"], hit.get("fundstelle"))
    text = listen.block(result, shown=False)
    check(f"brief:{BASE + 1}" in text and "Kinderzulage" in text and "sieht sie aber nicht" in text, text)
    # ohne Volltext (Online-Modelle) bleibt es bei Titel und Kurzfassung
    check(not any(item.get("fundstelle") for item in listen.compute(conn, wanted, full_text=False)["posten"]), "online: kein volltext")
    # was schon im Titel steht, kommt wie bisher, ohne Fundstelle
    plain = listen.compute(conn, listen.detect("Zeig alle Briefe zur Archivtest Beitragsanpassung", date(2026, 12, 8)))
    check([item["dokument_id"] for item in plain["posten"]] == [BASE + 2] and not plain["posten"][0].get("im_text"), plain["posten"])

# 2. Kartengespraech an einer selbst angelegten Karte: Das Modell bekommt das Archiv
with connect() as conn:
    own = aufgaben.create_own(conn, "Archivtest Kinderzulage WWK klären")
    conn.commit()
task_id = own["id"] if isinstance(own, dict) else own
sent = {}
def fake_extract(text, schema, instruction="", **more):
    sent.update(text=text, instruction=instruction)
    if "antwort" in schema.get("properties", {}):
        return {"antwort": f"Im Schreiben brief:{BASE + 1} fordert die WWK die Geburtsurkunde an.", "neue_aktion": ""}
    return {"aktion": "todo", "titel": "Archivtest Geburtsurkunde an WWK", "begruendung": "Laut Standmitteilung fehlt die Geburtsurkunde.",
            "beleg": "Fuer die Kinderzulage benoetigen wir noch die Geburtsurkunde Ihres Kindes.", "schritte": ["Geburtsurkunde schicken"]}
api._card_extract = lambda source, message: fake_extract
out = api.tasks_question(task_id, api.Message(text=QUESTION), "test")
check("ARCHIV (von der App" in sent["text"] and "Kinderzulage" in sent["text"] and f"brief:{BASE + 1}" in sent["text"], sent["text"][:600])
check("Behaupte nie, du haettest keinen Zugriff" in sent["instruction"] and "allgemeinen Hinweis" in sent["instruction"], "anweisung")
check("kein eigenes Schreiben" in sent["text"], "die karte hat kein schreiben")
check("Geburtsurkunde" in out["antwort"], out)
# eine Frage, zu der es nichts gibt: Das Modell erfaehrt, dass die App nichts gefunden hat
# findet die App nichts, erfaehrt das Modell auch das
empfehlung.discuss(fake_extract, "", "", None, [], "Gibt es was vom Mondamt?", today=date(2026, 12, 8), archive="")
check("Die App hat zu dieser Frage nichts weiter gefunden" in sent["text"], "leeres archiv")

# 3. Zuruecklegen mit Hinweis: Die neue Bearbeitung bekommt das Archiv und die Regel fuer eigene Aufgaben
with connect() as conn:
    aufgaben.rework(conn, fake_extract, task_id, "Sichte auch den Verlauf an Briefen von der Archivtest WWK zur Kinderzulage.")
check("ARCHIV (von der App fuer diese Karte" in sent["text"] and "Geburtsurkunde" in sent["text"], sent["text"][:800])
check("nur, wenn sie unter ARCHIV stehen" in sent["text"], "regel fuer eigene aufgaben")
# 4. Ueberarbeiten eines Briefs ohne Suchwunsch: kein Archiv, das Schreiben bleibt ungekuerzt
with connect() as conn:
    conn.execute("UPDATE aufgabe SET paperless_id = %s WHERE id = %s", (BASE + 2, task_id)); conn.commit()
    aufgaben.revise(conn, fake_extract, task_id, "Mach daraus eine E-Mail.")
check("ARCHIV" not in sent["text"] and "Ihr Beitrag steigt" in sent["text"], sent["text"][:400])

# 5. Das Modell schlaegt selbst nach: suchen, einen Brief ganz lesen, einen langen in Abschnitten
from brainmanager.core import nachschlagen
LONG = [f"Abschnitt {n}: " + ("Allgemeine Bedingungen. " * 40) + (" Die Kinderzulage betraegt 300 Euro je Kind." if n == 7 else "") for n in range(1, 10)]
with connect() as conn:
    conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, kategorie, datum, kurzfassung) VALUES (%s, 'Archivtest Bedingungen', "
                 "'Archivtest WWK Leben', 'Bedingungen', 'Versicherung', '2024-01-01', 'Lang.')", (BASE + 9,))
    conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (%s, 0, 'Lang.')", (BASE + 9,))
    for n, text in enumerate(LONG, 1):
        conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (%s, %s, %s)", (BASE + 9, n, text))
    conn.commit()
    found = nachschlagen.run(conn, {"suche": ["Kinderzulage"], "lesen": []})
    check(f"brief:{BASE + 1}#1" in found and f"brief:{BASE + 9}#7" in found and "300 Euro" in found, found[:600])
    whole = nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 1}"]})
    check("ganzer Text" in whole and "Postfach 1234" in whole, whole[:300])
    long = nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 9}"]})
    check("verdichtet: zu lang zum ganzen Lesen" in long and f"brief:{BASE + 9}#K" in long and "#9" in long, long[-400:])
    # mit Fokus waehlt die App nach dem, worauf es dem Modell ankommt: die Kinderzulage aus Abschnitt 7
    focused = nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 9}"], "fokus": "Kinderzulage je Kind"})
    check("#7:" in focused and "300 Euro" in focused and "Kinderzulage je Kind" in focused, focused[:700])
    # Kurzfassungen je Abschnitt (nachts im Hintergrund): Danach zeigt die Uebersicht sie fuer die uebrigen Abschnitte
    from datetime import datetime
    from brainmanager.core import abschnitte
    check(abschnitte.night(datetime(2026, 12, 8, 23)) and not abschnitte.night(datetime(2026, 12, 8, 12)), "nur nachts")
    abschnitte.LONG = 5000
    asked_short = []
    def shorten(text, schema, instruction=""):
        asked_short.append(text[:12]); return {"kurz": f"Kurz zu {text[:12]}"}
    check(abschnitte.summarize(conn, shorten, limit=50) >= 9 and f"Abschnitt 9" in " ".join(asked_short), asked_short)
    check(abschnitte.summarize(conn, shorten, limit=50) == 0, "nichts doppelt")
    overview = nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 9}"]})
    check("(Kurzfassung)" in overview and "Kurz zu Abschnitt" in overview, overview[-500:])
    abschnitte.LONG = 13000
    part = nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 9}#7", "brief:999999999"]})
    check("Abschnitt 7 von 9" in part and "300 Euro" in part and "gibt es nicht" in part, part[-300:])
    check(len(nachschlagen.run(conn, {"suche": [], "lesen": [f"brief:{BASE + 9}#{n}" for n in range(1, 5)]}, budget=2000)) <= 2100, "budget")
    # ein offener Brief kommt im Chat ganz mit, wenn er passt
    opened = api.api_chat._chat_opened(conn, f"brief:{BASE + 1}", False, None)
    check("ganzer Text" in opened and "Postfach 1234" in opened, opened[:300])
    check("Postfach" not in api.api_chat._chat_opened(conn, f"brief:{BASE + 1}", True, None), "online: kein volltext")

# 6. Im Kartengespraech: erst nachschlagen, dann antworten; die App fuehrt aus, was das Modell anfordert
rounds = []
def asking(text, schema, instruction="", **more):
    rounds.append({"text": text, "field": "nachschlagen" in schema["properties"]})
    if len(rounds) == 1:
        return {"antwort": "", "neue_aktion": "", "nachschlagen": {"suche": [], "lesen": [f"brief:{BASE + 9}#7"]}}
    return {"antwort": f"Laut brief:{BASE + 9} sind es 300 Euro je Kind.", "neue_aktion": ""}
api._card_extract = lambda source, message: asking
out = api.tasks_question(task_id, api.Message(text="Wie hoch ist die Kinderzulage laut den Bedingungen?"), "test")
check(len(rounds) == 2 and rounds[0]["field"] and "NACHGESCHLAGEN" in rounds[1]["text"] and "300 Euro" in rounds[1]["text"], rounds[-1]["text"][-500:])
check("300 Euro" in out["antwort"] and out["nachgeschlagen"] == [f"brief:{BASE + 9}#7"], out)

# 7. Seiten als Bild: Die App holt das PDF aus Paperless (hier nachgestellt) und zeigt dem Modell die Seite
import io
from PIL import Image
from brainmanager import api_import
sheets = [Image.new("RGB", (595, 842), "white") for _ in range(2)]
buffer = io.BytesIO(); sheets[0].save(buffer, "PDF", save_all=True, append_images=sheets[1:])
asked_for = []
class FakePaperless:
    def download(self, doc_id):
        asked_for.append(doc_id); return buffer.getvalue()
api_import._paperless = lambda: FakePaperless()
text, images = api.api_chat.look_up({"suche": [], "lesen": [f"brief:{BASE + 1}"], "seiten": [f"brief:{BASE + 1}@2", f"brief:{BASE + 1}@7"]})
check(asked_for == [BASE + 1, BASE + 1] and len(images) == 1 and images[0][1] == "image/jpeg", (asked_for, len(images)))
check("Postfach 1234" in text and "Seite 2 von 2, als Bild" in text and "Seite 7 gibt es nicht" in text, text[-300:])
check(api.api_chat.look_up({"suche": ["Kinderzulage"], "lesen": []}).startswith("Suche"), "ohne seiten nur text")
# an der Karte mit einem Modell, das sieht: Die Seite geht als Bild in die naechste Runde
seen_images = []
def looking(text, schema, instruction="", images=None, **more):
    seen_images.append(list(images or []))
    if len(seen_images) == 1:
        check("seiten" in schema["properties"]["nachschlagen"]["properties"], "karte bietet seiten an")
        return {"antwort": "", "neue_aktion": "", "nachschlagen": {"suche": [], "lesen": [], "seiten": [f"brief:{BASE + 1}@1"]}}
    return {"antwort": "Auf Seite 1 ist nichts angekreuzt.", "neue_aktion": ""}
SEES = {"id": "llamacpp:sieht", "name": "Sieht", "ort": "lokal", "modell": "sieht", "hinweis": "", "faehigkeiten": {"bilder": 4, "bilder_art": "bild", "aufwand": [], "stand": True}}
api.api_chat._chat_models = lambda: {"modelle": [SEES], "standard": "llamacpp:sieht"}
api._card_extract = lambda source, message: looking
out = api.tasks_question(task_id, api.Message(text="Schau dir Seite 1 an: Was ist angekreuzt?", modell="llamacpp:sieht"), "test")
check(len(seen_images) == 2 and seen_images[0] == [] and len(seen_images[1]) == 1 and "angekreuzt" in out["antwort"], (len(seen_images), out))

with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Archivtest%%' OR id = %s", (task_id,))
    conn.execute("DELETE FROM dokument WHERE paperless_id >= %s AND paperless_id < %s", (BASE, BASE + 100)); conn.commit()
print("kartearchiv ok", ok)
