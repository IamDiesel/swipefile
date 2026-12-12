"""Absender vereinheitlichen.

Jeder Absender hat EINEN Anzeigenamen und beliebig viele Schreibweisen (Aliase).
Was die KI aus einem Brief liest, wird ueber die Aliase auf den Anzeigenamen abgebildet.
Zusammenfuehren und Umbenennen geht jederzeit nachtraeglich; die Aliase bleiben erhalten,
sodass kuenftige Briefe mit einer alten Schreibweise automatisch richtig landen.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from itertools import combinations

import psycopg
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS absender (
    id    serial PRIMARY KEY,
    name  text UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS absender_alias (
    alias        text PRIMARY KEY,           -- normalisierte Schreibweise
    schreibweise text NOT NULL,              -- wie sie im Brief stand
    absender_id  integer NOT NULL REFERENCES absender ON DELETE CASCADE
);
ALTER TABLE dokument ADD COLUMN IF NOT EXISTS absender_roh text;
ALTER TABLE dokument ADD COLUMN IF NOT EXISTS absender_id integer REFERENCES absender;
"""

LEGAL_FORMS = re.compile(
    r"\b(gmbh|mbh|ag|kg|ohg|se|ev|e v|a g|vvag|co|kdoer|ggmbh|gbr)\b")
# Woerter, die viele Absender teilen und deshalb nichts ueber Gleichheit sagen
GENERIC = {"versicherung", "versicherungen", "versichern", "krankenversicherung", "praxis",
           "deutsche", "deutscher", "stuttgart", "verband", "verein", "kreisverband",
           "finanzamt", "stadt", "gemeinde", "bank", "sparkasse", "gesellschaft", "bausparen",
           "krankenversicherungsverein", "medizin", "innere"}


def norm_key(name: str) -> str:
    text = name.lower().replace("&", " und ")
    text = re.sub(r"[^a-z0-9äöüß ]+", " ", text)
    text = LEGAL_FORMS.sub(" ", text)
    return " ".join(text.split())


def distinctive_tokens(name: str) -> set[str]:
    return {t for t in norm_key(name).split() if len(t) >= 5 and t not in GENERIC}


def similar(a: str, b: str) -> bool:
    """Vorsichtiger Hinweis auf denselben Absender. Entscheidet nichts allein."""
    key_a, key_b = norm_key(a), norm_key(b)
    if key_a == key_b:
        return True
    if distinctive_tokens(a) & distinctive_tokens(b):
        return True
    return SequenceMatcher(None, key_a, key_b).ratio() >= 0.85


@tabellen.once("absender", "absender_alias")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def resolve(conn: psycopg.Connection, raw: str) -> tuple[int | None, str]:
    """Bildet eine gelesene Schreibweise auf (ID, Anzeigename) ab; legt Neues an."""
    raw = " ".join(raw.split())
    key = norm_key(raw)
    if not key:
        return None, raw
    row = conn.execute(
        "SELECT a.id, a.name FROM absender_alias x JOIN absender a ON a.id = x.absender_id "
        "WHERE x.alias = %s", (key,)).fetchone()
    if row:
        return row[0], row[1]
    row = conn.execute("INSERT INTO absender (name) VALUES (%s) ON CONFLICT (name) DO UPDATE "
                       "SET name = EXCLUDED.name RETURNING id, name", (raw,)).fetchone()
    conn.execute("INSERT INTO absender_alias (alias, schreibweise, absender_id) "
                 "VALUES (%s, %s, %s) ON CONFLICT (alias) DO NOTHING", (key, raw, row[0]))
    return row[0], row[1]


def _id(conn: psycopg.Connection, name: str) -> int:
    row = conn.execute("SELECT id FROM absender WHERE name = %s", (name,)).fetchone()
    if not row:
        raise LookupError(f"Absender nicht gefunden: {name!r}")
    return row[0]


def merge(conn: psycopg.Connection, keep: str, other: str) -> list[int]:
    """Fuehrt `other` in `keep` zusammen. Gibt die betroffenen Dokument-IDs zurueck."""
    keep_id, other_id = _id(conn, keep), _id(conn, other)
    if keep_id == other_id:
        return []
    conn.execute("UPDATE absender_alias SET absender_id = %s WHERE absender_id = %s",
                 (keep_id, other_id))
    docs = [r[0] for r in conn.execute(
        "UPDATE dokument SET absender_id = %s, absender = %s WHERE absender_id = %s "
        "RETURNING paperless_id", (keep_id, keep, other_id))]
    conn.execute("DELETE FROM absender WHERE id = %s", (other_id,))
    return sorted(docs)


def rename(conn: psycopg.Connection, old: str, new: str) -> list[int]:
    """Aendert den Anzeigenamen; die alte Schreibweise bleibt als Alias gueltig."""
    sender_id = _id(conn, old)
    conn.execute("UPDATE absender SET name = %s WHERE id = %s", (new, sender_id))
    conn.execute("INSERT INTO absender_alias (alias, schreibweise, absender_id) "
                 "VALUES (%s, %s, %s) ON CONFLICT (alias) DO NOTHING",
                 (norm_key(new), new, sender_id))
    return sorted(r[0] for r in conn.execute(
        "UPDATE dokument SET absender = %s WHERE absender_id = %s RETURNING paperless_id",
        (new, sender_id)))


def overview(conn: psycopg.Connection) -> list[tuple[str, int, list[str]]]:
    return [(name, count, spellings) for name, count, spellings in conn.execute(
        "SELECT a.name, (SELECT count(*) FROM dokument d WHERE d.absender_id = a.id), "
        "       array(SELECT schreibweise FROM absender_alias x WHERE x.absender_id = a.id "
        "             ORDER BY 1) "
        "FROM absender a ORDER BY a.name")]


def suggestions(conn: psycopg.Connection) -> list[tuple[str, str]]:
    names = [row[0] for row in conn.execute("SELECT name FROM absender ORDER BY name")]
    return [(a, b) for a, b in combinations(names, 2) if similar(a, b)]
