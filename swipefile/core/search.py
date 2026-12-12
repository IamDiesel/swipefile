"""Gestufte Suche: Volltext und Bedeutungssuche zusammen, Ergebnis zuerst als Steckbrief.

Volltext findet exakte Dinge (Kundennummer, Name), Embeddings finden Sinngemaesses
("Was kostet meine Hausrat?"). Beide Ranglisten werden per Reciprocal Rank Fusion gemischt.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Callable

import psycopg

from .db import vector_literal

FTS_SQL = """
SELECT id, paperless_id, text
FROM abschnitt,
     -- Woerter mit ODER verknuepfen: Fragen in ganzen Saetzen sollen trotzdem treffen
     to_tsquery('german', replace(plainto_tsquery('german', %s)::text, '&', '|')) q
WHERE tsv @@ q
ORDER BY ts_rank(tsv, q) DESC
LIMIT %s
"""

STOPWORDS = {"kostet", "kosten", "meine", "meinen", "meiner", "welche", "welcher", "wieviel",
             "haben", "gibt", "wurde", "wurden", "bitte", "zeige", "finde", "suche", "letzte",
             "letzten", "aktuelle", "aktuellen", "hoch", "wann", "muss", "noch"}


def query_terms(query: str) -> list[str]:
    """Tragende Woerter der Frage. Sie werden als Wortteil gesucht, damit 'Haftpflicht'
    auch 'Privathaftpflichtversicherung' findet (die Volltextsuche zerlegt keine Komposita)."""
    words = re.findall(r"[0-9A-Za-zÄÖÜäöüß][0-9A-Za-zÄÖÜäöüß\-]{3,}", query)
    return [w for w in dict.fromkeys(w.lower() for w in words) if w not in STOPWORDS][:6]


def substring_hits(conn: psycopg.Connection, terms: list[str], pool: int) -> list[tuple]:
    if not terms:
        return []
    score = " + ".join("(text ILIKE %s)::int" for _ in terms)
    params = [f"%{t}%" for t in terms]
    return conn.execute(
        f"SELECT id, paperless_id, text FROM (SELECT id, paperless_id, text, nr, {score} AS hits "
        f"FROM abschnitt) s WHERE hits > 0 ORDER BY hits DESC, nr ASC LIMIT %s",
        (*params, pool)).fetchall()


VECTOR_SQL = """
SELECT id, paperless_id, text
FROM abschnitt
ORDER BY embedding <=> %s::vector
LIMIT %s
"""

DOC_SQL = """
SELECT paperless_id, titel, absender, dokumenttyp, kategorie, datum, betrag_eur, frist,
       kurzfassung, handlung
FROM dokument WHERE paperless_id = ANY(%s)
"""


def fuse(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion ueber mehrere Ranglisten von Abschnitts-IDs."""
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for position, item in enumerate(ranking):
            scores[item] += 1.0 / (k + position + 1)
    return dict(scores)


def search(conn: psycopg.Connection, query: str, embed: Callable[[list[str]], list[list[float]]],
           limit: int = 5, pool: int = 20) -> list[dict]:
    """Gibt je Dokument Steckbrief-Felder und den besten Textabschnitt zurueck."""
    fts = conn.execute(FTS_SQL, (query, pool)).fetchall()
    exact = substring_hits(conn, query_terms(query), pool)
    vec = conn.execute(VECTOR_SQL, (vector_literal(embed([query])[0]), pool)).fetchall()

    chunks = {row[0]: row for row in [*fts, *exact, *vec]}
    scores = fuse([[r[0] for r in fts], [r[0] for r in exact], [r[0] for r in vec]])

    best: dict[int, tuple[float, str]] = {}
    total: dict[int, float] = defaultdict(float)
    for chunk_id, score in scores.items():
        _, doc_id, text = chunks[chunk_id]
        # Nur der beste Abschnitt zaehlt: lange Dokumente sollen nicht durch Masse gewinnen
        total[doc_id] = max(total[doc_id], score)
        if doc_id not in best or score > best[doc_id][0]:
            best[doc_id] = (score, text)

    top = sorted(total, key=total.get, reverse=True)[:limit]
    columns = ["paperless_id", "titel", "absender", "dokumenttyp", "kategorie", "datum",
               "betrag_eur", "frist", "kurzfassung", "handlung"]
    docs = {row[0]: dict(zip(columns, row)) for row in conn.execute(DOC_SQL, (top,)).fetchall()}
    return [{**docs[d], "treffer": round(total[d], 4), "abschnitt": best[d][1][:300]}
            for d in top if d in docs]
