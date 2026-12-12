"""Protokoll der Sammelaenderungen: Was Claude oder der Chat auf einmal geordnet hat, laesst sich
nachlesen und zuruecknehmen.

Vor jeder Sammelaenderung wird der Stand der betroffenen Schreiben festgehalten: ihre Schlagworte,
in welchen Vorgaengen sie stehen und ob ein Vorgangs-Vorschlag abgelehnt war. Zuruecknehmen setzt
genau diese drei Dinge auf den Stand davor. Alles andere an den Schreiben bleibt unberuehrt.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS sammel_aenderung (
    id       serial PRIMARY KEY,
    zeit     timestamptz NOT NULL DEFAULT now(),
    quelle   text NOT NULL,
    was      text NOT NULL,
    vorher   jsonb NOT NULL,
    zurueck  timestamptz
);
ALTER TABLE sammel_aenderung ADD COLUMN IF NOT EXISTS vorgang text NOT NULL DEFAULT '';
ALTER TABLE sammel_aenderung ADD COLUMN IF NOT EXISTS teile text NOT NULL DEFAULT '';
"""
SOURCES = {"claude": "Claude", "chat": "Chat in der App", "du": "Du"}


@tabellen.once("sammel_aenderung")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def snapshot(conn: psycopg.Connection, task_ids: list[int]) -> list[dict[str, Any]]:
    """Der Stand der Schreiben, bevor sie geordnet werden."""
    threads: dict[int, list[int]] = {}
    for task_id, thread_id in conn.execute(
            "SELECT aufgabe_id, vorgang_id FROM vorgang_eintrag WHERE aufgabe_id = ANY(%s)", (task_ids,)):
        threads.setdefault(task_id, []).append(thread_id)
    return [{"id": task_id, "schlagworte": list(tags or []), "eigen": bool(own), "vorgaenge": sorted(threads.get(task_id, [])),
             "abgelehnt": declined == "ja"}
            for task_id, tags, own, declined in conn.execute(
                "SELECT id, schlagworte, schlagworte_eigen, empfehlung->>'vorgang_abgelehnt' FROM aufgabe WHERE id = ANY(%s) ORDER BY id",
                (task_ids,))]


def describe(count: int, thread: str, decline: bool, add: list[str], remove: list[str]) -> str:
    parts = []
    if thread.strip():
        parts.append(f"dem Vorgang „{thread.strip()}“ zugeordnet")
    elif decline:
        parts.append("Vorgangs-Vorschlag abgelehnt")
    if add:
        parts.append("Schlagworte dazu: " + ", ".join(add))
    if remove:
        parts.append("Schlagworte weg: " + ", ".join(remove))
    return f"{count} Schreiben: " + "; ".join(parts or ["ohne Änderung"])


def started(conn: psycopg.Connection) -> Any:
    """Der Zeitpunkt, bevor eine Sammelaenderung beginnt: der Beginn der laufenden Transaktion.
    Ein Vorgang, der in ihr oder danach entsteht, traegt denselben oder einen spaeteren Stempel."""
    return conn.execute("SELECT now()").fetchone()[0]


PARTS = ("schlagworte", "vorgang", "ablehnung")


def record(conn: psycopg.Connection, source: str, what: str, before: list[dict[str, Any]], since: Any = None,
           thread: str = "", parts: tuple[str, ...] = PARTS) -> int | None:
    """Haelt eine Sammelaenderung fest. Ohne betroffene Schreiben entsteht kein Eintrag. `since`
    ist der Zeitpunkt vor der Aenderung, `thread` der Vorgang, dem zugeordnet wurde, `parts` das,
    was die Aenderung angefasst hat: Nur das wird beim Zuruecknehmen zurueckgesetzt."""
    if not before:
        return None
    row = conn.execute("INSERT INTO sammel_aenderung (quelle, was, vorher, zeit, vorgang, teile) VALUES (%s, %s, %s, coalesce(%s, now()), %s, %s) RETURNING id",
                       (source if source in SOURCES else "du", what[:400], json.dumps(before, ensure_ascii=False), since,
                        thread.strip()[:200], ",".join(part for part in parts if part in PARTS))).fetchone()
    conn.commit()
    return row[0]


def recent(conn: psycopg.Connection, limit: int = 30) -> list[dict[str, Any]]:
    return [{"id": change_id, "zeit": when.isoformat(timespec="minutes"), "quelle": SOURCES.get(source, source), "was": what,
             "anzahl": count, "zurueckgenommen": undone.isoformat(timespec="minutes") if undone else None}
            for change_id, when, source, what, count, undone in conn.execute(
                "SELECT id, zeit, quelle, was, jsonb_array_length(vorher), zurueck FROM sammel_aenderung ORDER BY id DESC LIMIT %s", (limit,))]


def undo(conn: psycopg.Connection, change_id: int) -> int:
    """Nimmt zurueck, was diese Aenderung angefasst hat: Schlagworte auf den Stand davor, die
    Zuordnung zu ihrem Vorgang, die Ablehnung eines Vorschlags. Was spaetere Aenderungen an
    anderen Dingen getan haben, bleibt. Ein Vorgang, der mit der Aenderung entstand und danach
    leer ist, wird entfernt. Gibt die Zahl der zurueckgesetzten Schreiben zurueck."""
    row = conn.execute("SELECT zeit, vorher, zurueck, vorgang, teile FROM sammel_aenderung WHERE id = %s", (change_id,)).fetchone()
    if not row:
        raise LookupError("Diese Änderung gibt es nicht.")
    when, before, undone, thread, parts = row
    if undone:
        raise ValueError("Diese Änderung ist schon zurückgenommen.")
    parts = set(parts.split(",")) if parts else set(PARTS)
    restored = 0
    for item in before:
        if not conn.execute("SELECT 1 FROM aufgabe WHERE id = %s", (item["id"],)).fetchone():
            continue   # das Schreiben gibt es nicht mehr
        if "schlagworte" in parts:
            conn.execute("UPDATE aufgabe SET schlagworte = %s, schlagworte_eigen = %s WHERE id = %s",
                         (item["schlagworte"], item["eigen"], item["id"]))
        if "vorgang" in parts and thread:
            conn.execute("DELETE FROM vorgang_eintrag x USING vorgang v WHERE v.id = x.vorgang_id AND lower(v.name) = lower(%s) "
                         "AND x.aufgabe_id = %s AND x.vorgang_id <> ALL(%s)", (thread, item["id"], item["vorgaenge"]))
        if "ablehnung" in parts and not item["abgelehnt"]:
            conn.execute("UPDATE aufgabe SET empfehlung = empfehlung - 'vorgang_abgelehnt' WHERE id = %s", (item["id"],))
        restored += 1
    if thread:   # nur der Vorgang dieser Aenderung, nur wenn er mit ihr entstand und jetzt leer ist
        conn.execute("DELETE FROM vorgang v WHERE lower(v.name) = lower(%s) AND v.erstellt >= %s "
                     "AND NOT EXISTS (SELECT 1 FROM vorgang_eintrag x WHERE x.vorgang_id = v.id)", (thread, when))
    conn.execute("UPDATE sammel_aenderung SET zurueck = now() WHERE id = %s", (change_id,))
    conn.commit()
    return restored
