"""Steckbrief und Suchindex fuer ein Dokument aus Paperless.

Genutzt vom Import-Dienst der App und vom Skript scripts/steckbriefe.py. Damit nie zwei Stellen
gleichzeitig dasselbe Dokument auswerten, gibt es eine gemeinsame Sperre in der Datenbank.
"""

from __future__ import annotations

import json

import psycopg

from ...ai.base import DataClass
from ...core import absender, altbestand
from ...core.db import vector_literal
from .paperless import PaperlessClient, PaperlessDocument
from .steckbrief import Steckbrief, chunk_text, instruction, schema

LOCK_KEY = 20261201   # beliebige feste Zahl: "hier wird gerade ausgewertet"

UPSERT = """
INSERT INTO dokument (paperless_id, datei, titel, absender, dokumenttyp, kategorie, datum,
                      betrag_eur, frist, kennzeichen, schlagworte, kurzfassung, handlung)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (paperless_id) DO UPDATE SET
    datei = EXCLUDED.datei, titel = EXCLUDED.titel, absender = EXCLUDED.absender,
    dokumenttyp = EXCLUDED.dokumenttyp, kategorie = EXCLUDED.kategorie, datum = EXCLUDED.datum,
    betrag_eur = EXCLUDED.betrag_eur, frist = EXCLUDED.frist, kennzeichen = EXCLUDED.kennzeichen,
    schlagworte = EXCLUDED.schlagworte, kurzfassung = EXCLUDED.kurzfassung,
    handlung = EXCLUDED.handlung, aktualisiert = now()
"""


def lock(conn: psycopg.Connection) -> None:
    """Wartet, bis keine andere Stelle mehr auswertet, und sperrt dann selbst."""
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    conn.commit()


def try_lock(conn: psycopg.Connection) -> bool:
    free = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
    conn.commit()
    return bool(free)


def unlock(conn: psycopg.Connection) -> None:
    conn.rollback()   # nach einem Fehler ist die Verbindung sonst nicht mehr ansprechbar
    conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    conn.commit()


def is_indexed(conn: psycopg.Connection, doc_id: int) -> bool:
    return conn.execute("SELECT 1 FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone() is not None


def index_document(conn: psycopg.Connection, router, doc: PaperlessDocument, *,
                   client: PaperlessClient | None = None, category: str | None = None,
                   task: str = "briefe") -> tuple[Steckbrief, int]:
    """Erzeugt Steckbrief und Suchabschnitte. Gibt den Steckbrief und die Zahl der Abschnitte
    zurueck. category legt die Kategorie fest; sonst gilt der Ordner-Hinweis im Dateinamen, und
    ohne den entscheidet die KI. task: die Aufgabe, deren Modell liest ("briefe" oder "mails")."""
    conn.commit()   # nichts offen halten, waehrend die KI rechnet
    raw = router.extract(doc.text[:12000], schema(), instruction=instruction(),
                         data_class=DataClass.LOCAL_ONLY, source=f"briefe/{doc.id}", task=task)
    brief = Steckbrief.from_model_output(raw)
    if fixed := category or altbestand.category_for(doc.datei):
        brief.kategorie = fixed
    sender_raw = brief.absender
    sender_id, brief.absender = absender.resolve(conn, sender_raw)
    chunks = [brief.as_text(), *chunk_text(doc.text)]
    conn.commit()
    vectors = router.embed(chunks)
    conn.execute(UPSERT, (
        doc.id, doc.datei, brief.titel, brief.absender, brief.dokumenttyp,
        brief.kategorie, brief.datum, brief.betrag_eur, brief.frist,
        json.dumps(brief.kennzeichen, ensure_ascii=False),
        json.dumps(brief.schlagworte, ensure_ascii=False),
        brief.kurzfassung, brief.handlung))
    conn.execute("UPDATE dokument SET absender_roh = %s, absender_id = %s, art_frei = %s WHERE paperless_id = %s",
                 (sender_raw, sender_id, brief.art_frei, doc.id))
    conn.execute("DELETE FROM abschnitt WHERE paperless_id = %s", (doc.id,))
    for number, (chunk, vector) in enumerate(zip(chunks, vectors)):
        conn.execute("INSERT INTO abschnitt (paperless_id, nr, text, embedding) VALUES (%s, %s, %s, %s::vector)",
                     (doc.id, number, chunk, vector_literal(vector)))
    conn.commit()
    if client:
        client.write_back(doc.id, brief)
    return brief, len(chunks)
