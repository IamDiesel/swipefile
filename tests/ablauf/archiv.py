import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("archiv")
umgebung.datenbank()
import os, json
from brainmanager import api
from brainmanager.core import archiv, aufgaben
from brainmanager.core.db import connect
ok = lambda cond, text: print(("OK   " if cond else "FEHL ") + text)
with connect() as conn:
    # eigene Daten: zwei Mails (eine mit Betrag, ein Newsletter) und ein Brief mit Suchabschnitt
    aufgaben.ensure_schema(conn)
    conn.execute("DELETE FROM eintrag WHERE extern_id LIKE 'archiv-test/%'"); conn.execute("DELETE FROM dokument WHERE paperless_id = 9301")
    mail = lambda key, title, sender, text, meta: conn.execute(
        "INSERT INTO eintrag (modul, art, extern_id, titel, absender, absender_adresse, text, empfangen, meta) VALUES ('mail', 'mail', %s, %s, %s, %s, %s, now(), %s)",
        (f"archiv-test/{key}", title, sender, f"{key}@example.org", text, meta))
    mail("rechnung", "Ihre Rechnung", "Schreinerei Holzwurm", "Guten Tag, für den Einbau der Küchenarbeitsplatte berechnen wir 120,00 EUR. Bitte überweisen Sie den Betrag an die Schreinerei Holzwurm bis zum Monatsende. " * 2, "{}")
    mail("news", "Angebote der Woche", "Baumarkt", "Diese Woche: Schrauben, Dübel und Arbeitsplatten im Angebot. Jetzt zugreifen und sparen. " * 3, '{"massenmail": "ja"}')
    conn.execute("INSERT INTO dokument (paperless_id, titel, absender, dokumenttyp, kategorie, datum, kurzfassung) VALUES (9301, 'Beitragsrechnung Privathaftpflicht', 'Muster Versicherung', 'Rechnung', 'Versicherung', '2026-11-01', 'Jahresbeitrag')")
    conn.execute("INSERT INTO abschnitt (paperless_id, nr, text) VALUES (9301, 1, 'Der Jahresbeitrag für Ihre Privathaftpflicht beträgt 64,20 EUR und wird zum 1. Januar abgebucht.')")
    conn.execute("DROP TABLE IF EXISTS eintrag_abschnitt"); conn.commit()
    conn.execute(archiv.SCHEMA.replace("vector(1024)", "vector").split("CREATE INDEX IF NOT EXISTS eintrag_abschnitt_embedding")[0]); conn.commit()
    pend = archiv.pending_mails(conn); print("  offen:", len(pend))
    fake = lambda texts: [[0.0] * 3 for _ in texts]
    orig = archiv.vector_literal; archiv.vector_literal = lambda v: "[0,0,0]"   # gilt als Text wie als Vektor
    for i in pend: archiv.index_mail(conn, fake, i)
    archiv.vector_literal = orig
    ok(archiv.pending_mails(conn) == [] and conn.execute("SELECT count(*) FROM eintrag_abschnitt").fetchone()[0] >= len(pend) * 2, "Mails haben Suchabschnitte, Newsletter nicht")
    ok(conn.execute("SELECT count(*) FROM eintrag_abschnitt x JOIN eintrag e ON e.id = x.eintrag_id WHERE e.meta->>'massenmail' = 'ja'").fetchone()[0] == 0, "Newsletter bleiben draußen")
    hits = archiv.passages(conn, "Welchen Betrag muss ich an die Schreinerei überweisen?", None)
    for h in hits: print("  ", h["art"], h["ref"], "|", h["titel"][:30], "|", h["absender"][:20], "|", h["text"][:90])
    ok(hits and hits[0]["art"] == "mail" and "120,00 EUR" in " ".join(h["text"] for h in hits[:2]), "die Mail mit dem Betrag steht vorn")
    docs = archiv.passages(conn, "Jahresbeitrag Privathaftpflicht", None)
    ok(any(h["art"] == "brief" for h in docs), f"auch Briefe werden gefunden: {[(h['art'], h['titel'][:24]) for h in docs[:3]]}")
    cats = {h["kategorie"] for h in docs if h["art"] == "brief"}
    ok(not [h for h in archiv.passages(conn, "Jahresbeitrag Privathaftpflicht", None, locked=cats, mails=False)], "gesperrte Kategorien und Mails bleiben für Online-Modelle draußen")
    ok(archiv.passages(conn, "ab", None) == [], "zu kurze Frage: nichts")
    got = api.api_chat._chat_archive(conn, "Was kostet die Privathaftpflicht?", False); ok(isinstance(got, list), f"im Chat: {len(got)} Fundstellen (ohne erreichbare KI nur über Wörter)")
