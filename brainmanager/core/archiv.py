"""Textstellen aus dem Archiv fuer das Gespraech: Briefe und Mails, nach Woertern und Bedeutung.

Die Suchseite liefert je Dokument einen Steckbrief. Das Gespraech braucht etwas anderes: die
wenigen Textstellen, in denen die Antwort steht, mit ihrer Quelle. Dieses Modul sucht sie ueber
beide Bestaende zugleich (Abschnitte der Briefe, Abschnitte der Mails) und mischt drei Ranglisten:
Volltext, Wortteile und, wenn die lokale KI erreichbar ist, Bedeutung.

Mails bekommen dafuer eigene Abschnitte mit Einbettung (eintrag_abschnitt). Newsletter und
Rundschreiben bleiben draussen; sie waeren nur Rauschen.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Callable, Sequence

import psycopg

from ..modules.briefe.steckbrief import chunk_text
from . import anhaenge
from .db import vector_literal
from .search import fuse, query_terms
from . import tabellen

Embed = Callable[[list[str]], list[list[float]]]

SCHEMA = """
CREATE TABLE IF NOT EXISTS eintrag_abschnitt (
    id          bigserial PRIMARY KEY,
    eintrag_id  integer NOT NULL REFERENCES eintrag ON DELETE CASCADE,
    nr          integer NOT NULL,
    text        text NOT NULL,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('german', text)) STORED,
    embedding   vector(1024)
);
CREATE INDEX IF NOT EXISTS eintrag_abschnitt_eintrag ON eintrag_abschnitt (eintrag_id);
CREATE INDEX IF NOT EXISTS eintrag_abschnitt_tsv ON eintrag_abschnitt USING gin (tsv);
CREATE INDEX IF NOT EXISTS eintrag_abschnitt_embedding ON eintrag_abschnitt
    USING hnsw (embedding vector_cosine_ops);
"""
MAX_FILE_CHUNKS = 3      # je Anhang, falls sein Text bei der Mail durchsuchbar sein soll
MAX_MAIL_CHUNKS = 8      # der Anfang einer Mail traegt den Inhalt; lange Zitatketten braucht die Suche nicht


@tabellen.once("eintrag_abschnitt")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


# ---- Mails in die Suche aufnehmen ---------------------------------------------------------------

def pending_mails(conn: psycopg.Connection, limit: int = 40) -> list[int]:
    """Mails, die noch keine Suchabschnitte haben (ohne Newsletter und Rundschreiben)."""
    return [row[0] for row in conn.execute(
        "SELECT e.id FROM eintrag e WHERE e.art = 'mail' AND coalesce(e.meta->>'massenmail', 'nein') <> 'ja' "
        "AND NOT EXISTS (SELECT 1 FROM eintrag_abschnitt x WHERE x.eintrag_id = e.id) "
        "ORDER BY e.empfangen DESC NULLS LAST, e.id DESC LIMIT %s", (limit,))]


def mail_chunks(title: str, sender: str, received: Any, text: str,
                files: Iterable[tuple[str, str, str]] = ()) -> list[str]:
    """Abschnitt 0 sagt, was es ist (Betreff, Absender, Datum, Anhaenge); danach folgt der Text.
    `files` sind (Name, Text, Uebergabe) je Anhang. Der Text eines PDFs kommt nur dazu, wenn es
    nicht an Paperless geht: Dort wird es als eigenes Dokument durchsuchbar, und derselbe Inhalt
    soll in der Suche nicht doppelt stehen."""
    files = list(files)
    day = f" vom {received.date():%d.%m.%Y}" if received else ""
    head = f"E-Mail von {sender or 'unbekannt'}{day}. Betreff: {title}"
    if files:
        head += ". Anhänge: " + ", ".join(name for name, _, _ in files)
    chunks = [head, *chunk_text(text or "")[:MAX_MAIL_CHUNKS]]
    for name, content, handed in files:
        if content and handed in ("keine", "abgelehnt"):
            chunks += [f"Anhang „{name}“: {part}" for part in chunk_text(content)[:MAX_FILE_CHUNKS]]
    return chunks


def forget_mail(conn: psycopg.Connection, entry_id: int) -> None:
    """Nimmt eine Mail aus dem Suchindex; der naechste Durchlauf nimmt sie neu auf (z. B. nachdem
    ihre Anhaenge nachgeholt wurden). Ohne commit."""
    conn.execute("DELETE FROM eintrag_abschnitt WHERE eintrag_id = %s", (entry_id,))


def index_mail(conn: psycopg.Connection, embed: Embed, entry_id: int) -> int:
    """Legt die Suchabschnitte einer Mail an. Gibt ihre Zahl zurueck."""
    row = conn.execute("SELECT titel, absender, empfangen, text FROM eintrag WHERE id = %s", (entry_id,)).fetchone()
    if not row:
        return 0
    chunks = mail_chunks(*row, files=anhaenge.texts(conn, entry_id))
    conn.commit()   # nichts offen halten, waehrend die KI rechnet
    vectors = embed(chunks)
    conn.execute("DELETE FROM eintrag_abschnitt WHERE eintrag_id = %s", (entry_id,))
    for number, (chunk, vector) in enumerate(zip(chunks, vectors)):
        conn.execute("INSERT INTO eintrag_abschnitt (eintrag_id, nr, text, embedding) VALUES (%s, %s, %s, %s::vector)",
                     (entry_id, number, chunk, vector_literal(vector)))
    conn.commit()
    return len(chunks)


# ---- Textstellen suchen -------------------------------------------------------------------------

TABLES = (("brief", "abschnitt", "paperless_id"), ("mail", "eintrag_abschnitt", "eintrag_id"))
FTS = ("SELECT id, {key}, text, ts_rank(tsv, q) FROM {table}, "
       "to_tsquery('german', replace(plainto_tsquery('german', %s)::text, '&', '|')) q "
       "WHERE tsv @@ q ORDER BY 4 DESC LIMIT %s")
VECTOR = "SELECT id, {key}, text, embedding <=> %s::vector FROM {table} WHERE embedding IS NOT NULL ORDER BY 4 LIMIT %s"


def _rank(conn: psycopg.Connection, query: str, embed: Embed | None, pool: int) -> tuple[dict, dict]:
    """Drei Ranglisten ueber beide Bestaende. Gibt die Treffer (Schluessel -> Quelle, Text) und
    ihre gemischte Wertung zurueck."""
    found: dict[tuple[str, int], tuple[int, str]] = {}
    fts, exact, near = [], [], []
    terms = query_terms(query)
    for kind, table, key in TABLES:
        for row in conn.execute(FTS.format(table=table, key=key), (query, pool)).fetchall():
            found[(kind, row[0])] = (row[1], row[2])
            fts.append((-row[3], (kind, row[0])))
        if terms:
            score = " + ".join("(text ILIKE %s)::int" for _ in terms)
            for row in conn.execute(
                    f"SELECT id, {key}, text, hits FROM (SELECT id, {key}, text, nr, {score} AS hits FROM {table}) s "
                    "WHERE hits > 0 ORDER BY hits DESC, nr LIMIT %s", (*[f"%{t}%" for t in terms], pool)).fetchall():
                found[(kind, row[0])] = (row[1], row[2])
                exact.append((-row[3], (kind, row[0])))
    if embed is not None:
        try:
            vector = vector_literal(embed([query])[0])
            for kind, table, key in TABLES:
                for row in conn.execute(VECTOR.format(table=table, key=key), (vector, pool)).fetchall():
                    found[(kind, row[0])] = (row[1], row[2])
                    near.append((row[3], (kind, row[0])))
        except Exception:   # lokale KI nicht erreichbar: dann zaehlen nur die Woerter
            conn.rollback()
    rankings = [[key for _, key in sorted(ranking, key=lambda pair: pair[0])[:pool]] for ranking in (fts, exact, near)]
    return found, fuse(rankings)


def window(text: str, terms: Sequence[str], size: int) -> str:
    """Der Ausschnitt eines Abschnitts, in dem die gesuchten Woerter stehen."""
    text = " ".join(text.split())
    if len(text) <= size:
        return text
    low = text.lower()
    hits = sorted(pos for pos in (low.find(term) for term in terms) if pos >= 0)
    start = max(0, hits[0] - size // 4) if hits else 0
    start = min(start, len(text) - size)
    if start > 0:   # am Wortanfang beginnen
        space = text.find(" ", start)
        start = space + 1 if 0 <= space < start + 40 else start
    cut = text[start:start + size]
    return ("… " if start > 0 else "") + cut + (" …" if start + size < len(text) else "")


def passages(conn: psycopg.Connection, query: str, embed: Embed | None = None, *, limit: int = 5,
             size: int = 450, locked: frozenset[str] | set[str] = frozenset(), mails: bool = True,
             per_source: int = 2, pool: int = 24,
             only: set[tuple[str, int]] | None = None) -> list[dict[str, Any]]:
    """Die besten Textstellen zur Frage, hoechstens `per_source` je Schreiben. locked: Kategorien,
    deren Briefe nicht herausgegeben werden; mails=False laesst Mails weg (fuer Online-Modelle);
    only: nur diese Schreiben zaehlen, als (Art, Kennung), z. B. die Unterlagen eines Steuerjahrs."""
    query = " ".join(query.split())[:400]
    if len(query) < 3:
        return []
    found, scores = _rank(conn, query, embed, pool * 4 if only is not None else pool)
    order = sorted(scores, key=scores.get, reverse=True)
    doc_ids = list({found[key][0] for key in order if key[0] == "brief"})
    mail_ids = list({found[key][0] for key in order if key[0] == "mail"})
    docs = {row[0]: row for row in conn.execute(
        "SELECT paperless_id, titel, absender, datum, coalesce(kategorie, 'Sonstiges') FROM dokument "
        "WHERE paperless_id = ANY(%s)", (doc_ids,)).fetchall()} if doc_ids else {}
    entries = {row[0]: row for row in conn.execute(
        "SELECT id, titel, absender, empfangen::date FROM eintrag WHERE id = ANY(%s)", (mail_ids,)).fetchall()} if mail_ids else {}
    terms = query_terms(query)
    taken: dict[tuple[str, int], int] = defaultdict(int)
    out: list[dict[str, Any]] = []
    for key in order:
        kind, (ref, text) = key[0], found[key]
        if only is not None and (kind, ref) not in only:
            continue
        if kind == "mail":
            meta = entries.get(ref)
            if not mails or not meta:
                continue
            category = ""
        else:
            meta = docs.get(ref)
            if not meta or meta[4] in locked:
                continue
            category = meta[4]
        if taken[(kind, ref)] >= per_source:
            continue
        taken[(kind, ref)] += 1
        out.append({"art": kind, "ref": ref, "titel": meta[1] or "", "absender": meta[2] or "",
                    "datum": meta[3].isoformat() if meta[3] else None, "kategorie": category,
                    "text": window(text, terms, size)})
        if len(out) >= limit:
            break
    return out
