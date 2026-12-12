"""Termine als lokales Abbild des Kalenders.

Der Kalender wird nicht bei jeder Ansicht befragt: Ein Abgleich holt die Termine eines Zeitraums, legt sie lokal ab
und nimmt heraus, was es im Kalender nicht mehr gibt. Die Ansichten (Tag, Woche, Monat, Startseite) lesen nur noch
lokal. Aendert sich ein Termin im Kalender, bringt der naechste Abgleich die lokale Kopie auf denselben Stand.
Aendert du einen Termin in BrainManager, geht die Aenderung erst an den Kalender und steht danach lokal.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import psycopg

from . import adressen

CHANGE_SETTING = "kalender.aendern"   # Schalter: vorhandene Termine im Kalender aendern (wirkt nach aussen, deshalb zunaechst aus)
BACK_DAYS, AHEAD_DAYS = 60, 400    # so weit zurueck (mindestens, siehe window) und voraus reicht der Abgleich
MAX_AGE = timedelta(minutes=10)    # aelter als das: Im Hintergrund wird neu abgeglichen
COLUMNS = ("id, titel, beginn, ende, ganztaegig, ort, beschreibung, kalender, kalender_id, uid, href, etag, serie, stand")


def window(today: date | None = None) -> tuple[date, date]:
    """Der abgeglichene Zeitraum: 60 Tage zurueck, mindestens aber bis zum 1. Januar (die Jahresansicht zeigt das
    laufende Jahr ganz), und 400 Tage voraus."""
    today = today or date.today()
    return min(today - timedelta(days=BACK_DAYS), date(today.year, 1, 1)), today + timedelta(days=AHEAD_DAYS)


def _row(row: tuple) -> dict[str, Any]:
    keys = ("id", "titel", "beginn", "ende", "ganztaegig", "ort", "beschreibung", "kalender", "kalender_id", "uid", "href", "etag", "serie", "stand")
    event = dict(zip(keys, row))
    event["adresse"] = adressen.make("termin", event["id"])
    return event


def public(event: dict[str, Any]) -> dict[str, Any]:
    """Was die Oberflaeche von einem Termin bekommt: ohne die technischen Felder des Kalenders."""
    return {key: event[key] for key in ("adresse", "titel", "beginn", "ende", "ganztaegig", "ort", "beschreibung", "kalender", "kalender_id", "serie", "stand")} \
        | {"id": event["id"], "aenderbar": bool(event["kalender_id"]) and not event["serie"] and event["stand"] == "aktiv"}


def between(conn: psycopg.Connection, start: str, end: str) -> list[dict[str, Any]]:
    """Die Termine, die zwischen start (einschliesslich) und end (ausschliesslich) liegen oder hineinragen, frueheste zuerst."""
    rows = conn.execute(f"SELECT {COLUMNS} FROM termin WHERE left(beginn, 10) < %s AND left(CASE WHEN ende = '' THEN beginn ELSE ende END, 10) >= %s "
                        "AND stand = 'aktiv' ORDER BY beginn, id", (end, start)).fetchall()
    return [_row(row) for row in rows]


def get(conn: psycopg.Connection, event_id: int) -> dict[str, Any]:
    row = conn.execute(f"SELECT {COLUMNS} FROM termin WHERE id = %s", (event_id,)).fetchone()
    if not row:
        raise LookupError(f"Termin {event_id} nicht gefunden")
    return _row(row)


def reconcile(conn: psycopg.Connection, reached: list[str], start: str, end: str, synced: datetime, complete: bool) -> int:
    """Nimmt heraus, was im abgeglichenen Zeitraum liegt, zu einem erreichten Kalender gehoert und diesmal nicht kam:
    Den Termin gibt es im Kalender nicht mehr. Haengen Kommentare oder Zuordnungen daran, bleibt er als "entfallen"
    stehen, damit nichts davon verloren geht. complete: Alle Kalender waren erreichbar; dann gilt das auch fuer alte
    Eintraege, bei denen noch kein Kalender vermerkt ist. Gibt die Zahl der herausgenommenen Termine zurueck."""
    owners = list(reached) + ([""] if complete else [])
    gone = [row[0] for row in conn.execute(
        "SELECT id FROM termin WHERE kalender_id = ANY(%s) AND stand = 'aktiv' AND left(beginn, 10) >= %s AND left(beginn, 10) < %s "
        "AND (abgeglichen IS NULL OR abgeglichen < %s)", (owners, start, end, synced)).fetchall()]
    for event_id in gone:
        address = adressen.make("termin", event_id)
        used = conn.execute("SELECT EXISTS (SELECT 1 FROM verknuepfung WHERE von = %s OR zu = %s) OR EXISTS (SELECT 1 FROM kommentar WHERE adresse = %s)",
                            (address, address, address)).fetchone()[0]
        if used:
            conn.execute("UPDATE termin SET stand = 'entfallen' WHERE id = %s", (event_id,))
        else:
            conn.execute("DELETE FROM termin WHERE id = %s", (event_id,))
    conn.commit()
    return len(gone)


def note_sync(conn: psycopg.Connection, calendar_id: str, name: str, when: datetime, error: str = "") -> None:
    """Haelt je Kalender fest, wann er zuletzt abgeglichen wurde. Bei einem Fehler bleibt der letzte gute Zeitpunkt."""
    conn.execute("INSERT INTO kalender_abgleich (kalender_id, name, zeit, fehler) VALUES (%s, %s, %s, %s) ON CONFLICT (kalender_id) DO UPDATE SET "
                 "name = EXCLUDED.name, fehler = EXCLUDED.fehler, zeit = CASE WHEN EXCLUDED.fehler = '' THEN EXCLUDED.zeit ELSE kalender_abgleich.zeit END",
                 (calendar_id[:200], name[:120], None if error else when, error[:500]))
    conn.commit()


def forget_calendars(conn: psycopg.Connection, known: list[str]) -> None:
    """Kalender, die nicht mehr eingerichtet sind: Ihr Abgleich-Vermerk verschwindet, ihre Termine auch (bis auf kommentierte und zugeordnete)."""
    for (calendar_id,) in conn.execute("SELECT kalender_id FROM kalender_abgleich WHERE NOT (kalender_id = ANY(%s)) UNION "
                                       "SELECT DISTINCT kalender_id FROM termin WHERE kalender_id <> '' AND NOT (kalender_id = ANY(%s))", (known, known)).fetchall():
        reconcile(conn, [calendar_id], "0000-00-00", "9999-99-99", datetime.max, False)
        conn.execute("DELETE FROM kalender_abgleich WHERE kalender_id = %s", (calendar_id,))
    conn.commit()


def state(conn: psycopg.Connection, known: list[str]) -> dict[str, Any]:
    """Wie aktuell die lokalen Termine sind: der aelteste letzte Abgleich ueber alle Kalender und offene Fehler."""
    rows = conn.execute("SELECT kalender_id, name, zeit, fehler FROM kalender_abgleich WHERE kalender_id = ANY(%s)", (known,)).fetchall()
    seen = {row[0]: row for row in rows}
    times = [seen[calendar_id][2] for calendar_id in known if calendar_id in seen and seen[calendar_id][2]]
    never = [calendar_id for calendar_id in known if calendar_id not in seen or not seen[calendar_id][2]]
    oldest = min(times) if times and not never else None
    return {"abgeglichen": oldest.isoformat() if oldest else None, "nie": bool(known) and bool(never),
            "veraltet": bool(known) and (oldest is None or datetime.now(oldest.tzinfo) - oldest > MAX_AGE),
            "fehler": [f"{row[1] or row[0]}: {row[3]}" for row in rows if row[3]]}


def deadlines(conn: psycopg.Connection, start: str, end: str, today: date | None = None) -> list[dict[str, Any]]:
    """Fristen zwischen start (einschliesslich) und end (ausschliesslich), frueheste zuerst:
      aufgabe  was an offenen Karten und To-dos faellig ist
      brief    die Frist, die die KI in einem Brief gelesen hat, den du nur abgelegt hast (ohne offene Aufgabe);
               solche Fristen hakst du ab, dann verschwinden sie
      geplant  To-dos, die du fuer einen Tag geplant hast (kein Faelligkeitstag, aber ein Tag zum Erledigen)
      vertrag  bis wann laufende Vertraege gekuendigt sein muessen
    Fristen stehen nicht im Kalender des Anbieters; sie kommen aus BrainManager selbst."""
    from . import vertraege
    found = []
    for doc_id, title, due, sender, task_id, status in conn.execute(
            "SELECT d.paperless_id, d.titel, d.frist, coalesce(d.absender, ''), a.id, a.status FROM dokument d "
            "LEFT JOIN aufgabe a ON a.paperless_id = d.paperless_id "
            "WHERE d.frist >= %s AND d.frist < %s AND (a.id IS NULL OR a.status IN ('abgelegt', 'verworfen')) "
            "AND NOT EXISTS (SELECT 1 FROM frist_erledigt x WHERE x.adresse = 'brief:' || d.paperless_id AND x.tag = d.frist) "
            "ORDER BY d.frist, d.paperless_id", (start, end)).fetchall():
        found.append({"id": f"brief:{doc_id}", "art": "brief", "titel": title, "tag": due.isoformat(), "aufgabe_id": task_id, "status": status or "",
                      "info": "Frist aus einem abgelegten Brief" + (f" von {sender}" if sender else ""), "adresse": adressen.make("brief", doc_id)})
    for task_id, title, planned in conn.execute(
            "SELECT id, titel, geplant FROM aufgabe WHERE geplant >= %s AND geplant < %s AND status = 'angenommen' "
            "AND (faellig IS NULL OR faellig <> geplant) ORDER BY geplant, id", (start, end)).fetchall():
        found.append({"id": f"geplant:{task_id}", "art": "geplant", "titel": title, "tag": planned.isoformat(), "aufgabe_id": task_id, "status": "angenommen",
                      "info": "Für diesen Tag geplant", "adresse": adressen.make("aufgabe", task_id)})
    for task_id, title, status, due, doc_id, entry_id, kind in conn.execute(
            "SELECT a.id, a.titel, a.status, a.faellig, a.paperless_id, a.eintrag_id, coalesce(e.art, 'mail') FROM aufgabe a "
            "LEFT JOIN eintrag e ON e.id = a.eintrag_id WHERE a.faellig >= %s AND a.faellig < %s AND a.status IN ('offen', 'spaeter', 'angenommen') "
            "ORDER BY a.faellig, a.id", (start, end)).fetchall():
        found.append({"id": f"aufgabe:{task_id}", "art": "aufgabe", "titel": title, "tag": due.isoformat(), "aufgabe_id": task_id, "status": status,
                      "info": "To-do" if status == "angenommen" else "Karte im Eingang",
                      "adresse": adressen.of_task({"id": task_id, "dokument_id": doc_id, "eintrag_id": entry_id, "quelle": kind})})
    for contract in vertraege.list_contracts(conn, today):
        day = contract.get("kuendigen_bis")
        if contract["status"] == "aktiv" and day and start <= day < end:
            found.append({"id": f"vertrag:{contract['id']}", "art": "vertrag", "titel": contract["name"], "tag": day, "aufgabe_id": None, "status": "aktiv",
                          "info": "Kündigungsfrist" + (f", läuft bis {date.fromisoformat(contract['endet_am']):%d.%m.%Y}" if contract.get("endet_am") else ""),
                          "adresse": adressen.make("vertrag", contract["id"])})
    return sorted(found, key=lambda item: (item["tag"], item["titel"].lower()))


def settle_deadline(conn: psycopg.Connection, address: str, day: str, undo: bool = False) -> None:
    """Hakt die Frist eines abgelegten Briefs ab (oder nimmt das zurueck). Nur Briefe: Aufgaben erledigst du als Aufgabe."""
    kind, ref = adressen.parse(address)
    if kind != "brief":
        raise ValueError("Abhaken lässt sich hier nur die Frist eines abgelegten Briefs.")
    stamp = date.fromisoformat(day)
    if undo:
        conn.execute("DELETE FROM frist_erledigt WHERE adresse = %s AND tag = %s", (adressen.make(kind, ref), stamp))
    else:
        if not conn.execute("SELECT 1 FROM dokument WHERE paperless_id = %s AND frist = %s", (ref, stamp)).fetchone():
            raise LookupError("Diese Frist gibt es nicht (mehr).")
        conn.execute("INSERT INTO frist_erledigt (adresse, tag) VALUES (%s, %s) ON CONFLICT DO NOTHING", (adressen.make(kind, ref), stamp))
    conn.commit()


def apply_change(conn: psycopg.Connection, event_id: int, changes: dict[str, Any], etag: str) -> dict[str, Any]:
    """Uebernimmt eine Aenderung, die der Kalender angenommen hat, in die lokale Kopie."""
    current = get(conn, event_id)
    key = adressen.event_key({"uid": current["uid"], "beginn": changes["beginn"], "titel": changes["titel"]})
    conn.execute("UPDATE termin SET schluessel = %s, titel = %s, beginn = %s, ende = %s, ganztaegig = %s, ort = %s, beschreibung = %s, etag = %s, gesehen = now(), "
                 "abgeglichen = now() WHERE id = %s",
                 (key, changes["titel"][:300], changes["beginn"], changes["ende"], changes["ganztaegig"], changes["ort"][:300], changes["beschreibung"][:4000],
                  etag[:300], event_id))
    conn.commit()
    return get(conn, event_id)


def forget(conn: psycopg.Connection, event_id: int) -> str:
    """Nimmt einen geloeschten Termin aus der lokalen Kopie. Haengen Kommentare oder Zuordnungen daran, bleibt er als
    "entfallen" stehen. Gibt "geloescht" oder "entfallen" zurueck."""
    address = adressen.make("termin", event_id)
    used = conn.execute("SELECT EXISTS (SELECT 1 FROM verknuepfung WHERE von = %s OR zu = %s) OR EXISTS (SELECT 1 FROM kommentar WHERE adresse = %s)",
                        (address, address, address)).fetchone()[0]
    if used:
        conn.execute("UPDATE termin SET stand = 'entfallen' WHERE id = %s", (event_id,))
    else:
        conn.execute("DELETE FROM termin WHERE id = %s", (event_id,))
    conn.commit()
    return "entfallen" if used else "geloescht"


REPEAT_NAMES = {"": "", "taeglich": "täglich", "woechentlich": "wöchentlich", "monatlich": "monatlich", "jaehrlich": "jährlich"}


def clean_new(body: dict[str, Any]) -> dict[str, Any]:
    """Wie clean_change, dazu Wiederholung (taeglich, woechentlich, monatlich, jaehrlich) und ihr letzter Tag."""
    out = clean_change(body)
    repeat = str(body.get("wiederholung") or "")
    if repeat not in REPEAT_NAMES:
        raise ValueError("Unbekannte Wiederholung.")
    until = str(body.get("bis") or "").strip()[:10]
    if until:
        try:
            if date.fromisoformat(until) < date.fromisoformat(out["beginn"][:10]):
                raise ValueError("Die Wiederholung endet vor dem ersten Termin.")
        except ValueError as exc:
            if "endet" in str(exc):
                raise
            raise ValueError("Das Ende der Wiederholung ist kein gültiges Datum.") from exc
    return {**out, "wiederholung": repeat, "bis": until if repeat else ""}


def clean_change(body: dict[str, Any]) -> dict[str, Any]:
    """Prueft und vereinheitlicht eine Aenderung an einem Termin. Ganztaegig: beginn und ende sind Tage (ende einschliesslich).
    Mit Uhrzeit: JJJJ-MM-TTThh:mm in Ortszeit; ohne Ende dauert der Termin eine Stunde."""
    title = " ".join(str(body.get("titel") or "").split())
    if not title:
        raise ValueError("Der Titel fehlt.")
    all_day = bool(body.get("ganztaegig"))
    begin, end = str(body.get("beginn") or "").strip(), str(body.get("ende") or "").strip()
    try:
        if all_day:
            first = date.fromisoformat(begin[:10])
            last = date.fromisoformat(end[:10]) if end else first
            if last < first:
                raise ValueError("Das Ende liegt vor dem Beginn.")
            begin, end = first.isoformat(), last.isoformat()
        else:
            start = datetime.fromisoformat(begin[:16])
            stop = datetime.fromisoformat(end[:16]) if end else start + timedelta(hours=1)
            if stop <= start:
                raise ValueError("Das Ende muss nach dem Beginn liegen.")
            begin, end = start.isoformat(timespec="minutes"), stop.isoformat(timespec="minutes")
    except ValueError as exc:
        if "Ende" in str(exc):
            raise
        raise ValueError("Beginn oder Ende ist kein gültiges Datum.") from exc
    return {"titel": title[:300], "ganztaegig": all_day, "beginn": begin, "ende": end, "ort": " ".join(str(body.get("ort") or "").split())[:300],
            "beschreibung": str(body.get("beschreibung") or "").strip()[:4000]}
