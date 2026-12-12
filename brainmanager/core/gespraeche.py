"""Gespraeche mit der KI, die bleiben. Ein Gespraech gehoert zu einem Vorgang; es lassen sich beliebig viele fuehren.

Aufbewahrt wird der Wortlaut (deine Nachrichten und die Antworten), auf diesem Rechner. Bilder werden nicht aufbewahrt.
Das Gespraech "Frag die KI" ohne Vorgang bleibt fluechtig wie bisher.
"""

from __future__ import annotations

from typing import Any

import psycopg
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS gespraech (
    id         serial PRIMARY KEY,
    vorgang_id integer NOT NULL REFERENCES vorgang ON DELETE CASCADE,
    titel      text NOT NULL DEFAULT '',
    modell     text NOT NULL DEFAULT '',
    ort        text NOT NULL DEFAULT 'lokal',
    erstellt   timestamptz NOT NULL DEFAULT now(),
    geaendert  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gespraech_vorgang ON gespraech (vorgang_id);
CREATE TABLE IF NOT EXISTS gespraech_nachricht (
    id           serial PRIMARY KEY,
    gespraech_id integer NOT NULL REFERENCES gespraech ON DELETE CASCADE,
    rolle        text NOT NULL,
    text         text NOT NULL DEFAULT '',
    zeit         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gespraech_nachricht_gespraech ON gespraech_nachricht (gespraech_id, id);
"""
ROLES = ("du", "ki")
TITLE_CHARS = 70
MESSAGE_CHARS = 20000


@tabellen.once("gespraech", "gespraech_nachricht")
def ensure_schema(conn: psycopg.Connection) -> None:
    from . import vorgaenge
    vorgaenge.ensure_schema(conn)
    conn.execute(SCHEMA)
    conn.commit()


def _title(text: Any) -> str:
    return " ".join(str(text or "").split())[:TITLE_CHARS]


def create(conn: psycopg.Connection, thread_id: int, title: str = "") -> dict[str, Any]:
    row = conn.execute("INSERT INTO gespraech (vorgang_id, titel) SELECT id, %s FROM vorgang WHERE id = %s RETURNING id",
                       (_title(title), thread_id)).fetchone()
    if not row:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    conn.commit()
    return get(conn, row[0])


def of_thread(conn: psycopg.Connection, thread_id: int) -> list[dict[str, Any]]:
    """Die Gespraeche eines Vorgangs, das zuletzt gefuehrte zuerst. Leere (nie benutzte) fallen weg."""
    return [{"id": row[0], "titel": row[1] or "Gespräch", "modell": row[2], "ort": row[3], "geaendert": row[4].isoformat(), "nachrichten": row[5]}
            for row in conn.execute(
                "SELECT g.id, g.titel, g.modell, g.ort, g.geaendert, count(n.id) FROM gespraech g LEFT JOIN gespraech_nachricht n "
                "ON n.gespraech_id = g.id WHERE g.vorgang_id = %s GROUP BY g.id HAVING count(n.id) > 0 ORDER BY g.geaendert DESC, g.id DESC",
                (thread_id,)).fetchall()]


def get(conn: psycopg.Connection, talk_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT g.id, g.vorgang_id, v.name, g.titel, g.modell, g.ort, g.geaendert FROM gespraech g JOIN vorgang v "
                       "ON v.id = g.vorgang_id WHERE g.id = %s", (talk_id,)).fetchone()
    if not row:
        raise LookupError("Dieses Gespräch gibt es nicht mehr.")
    out = dict(zip(("id", "vorgang_id", "vorgang", "titel", "modell", "ort", "geaendert"), row))
    out["titel"] = out["titel"] or "Gespräch"
    out["geaendert"] = out["geaendert"].isoformat()
    out["nachrichten"] = [{"rolle": role, "text": text, "zeit": at.isoformat()} for role, text, at in conn.execute(
        "SELECT rolle, text, zeit FROM gespraech_nachricht WHERE gespraech_id = %s ORDER BY id", (talk_id,)).fetchall()]
    return out


def add_turn(conn: psycopg.Connection, talk_id: int, question: str, answer: str, model: str = "", place: str = "lokal") -> None:
    """Haengt eine Frage und ihre Antwort an. Die erste Frage gibt dem Gespraech seinen Namen."""
    if not conn.execute("UPDATE gespraech SET geaendert = now(), modell = %s, ort = %s, titel = CASE WHEN titel = '' THEN %s ELSE titel END "
                        "WHERE id = %s", (model, place, _title(question), talk_id)).rowcount:
        conn.rollback()
        raise LookupError("Dieses Gespräch gibt es nicht mehr.")
    for role, text in (("du", question), ("ki", answer)):
        conn.execute("INSERT INTO gespraech_nachricht (gespraech_id, rolle, text) VALUES (%s, %s, %s)", (talk_id, role, str(text or "")[:MESSAGE_CHARS]))
    conn.commit()


def rename(conn: psycopg.Connection, talk_id: int, title: str) -> None:
    if not _title(title):
        raise ValueError("Der Name fehlt")
    if not conn.execute("UPDATE gespraech SET titel = %s WHERE id = %s", (_title(title), talk_id)).rowcount:
        conn.rollback()
        raise LookupError("Dieses Gespräch gibt es nicht mehr.")
    conn.commit()


def delete(conn: psycopg.Connection, talk_id: int) -> None:
    if not conn.execute("DELETE FROM gespraech WHERE id = %s", (talk_id,)).rowcount:
        conn.rollback()
        raise LookupError("Dieses Gespräch gibt es nicht mehr.")
    conn.commit()
