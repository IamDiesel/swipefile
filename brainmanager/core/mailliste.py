"""Alle gespeicherten E-Mails als Liste: blaettern und filtern, ohne erst suchen zu muessen.

Jede Mail steht hier, egal was aus ihr wurde: Karte im Eingang, To-do, abgelegt, erledigt oder nur im
Archiv. Die Liste zeigt, was lokal gespeichert ist; im Postfach wird nichts gelesen oder geaendert.
"""

from __future__ import annotations

from typing import Any

import psycopg

from . import adressen
from .zeit import local_zone, to_local

# Was aus einer Mail geworden ist, abgeleitet vom Stand ihrer Karte
STATES = {"eingang": "Im Eingang", "todo": "To-do", "erledigt": "Erledigt", "abgelegt": "Abgelegt", "archiv": "Nur im Archiv"}
STATE_SQL = {"eingang": "a.status IN ('offen', 'spaeter')", "todo": "a.status = 'angenommen'", "erledigt": "a.status = 'erledigt'",
             "abgelegt": "a.status IN ('abgelegt', 'verworfen')", "archiv": "a.id IS NULL"}
KINDS = {"persoenlich": "coalesce(e.meta->>'massenmail', 'nein') <> 'ja'", "massenmail": "coalesce(e.meta->>'massenmail', 'nein') = 'ja'",
         "anhang": "coalesce(e.meta->>'anhaenge', '') <> ''"}

LIST_SQL = """
SELECT e.id, e.titel, e.absender, e.absender_adresse, e.empfangen, coalesce(e.meta->>'konto', ''),
       coalesce(e.meta->>'anhaenge', ''), coalesce(e.meta->>'massenmail', 'nein') = 'ja', a.id, a.status, a.titel,
       coalesce(a.schlagworte, '{{}}'),
       ARRAY(SELECT v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id WHERE x.aufgabe_id = a.id ORDER BY v.name),
       left(regexp_replace(e.text, '\\s+', ' ', 'g'), 180), count(*) OVER ()
FROM eintrag e LEFT JOIN aufgabe a ON a.eintrag_id = e.id
WHERE {where} ORDER BY e.empfangen DESC NULLS LAST, e.id DESC LIMIT %s OFFSET %s
"""


def _state(status: str | None) -> str:
    if status is None:
        return "archiv"
    return {"offen": "eingang", "spaeter": "eingang", "angenommen": "todo", "erledigt": "erledigt"}.get(status, "abgelegt")


def listing(conn: psycopg.Connection, *, words: tuple[str, ...] = (), days: int | None = None, account: str = "",
            state: str = "", kind: str = "", tag: str = "", offset: int = 0, limit: int = 50) -> dict[str, Any]:
    """Die Mails zu den Filtern, neueste zuerst, dazu ihre Gesamtzahl. Unbekannte Filterwerte gelten als nicht gesetzt."""
    where, params = ["e.art = 'mail'"], []
    for word in words:
        where.append("(e.titel || ' ' || e.absender || ' ' || e.absender_adresse || ' ' || e.text) ILIKE %s")
        params.append(f"%{word}%")
    if days is not None:
        where.append("e.empfangen >= now() - make_interval(days => %s)")
        params.append(max(1, days))
    if account:
        where.append("coalesce(e.meta->>'konto', '') = %s")
        params.append(account)
    if state in STATE_SQL:
        where.append(STATE_SQL[state])
    if kind in KINDS:
        where.append(KINDS[kind])
    if tag:
        where.append("EXISTS (SELECT 1 FROM unnest(a.schlagworte) AS t WHERE lower(t) = lower(%s))")
        params.append(tag)
    rows = conn.execute(LIST_SQL.format(where=" AND ".join(where)), (*params, max(1, min(limit, 200)), max(0, offset))).fetchall()
    mails = [{"id": r[0], "adresse": adressen.make("mail", r[0]), "titel": r[1] or "(ohne Betreff)", "absender": r[2] or r[3],
              "absender_adresse": r[3], "empfangen": to_local(r[4]) if r[4] else None, "konto": r[5],
              "anhaenge": [name.strip() for name in r[6].split(",") if name.strip()], "massenmail": r[7],
              "aufgabe_id": r[8], "stand": _state(r[9]), "stand_name": STATES[_state(r[9])],
              "aufgabe_titel": r[10] if _state(r[9]) in ("eingang", "todo") else "", "schlagworte": list(r[11]),
              "vorgaenge": list(r[12]), "auszug": r[13] or ""} for r in rows]
    notes = adressen.comment_counts(conn, [mail["adresse"] for mail in mails])
    for mail in mails:
        mail["kommentare"] = notes.get(mail["adresse"], 0)
    return {"mails": mails, "gesamt": rows[0][14] if rows else 0}


def overview(conn: psycopg.Connection) -> dict[str, Any]:
    """Womit sich filtern laesst: die Postfaecher und wie viele Mails je Stand gespeichert sind."""
    accounts = [{"name": r[0], "anzahl": r[1]} for r in conn.execute(
        "SELECT coalesce(meta->>'konto', ''), count(*) FROM eintrag WHERE art = 'mail' GROUP BY 1 ORDER BY 2 DESC") if r[0]]
    counts = {key: 0 for key in STATES}
    for status, number in conn.execute("SELECT a.status, count(*) FROM eintrag e LEFT JOIN aufgabe a ON a.eintrag_id = e.id "
                                       "WHERE e.art = 'mail' GROUP BY 1"):
        counts[_state(status)] += number
    return {"konten": accounts, "staende": [{"wert": key, "name": STATES[key], "anzahl": counts[key]} for key in STATES],
            "gesamt": sum(counts.values()), "zeitzone": str(local_zone())}
