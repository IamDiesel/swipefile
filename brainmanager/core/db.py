"""Zugriff auf die BrainManager-Datenbank (PostgreSQL mit pgvector)."""

from __future__ import annotations

import os

import psycopg
from . import tabellen

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS dokument (
    paperless_id  integer PRIMARY KEY,
    datei         text,
    titel         text NOT NULL,
    absender      text,
    dokumenttyp   text,
    kategorie     text,
    datum         date,
    betrag_eur    numeric(12, 2),
    frist         date,
    kennzeichen   jsonb NOT NULL DEFAULT '[]',
    schlagworte   jsonb NOT NULL DEFAULT '[]',
    kurzfassung   text,
    handlung      text,
    aktualisiert  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS abschnitt (
    id            bigserial PRIMARY KEY,
    paperless_id  integer NOT NULL REFERENCES dokument ON DELETE CASCADE,
    nr            integer NOT NULL,
    text          text NOT NULL,
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('german', text)) STORED,
    embedding     vector(1024)
);

CREATE INDEX IF NOT EXISTS abschnitt_tsv ON abschnitt USING gin (tsv);
CREATE INDEX IF NOT EXISTS abschnitt_embedding ON abschnitt
    USING hnsw (embedding vector_cosine_ops);
-- Kurzfassung eines Abschnitts sehr langer Briefe (abschnitte.py): die Uebersicht, die nichts auslaesst
ALTER TABLE abschnitt ADD COLUMN IF NOT EXISTS kurz text;
ALTER TABLE dokument ADD COLUMN IF NOT EXISTS art_frei text NOT NULL DEFAULT '';
"""


def connect() -> psycopg.Connection:
    """Verbindung mit den Werten aus der .env (zuvor Settings.load() aufrufen)."""
    return psycopg.connect(
        host=os.environ.get("BM_DB_HOST", "127.0.0.1"),
        port=int(os.environ.get("BM_DB_PORT", "15432")),
        dbname=os.environ.get("BM_DB_NAME", "brainmanager"),   # Tests laufen in einer eigenen Datenbank (tests/hilfen/umgebung.py)
        user="brainmanager",
        password=os.environ.get("POSTGRES_PASSWORD", ""),
    )


@tabellen.once("dokument", "abschnitt")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"
