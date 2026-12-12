"""Zuordnungsregeln: Die App lernt aus deinen Zuordnungen, aber nur mit deiner Zustimmung.

Ordnest du Schreiben desselben Absenders dreimal demselben Vorgang oder Vertrag zu, fragt die App einmal, ob neue
Schreiben dieses Absenders kuenftig von selbst dorthin sollen. Eine Regel entsteht nur durch deine Antwort, steht in
den Einstellungen und laesst sich dort entfernen. Sie gilt fuer Schreiben, die nach ihrer Entstehung eintreffen;
die bisherigen ordnest du auf Wunsch einmal mit, wenn du die Regel bestaetigst.

Was eine Regel zugeordnet hat, steht im Protokoll der Regel und laesst sich dort einzeln zuruecknehmen.
"""

from __future__ import annotations

from typing import Any

import psycopg

from . import adressen, schlagworte
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS zuordnung_regel (
    id       serial PRIMARY KEY,
    absender text NOT NULL,              -- wie schlagworte.sender_key: Domain, Adresse oder Name
    name     text NOT NULL DEFAULT '',   -- wie der Absender angezeigt wird
    ziel     text NOT NULL,              -- vorgang:3 oder vertrag:7
    stand    text NOT NULL DEFAULT 'aktiv',   -- aktiv | nicht_fragen
    erstellt timestamptz NOT NULL DEFAULT now(),
    UNIQUE (absender, ziel)
);
CREATE TABLE IF NOT EXISTS zuordnung_regel_lauf (
    regel_id integer NOT NULL REFERENCES zuordnung_regel ON DELETE CASCADE,
    quelle   text NOT NULL,              -- brief:412 oder mail:88
    zeit     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (regel_id, quelle)
);
"""
TARGETS = ("vorgang", "vertrag")
STREAK = 3   # so viele Schreiben desselben Absenders am selben Ziel, dann fragt die App


@tabellen.once("zuordnung_regel", "zuordnung_regel_lauf")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def sender_of(conn: psycopg.Connection, address: str) -> tuple[str, str]:
    """(Schluessel, Anzeigename) des Absenders eines Briefs, einer Mail oder einer Karte zu einem davon. Leer, wenn es keinen gibt."""
    kind, ref = adressen.parse(address)
    if kind == "aufgabe":
        row = conn.execute("SELECT paperless_id, eintrag_id FROM aufgabe WHERE id = %s", (ref,)).fetchone()
        if not row or not (row[0] or row[1]):
            return "", ""
        kind, ref = ("brief", row[0]) if row[0] else ("mail", row[1])
    if kind == "brief":
        row = conn.execute("SELECT absender FROM dokument WHERE paperless_id = %s", (ref,)).fetchone()
        name, mail = (row[0] or "") if row else "", ""
    elif kind in ("mail", "eintrag"):
        row = conn.execute("SELECT absender, absender_adresse FROM eintrag WHERE id = %s", (ref,)).fetchone()
        name, mail = (row[0] or "", row[1] or "") if row else ("", "")
    else:
        return "", ""
    key = schlagworte.sender_key(name, mail)
    return key, (name or mail or key).strip()


def _sources(conn: psycopg.Connection, key: str) -> list[tuple[str, int | None]]:
    """Alle Briefe und Mails dieses Absenders als (Adresse, Karte), neueste zuerst."""
    found = []
    for doc_id, sender, task_id in conn.execute(
            "SELECT d.paperless_id, d.absender, a.id FROM dokument d LEFT JOIN aufgabe a ON a.paperless_id = d.paperless_id "
            "WHERE lower(coalesce(d.absender, '')) <> '' ORDER BY d.datum DESC NULLS LAST").fetchall():
        if schlagworte.sender_key(sender, "") == key:
            found.append((adressen.make("brief", doc_id), task_id))
    for entry_id, kind, sender, mail, task_id in conn.execute(
            "SELECT e.id, e.art, e.absender, e.absender_adresse, a.id FROM eintrag e LEFT JOIN aufgabe a ON a.eintrag_id = e.id "
            "ORDER BY e.empfangen DESC NULLS LAST").fetchall():
        if schlagworte.sender_key(sender, mail) == key:
            found.append((adressen.make("mail" if kind == "mail" else "eintrag", entry_id), task_id))
    return found


def attached(conn: psycopg.Connection, source: str, task_id: int | None, target: str) -> bool:
    """Ob ein Brief oder eine Mail schon am Ziel haengt (als Karte im Vorgang, als Unterlage des Vertrags, als Verknuepfung)."""
    kind, ref = adressen.parse(target)
    if conn.execute("SELECT 1 FROM verknuepfung WHERE von = %s AND zu = %s", (source, target)).fetchone():
        return True
    if kind == "vorgang":
        return bool(task_id) and bool(conn.execute("SELECT 1 FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id = %s", (ref, task_id)).fetchone())
    paper_kind, paper_ref = adressen.parse(source)
    paper = ("dokument" if paper_kind == "brief" else "eintrag", paper_ref)
    return bool(conn.execute("SELECT 1 FROM vertrag_beobachtung WHERE art = %s AND ref = %s AND vertrag_id = %s", (*paper, ref)).fetchone())


def question_after(conn: psycopg.Connection, source: str, target: str) -> dict[str, Any] | None:
    """Nach einer Zuordnung: Haengen jetzt mindestens drei Schreiben dieses Absenders am Ziel und gibt es dazu noch keine
    Regel (und kein "nicht fragen"), kommt die Frage zurueck. Sonst None."""
    to_kind, _ = adressen.parse(target)
    if to_kind not in TARGETS:
        return None
    key, name = sender_of(conn, source)
    if not key:
        return None
    if conn.execute("SELECT 1 FROM zuordnung_regel WHERE absender = %s AND ziel = %s", (key, target)).fetchone():
        return None
    sources = _sources(conn, key)
    there = sum(1 for address, task_id in sources if attached(conn, address, task_id, target))
    if there < STREAK:
        return None
    goal = adressen.describe(conn, target)
    if goal is None:
        return None
    missing = sum(1 for address, task_id in sources if not attached(conn, address, task_id, target))
    kind_name = "dem Vorgang" if to_kind == "vorgang" else "dem Vertrag"
    return {"art": "zuordnung", "absender": key, "name": name, "ziel": target, "ziel_titel": goal["titel"], "ziel_art": to_kind,
            "anzahl": there, "uebrige": missing,
            "text": f"Du hast {there} Schreiben von {name} {kind_name} „{goal['titel']}“ zugeordnet. Sollen neue Schreiben von {name} künftig von selbst dorthin?"}


def put(conn: psycopg.Connection, key: str, name: str, target: str, rule: str) -> int | None:
    """Legt eine Regel an (rule "aktiv"), merkt sich "nicht fragen" oder hebt sie auf ("aufheben"). Gibt die Nummer der Regel zurueck."""
    if adressen.parse(target)[0] not in TARGETS:
        raise ValueError("Eine Zuordnungsregel führt zu einem Vorgang oder einem Vertrag.")
    if not key.strip():
        raise ValueError("Der Absender fehlt.")
    if rule == "aufheben":
        conn.execute("DELETE FROM zuordnung_regel WHERE absender = %s AND ziel = %s", (key, target))
        conn.commit()
        return None
    if rule not in ("aktiv", "nicht_fragen"):
        raise ValueError(f"Unbekannte Regel: {rule}")
    if adressen.describe(conn, target) is None:
        raise LookupError(f"{target} gibt es nicht.")
    row = conn.execute("INSERT INTO zuordnung_regel (absender, name, ziel, stand) VALUES (%s, %s, %s, %s) "
                       "ON CONFLICT (absender, ziel) DO UPDATE SET stand = EXCLUDED.stand, name = EXCLUDED.name, erstellt = now() RETURNING id",
                       (key.strip()[:300], name.strip()[:200], target, rule)).fetchone()
    conn.commit()
    return row[0]


def due(conn: psycopg.Connection, rule_id: int | None = None, include_old: bool = False) -> list[tuple[int, str, str]]:
    """Was eine Regel noch zuordnen muss, als (Regel, Quelle, Ziel). Ohne include_old nur Schreiben, die nach der Regel
    eingetroffen sind; was du von Hand wieder geloest hast, bleibt geloest (steht im Protokoll)."""
    rules = conn.execute("SELECT id, absender, ziel, erstellt FROM zuordnung_regel WHERE stand = 'aktiv'" + (" AND id = %s" if rule_id else ""),
                         (rule_id,) if rule_id else ()).fetchall()
    out = []
    for number, key, target, since in rules:
        if adressen.describe(conn, target) is None:
            continue
        done = {row[0] for row in conn.execute("SELECT quelle FROM zuordnung_regel_lauf WHERE regel_id = %s", (number,))}
        for address, task_id in _sources(conn, key):
            if address in done or attached(conn, address, task_id, target):
                continue
            if not include_old:
                kind, ref = adressen.parse(address)
                arrived = conn.execute("SELECT coalesce((SELECT min(erstellt) FROM aufgabe WHERE paperless_id = %s), (SELECT aktualisiert FROM dokument WHERE paperless_id = %s))", (ref, ref)).fetchone() \
                    if kind == "brief" else conn.execute("SELECT erstellt FROM eintrag WHERE id = %s", (ref,)).fetchone()
                if not arrived or arrived[0] < since:
                    continue
            out.append((number, address, target))
    return out


def note(conn: psycopg.Connection, rule_id: int, source: str) -> None:
    conn.execute("INSERT INTO zuordnung_regel_lauf (regel_id, quelle) VALUES (%s, %s) ON CONFLICT DO NOTHING", (rule_id, source))
    conn.commit()


def all_rules(conn: psycopg.Connection) -> list[dict[str, Any]]:
    out = []
    for number, key, name, target, rule, since in conn.execute(
            "SELECT id, absender, name, ziel, stand, erstellt FROM zuordnung_regel ORDER BY lower(name), id").fetchall():
        goal = adressen.describe(conn, target)
        count = conn.execute("SELECT count(*) FROM zuordnung_regel_lauf WHERE regel_id = %s", (number,)).fetchone()[0]
        out.append({"id": number, "absender": key, "name": name or key, "ziel": target, "ziel_titel": goal["titel"] if goal else "(gibt es nicht mehr)",
                    "ziel_art": adressen.parse(target)[0], "regel": rule, "seit": since.date().isoformat(), "zugeordnet": count})
    return out
