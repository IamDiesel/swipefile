"""Regeln aus deinen Entscheidungen: Die App fragt einmal und merkt sich die Antwort.

Wischst du dreimal hintereinander Karten desselben Absenders nach links, fragt die App, ob sie
dessen Schreiben kuenftig ohne Karte ablegen soll. Holst du abgelegte Schreiben eines Absenders
dreimal als Karte zurueck, fragt sie umgekehrt. Eine Regel entsteht nur durch deine Antwort, steht
in den Einstellungen und laesst sich dort loeschen. Das braucht keine KI.

Eine Regel "ablegen" gilt nicht, wenn im Betreff ein Warnwort steht (Mahnung, fehlgeschlagen,
gesperrt ...): Dann liest die KI das Schreiben wie sonst auch.
"""

from __future__ import annotations

from typing import Any

import psycopg

from . import schlagworte
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS karten_regel (
    absender       text PRIMARY KEY,
    name           text NOT NULL DEFAULT '',
    regel          text NOT NULL,
    zurueckgeholt  integer NOT NULL DEFAULT 0,
    erstellt       timestamptz NOT NULL DEFAULT now()
);
"""
FILE, CARD, QUIET, COUNT = "ablegen", "karte", "nicht_fragen", "zaehlt"
# ablegen: ohne Karte ablegen | karte: immer als Karte zeigen | nicht_fragen: du willst dazu
# keine Frage mehr | zaehlt: noch keine Regel, nur der Zaehler fuers Zurueckholen
RULES = (FILE, CARD, QUIET)
STREAK = 3
RULE_REASON = "Regel von dir: Schreiben von {name} werden ohne Karte abgelegt."


@tabellen.once("karten_regel")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def rule_for(conn: psycopg.Connection, sender: str | None, address: str | None = None) -> str:
    """Die Regel fuer diesen Absender: "ablegen", "karte" oder leer."""
    key = schlagworte.sender_key(sender, address)
    if not key:
        return ""
    try:
        row = conn.execute("SELECT regel FROM karten_regel WHERE absender = %s", (key,)).fetchone()
    except psycopg.errors.UndefinedTable:
        conn.rollback()
        return ""
    return row[0] if row and row[0] in (FILE, CARD) else ""


def files_unseen(conn: psycopg.Connection, title: str | None, sender: str | None, address: str | None = None) -> bool:
    """Ob ein neues Schreiben nach deiner Regel ohne Karte abgelegt wird."""
    return rule_for(conn, sender, address) == FILE and not schlagworte.ALERT_WORDS.search(str(title or ""))


def _state(conn: psycopg.Connection, key: str) -> tuple[str, int]:
    row = conn.execute("SELECT regel, zurueckgeholt FROM karten_regel WHERE absender = %s", (key,)).fetchone()
    return (row[0], row[1]) if row else ("", 0)


RECENT = """
SELECT a.status, coalesce(d.absender, e.absender, ''), coalesce(e.absender_adresse, '')
FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id
WHERE a.entschieden IS NOT NULL AND (a.paperless_id IS NOT NULL OR a.eintrag_id IS NOT NULL)
ORDER BY a.entschieden DESC LIMIT 300
"""


def after_left_swipe(conn: psycopg.Connection, task_id: int) -> dict[str, Any] | None:
    """Nach "Nur ablegen": Waren die letzten drei entschiedenen Karten dieses Absenders alle so,
    und gibt es noch keine Regel, kommt die Frage zurueck, die die Oberflaeche stellt."""
    sender, address = schlagworte._sender_of(conn, task_id)
    key = schlagworte.sender_key(sender, address)
    if not key or _state(conn, key)[0] in RULES:
        return None
    mine = [status for status, name, mail in conn.execute(RECENT).fetchall()
            if schlagworte.sender_key(name, mail) == key][:STREAK]
    if len(mine) < STREAK or any(status != "verworfen" for status in mine):
        return None
    return {"absender": key, "name": sender or key, "regel": FILE,
            "text": f"Du hast {STREAK} Karten von {sender or key} hintereinander nur abgelegt. "
                    "Sollen Schreiben von diesem Absender künftig ohne Karte abgelegt werden?"}


def after_fetch_back(conn: psycopg.Connection, task_id: int, unseen: bool) -> dict[str, Any] | None:
    """Nach "Doch als Karte". Gilt fuer den Absender eine Ablege-Regel, kommt sofort die Frage, ob
    sie weg soll. Sonst zaehlt es, wenn das Schreiben ohne KI abgelegt worden war (`unseen`); beim
    dritten Mal kommt die Frage, ob dieser Absender immer eine Karte bekommen soll."""
    sender, address = schlagworte._sender_of(conn, task_id)
    key = schlagworte.sender_key(sender, address)
    if not key:
        return None
    rule, count = _state(conn, key)
    if rule == FILE:
        return {"absender": key, "name": sender or key, "regel": "aufheben",
                "text": f"Für {sender or key} gilt deine Regel „ohne Karte ablegen“. Soll sie weg?"}
    if rule in (CARD, QUIET) or not unseen:
        return None
    conn.execute("INSERT INTO karten_regel (absender, name, regel, zurueckgeholt) VALUES (%s, %s, %s, 1) "
                 "ON CONFLICT (absender) DO UPDATE SET zurueckgeholt = karten_regel.zurueckgeholt + 1", (key, sender or key, COUNT))
    conn.commit()
    if count + 1 < STREAK:
        return None
    return {"absender": key, "name": sender or key, "regel": CARD,
            "text": f"Du hast {count + 1} abgelegte Schreiben von {sender or key} als Karte zurückgeholt. "
                    "Sollen Schreiben von diesem Absender künftig immer als Karte kommen?"}


def put(conn: psycopg.Connection, key: str, name: str, rule: str) -> None:
    """Haelt deine Antwort fest. "aufheben" loescht die Regel."""
    key = (key or "").strip()[:200]
    if not key:
        raise ValueError("Der Absender fehlt.")
    if rule == "aufheben":
        conn.execute("DELETE FROM karten_regel WHERE absender = %s", (key,))
    elif rule in RULES:
        conn.execute("INSERT INTO karten_regel (absender, name, regel) VALUES (%s, %s, %s) "
                     "ON CONFLICT (absender) DO UPDATE SET regel = EXCLUDED.regel, name = EXCLUDED.name, zurueckgeholt = 0, erstellt = now()",
                     (key, (name or key).strip()[:200], rule))
    else:
        raise ValueError("Diese Regel gibt es nicht.")
    conn.commit()


def all_rules(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Deine Regeln fuer die Einstellungen, die neuesten zuerst."""
    return [{"absender": key, "name": name, "regel": rule, "seit": created.date().isoformat()}
            for key, name, rule, created in conn.execute(
                "SELECT absender, name, regel, erstellt FROM karten_regel WHERE regel = ANY(%s) ORDER BY erstellt DESC", (list(RULES),))]
