"""Die Warteschlange der KI: Was du in einem Chatfenster abgibst, wird im Hintergrund nacheinander abgearbeitet.

Die lokale KI braucht je Antwort eine halbe Minute bis mehrere Minuten. Statt darauf zu warten, gibst du
ab und machst weiter; die Auftraege laufen einzeln nacheinander (die Grafikkarte schafft nur einen):

- Anweisung zu einer Karte ("schreib dem Absender eine Mail, dass ..."): Die Karte verlaesst den Stapel
  und kommt mit dem neuen Vorschlag zurueck.
- Frage zu einer Karte: Die Karte bleibt liegen, die Antwort steht danach in ihrem Gespraech.
- Nachricht im Gespraech "Frag die KI": Die Antwort erscheint dort, wo du gefragt hast.

Entschieden wird weiterhin nur von dir: Die KI antwortet und schlaegt vor, sie fuehrt nichts aus und
sendet nichts. Die Schlange liegt in der Datenbank und uebersteht einen Neustart. Frage, Verlauf und
Antwort eines Gespraechs liegen dort nur, bis die Seite die Antwort abgeholt hat, und danach noch
zehn Minuten, falls ein zweites Geraet dasselbe Gespraech offen hat.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

import psycopg

SCHEMA = """
CREATE TABLE IF NOT EXISTS ki_auftrag (
    id serial PRIMARY KEY,
    aufgabe_id integer NOT NULL REFERENCES aufgabe(id) ON DELETE CASCADE,
    art text NOT NULL DEFAULT 'aendern',
    auftrag jsonb NOT NULL DEFAULT '{}',
    status text NOT NULL DEFAULT 'wartet',
    meldung text NOT NULL DEFAULT '',
    kennung text NOT NULL DEFAULT '',
    angelegt timestamptz NOT NULL DEFAULT now(),
    begonnen timestamptz,
    beendet timestamptz
);
CREATE INDEX IF NOT EXISTS ki_auftrag_aufgabe ON ki_auftrag (aufgabe_id, id);
ALTER TABLE ki_auftrag ALTER COLUMN aufgabe_id DROP NOT NULL;
ALTER TABLE ki_auftrag ADD COLUMN IF NOT EXISTS ergebnis jsonb;
ALTER TABLE ki_auftrag ADD COLUMN IF NOT EXISTS abgeholt timestamptz;
"""

# aendern: die Karte nach deiner Anweisung neu schreiben; stapel: fuer eine angenommene Aufgabe eine neue
# Bearbeitung ausarbeiten; frage: Rueckfrage zu einer Karte; chat: Nachricht im Gespraech "Frag die KI"
KINDS = ("aendern", "stapel", "frage", "chat")
HOLDING = ("aendern", "stapel")   # solange so ein Auftrag offen ist, liegt die Karte nicht auf dem Stapel
KEEP_DAYS = 7                     # nicht abgeholte Gespraeche werden danach geleert
KEEP_MINUTES = 10                 # abgeholte nach dieser Zeit
# Wartet ein Auftrag laenger (der Rechner war aus, die Karte belegt), rechnet die KI ihn nicht mehr still nach: Er gilt als
# "veraltet", und du entscheidest, ob er noch beantwortet wird (Wunsch des Nutzers vom 10.12.2026; Anlass: eine Chatfrage
# vom Vortag lief direkt nach dem Start und lud dafuer das grosse Modell).
STALE_HOURS = 2
ACTIVE = ("wartet", "laeuft")
DONE = ("fertig", "fehler", "abgebrochen")
TEXT_CHARS = 1000


class Busy(Exception):
    """Zu dieser Karte liegt schon ein Auftrag in der Schlange."""


def add(conn: psycopg.Connection, task_id: int | None, kind: str, order: dict[str, Any]) -> dict[str, Any]:
    """Stellt einen Auftrag ans Ende der Schlange. Je Karte gibt es hoechstens einen offenen Auftrag;
    eine zweite Anweisung gibst du der Karte, wenn sie zurueck ist. Ein Gespraech (chat) haengt an
    keiner Karte und darf mehrere Nachrichten hintereinander in der Schlange haben."""
    if kind not in KINDS or (task_id is None) != (kind == "chat"):
        raise ValueError(f"Unbekannte Art: {kind}")
    if task_id is not None:
        # die Karte sperren: Zwei gleichzeitige Anweisungen zur selben Karte ergeben sonst zwei Auftraege
        if not conn.execute("SELECT 1 FROM aufgabe WHERE id = %s FOR UPDATE", (task_id,)).fetchone():
            raise LookupError(f"Aufgabe {task_id} nicht gefunden")
        if conn.execute("SELECT 1 FROM ki_auftrag WHERE aufgabe_id = %s AND status IN ('wartet', 'laeuft')",
                        (task_id,)).fetchone():
            conn.rollback()
            raise Busy("Zu dieser Karte arbeitet die KI schon.")
    clean = {**order, "text": str(order.get("text") or "").strip()[:6000 if kind == "chat" else TEXT_CHARS],
             "modell": str(order.get("modell") or ""), "aufwand": str(order.get("aufwand") or ""),
             "bilder": list(order.get("bilder") or [])}
    row = conn.execute(
        "INSERT INTO ki_auftrag (aufgabe_id, art, auftrag, kennung) VALUES (%s, %s, %s, %s) RETURNING id",
        (task_id, kind, json.dumps(clean, ensure_ascii=False), "auftrag-" + secrets.token_hex(8))).fetchone()
    ahead = conn.execute("SELECT count(*) FROM ki_auftrag WHERE status IN ('wartet', 'laeuft') AND id < %s",
                         (row[0],)).fetchone()[0]
    conn.commit()
    return {"id": row[0], "davor": ahead}


def active_tasks(conn: psycopg.Connection) -> set[int]:
    """Die Karten, die gerade bei der KI liegen. Sie stehen so lange nicht auf dem Stapel."""
    return {row[0] for row in conn.execute(
        "SELECT aufgabe_id FROM ki_auftrag WHERE status IN ('wartet', 'laeuft') AND art IN ('aendern', 'stapel')").fetchall()}


def expire(conn: psycopg.Connection) -> int:
    """Setzt Auftraege, die laenger als STALE_HOURS warten, auf "veraltet". Gibt zurueck, wie viele es waren."""
    done = conn.execute("UPDATE ki_auftrag SET status = 'veraltet' WHERE status = 'wartet' "
                        "AND angelegt < now() - make_interval(hours => %s)", (STALE_HOURS,)).rowcount
    conn.commit()
    return done


def stale(conn: psycopg.Connection, user: str) -> list[dict[str, Any]]:
    """Liegen gebliebene Auftraege, aeltester zuerst. Gespraeche anderer Nutzer ohne Inhalt."""
    out = []
    for row in conn.execute(f"SELECT {COLUMNS} {FROM} WHERE k.status = 'veraltet' ORDER BY k.id").fetchall():
        job = _job(row)
        if job["art"] == "chat" and job["nutzer"] != user:
            job.update(titel="Gespräch eines anderen Nutzers", text="")
        out.append({key: job[key] for key in ("id", "aufgabe_id", "art", "titel", "text", "angelegt")})
    return out


def resume(conn: psycopg.Connection, job_id: int) -> bool:
    """Ein liegen gebliebener Auftrag soll doch beantwortet werden: Er wartet wieder (in der Reihenfolge, in der du ihn
    gegeben hast). Liegt zur selben Karte inzwischen ein neuer Auftrag, geht das nicht."""
    done = conn.execute("UPDATE ki_auftrag k SET status = 'wartet', angelegt = now() WHERE id = %s AND status = 'veraltet' "
                        "AND NOT EXISTS (SELECT 1 FROM ki_auftrag o WHERE o.aufgabe_id = k.aufgabe_id AND o.status IN ('wartet', 'laeuft'))",
                        (job_id,)).rowcount
    conn.commit()
    return bool(done)


def take(conn: psycopg.Connection, prefer_model: str | None = None) -> dict[str, Any] | None:
    """Der naechste wartende Auftrag; er gilt ab jetzt als laufend. prefer_model: Auftraege fuer dieses Modell kommen
    zuerst, damit die Grafikkarte nicht nach jedem Auftrag das Modell wechselt (jeder Wechsel laedt mehrere GB neu).
    Vorgezogen wird nur, was unabhaengig ist: Wartet zur selben Karte oder aus demselben Gespraech ein frueherer
    Auftrag, bleibt die Reihenfolge."""
    expire(conn)
    order = "id"
    params: tuple = ()
    if prefer_model is not None:
        order = ("(coalesce(k.auftrag->>'modell', '') = %s AND NOT EXISTS (SELECT 1 FROM ki_auftrag f WHERE f.status = 'wartet' AND f.id < k.id "
                 "AND ((k.aufgabe_id IS NOT NULL AND f.aufgabe_id = k.aufgabe_id) OR (coalesce(k.kennung, '') <> '' AND f.kennung = k.kennung)))) DESC, id")
        params = (prefer_model,)
    row = conn.execute(
        "UPDATE ki_auftrag SET status = 'laeuft', begonnen = now() WHERE id = ("
        f"  SELECT id FROM ki_auftrag k WHERE status = 'wartet' ORDER BY {order} LIMIT 1 FOR UPDATE SKIP LOCKED) "
        "RETURNING id, aufgabe_id, art, auftrag, kennung", params).fetchone()
    conn.commit()
    if not row:
        return None
    return {"id": row[0], "aufgabe_id": row[1], "art": row[2], "auftrag": row[3] or {}, "kennung": row[4]}


def running(conn: psycopg.Connection, job_id: int) -> bool:
    """Laeuft der Auftrag noch, oder hast du ihn inzwischen abgebrochen?"""
    row = conn.execute("SELECT status FROM ki_auftrag WHERE id = %s", (job_id,)).fetchone()
    return bool(row and row[0] == "laeuft")


def finish(conn: psycopg.Connection, job_id: int, status: str, message: str = "",
           result: dict[str, Any] | None = None) -> bool:
    """Schliesst einen laufenden Auftrag ab. Angehaengte Bilder werden dabei verworfen. result: die
    Antwort einer Frage oder eines Gespraechs, bis die Seite sie abholt. Gibt False zurueck, wenn der
    Auftrag nicht mehr lief (abgebrochen); dann bleibt er, wie er ist."""
    if status not in DONE:
        raise ValueError(f"Unbekannter Abschluss: {status}")
    done = conn.execute(
        "UPDATE ki_auftrag SET status = %s, meldung = %s, beendet = now(), auftrag = auftrag - 'bilder', ergebnis = %s "
        "WHERE id = %s AND status = 'laeuft'",
        (status, message[:500], json.dumps(result, ensure_ascii=False) if result is not None else None, job_id)).rowcount
    conn.commit()
    return bool(done)


def cancel(conn: psycopg.Connection, job_id: int) -> dict[str, Any]:
    """Nimmt einen Auftrag aus der Schlange. Die Karte liegt danach unveraendert wieder auf dem Stapel.
    Lief er schon, steht in "kennung", worueber die laufende Anfrage an das Modell abzubrechen ist."""
    row = conn.execute(
        "UPDATE ki_auftrag AS neu SET status = 'abgebrochen', beendet = now(), abgeholt = now(), "
        "auftrag = jsonb_build_object('text', left(neu.auftrag->>'text', 80)) "
        "FROM ki_auftrag AS alt WHERE neu.id = %s AND alt.id = neu.id AND alt.status IN ('wartet', 'laeuft', 'veraltet') "
        "RETURNING neu.aufgabe_id, alt.status, neu.kennung", (job_id,)).fetchone()
    conn.commit()
    if not row:
        raise LookupError("Diesen Auftrag gibt es nicht mehr, oder er ist schon fertig.")
    return {"aufgabe_id": row[0], "kennung": row[2] if row[1] == "laeuft" else ""}


def recover(conn: psycopg.Connection) -> int:
    """Nach einem Neustart: Was mitten in der Arbeit unterbrochen wurde, wartet wieder. Gibt zurueck,
    wie viele Auftraege anstehen."""
    conn.execute("UPDATE ki_auftrag SET status = 'wartet', begonnen = NULL WHERE status = 'laeuft'")
    expire(conn)   # was schon zu lange wartet, rechnet die KI nach dem Start nicht still nach
    sweep(conn)   # Gespraeche, die nie abgeholt wurden, bleiben nicht ewig liegen
    count = conn.execute("SELECT count(*) FROM ki_auftrag WHERE status = 'wartet'").fetchone()[0]
    conn.commit()
    return count


def _job(row: tuple) -> dict[str, Any]:
    order = row[4] or {}
    return {"id": row[0], "aufgabe_id": row[1], "art": row[2], "status": row[3], "text": order.get("text", ""),
            "modell": order.get("modell", ""), "meldung": row[5], "kennung": row[6],
            "angelegt": row[7].isoformat() if row[7] else None, "beendet": row[8].isoformat() if row[8] else None,
            "titel": row[9], "ergebnis": row[10], "nutzer": order.get("nutzer", "")}


COLUMNS = ("k.id, k.aufgabe_id, k.art, k.status, k.auftrag - 'bilder' - 'verlauf', k.meldung, k.kennung, k.angelegt, k.beendet, "
           "coalesce(nullif(a.empfehlung->>'titel', ''), a.titel, left(k.auftrag->>'text', 80)), k.ergebnis")
FROM = "FROM ki_auftrag k LEFT JOIN aufgabe a ON a.id = k.aufgabe_id "


def waiting(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Die Schlange in ihrer Reihenfolge: zuerst der laufende Auftrag, dann die wartenden."""
    return [_job(row) for row in conn.execute(
        f"SELECT {COLUMNS} {FROM} WHERE k.status IN ('wartet', 'laeuft') ORDER BY k.id").fetchall()]


def last_finished(conn: psycopg.Connection) -> int:
    """Die Nummer des juengsten Auftrags, der fertig wurde oder scheiterte (0: noch keiner)."""
    return conn.execute("SELECT coalesce(max(id), 0) FROM ki_auftrag WHERE status IN ('fertig', 'fehler')").fetchone()[0]


def finished_after(conn: psycopg.Connection, job_id: int) -> list[dict[str, Any]]:
    """Was nach diesem Auftrag fertig wurde oder scheiterte, damit die offene Seite es einsortiert.
    Die Auftraege laufen einzeln und in ihrer Reihenfolge; die Nummer ist deshalb ein verlaesslicher
    Merker, anders als eine Uhrzeit."""
    return [_job(row) for row in conn.execute(
        f"SELECT {COLUMNS} {FROM} WHERE k.status IN ('fertig', 'fehler') AND k.id > %s ORDER BY k.id", (job_id,)).fetchall()]


def open_chats(conn: psycopg.Connection, user: str) -> list[dict[str, Any]]:
    """Nachrichten aus dem Gespraech dieses Nutzers, deren Antwort die Seite noch nicht abgeholt hat:
    wartend, laufend oder fertig. Damit baut eine neu geladene Seite das Gespraech wieder auf."""
    rows = conn.execute(
        "SELECT id, status, auftrag - 'bilder', meldung, ergebnis FROM ki_auftrag "
        "WHERE art = 'chat' AND abgeholt IS NULL AND status IN ('wartet', 'laeuft', 'fertig', 'fehler', 'veraltet') "
        "AND coalesce(auftrag->>'nutzer', '') = %s ORDER BY id", (user,)).fetchall()
    return [{"id": r[0], "status": r[1], "text": (r[2] or {}).get("text", ""), "verlauf": (r[2] or {}).get("verlauf") or [], "kurz": (r[2] or {}).get("kurz") or "",
             "bereich": (r[2] or {}).get("bereich", ""), "gespraech": (r[2] or {}).get("gespraech"), "modell": (r[2] or {}).get("modell", ""),
             "meldung": r[3], "ergebnis": r[4]} for r in rows]


def answered(conn: psycopg.Connection, job_ids: list[int]) -> list[dict[str, Any]]:
    """Frage und Antwort frueherer Nachrichten desselben Gespraechs, die beim Abschicken noch in der
    Schlange standen. So kennt eine zweite, gleich hinterher gestellte Frage die Antwort auf die erste."""
    if not job_ids:
        return []
    rows = conn.execute(
        "SELECT auftrag->>'text', ergebnis FROM ki_auftrag WHERE id = ANY(%s) AND art = 'chat' AND status = 'fertig' "
        "AND ergebnis IS NOT NULL ORDER BY id", (job_ids,)).fetchall()
    return [{"frage": row[0] or "", "ergebnis": row[1] or {}} for row in rows]


def sweep(conn: psycopg.Connection) -> None:
    """Leert Frage, Verlauf und Antwort von Gespraechen, die abgeholt sind oder nie abgeholt wurden. Was eine Woche
    liegen geblieben ist, gilt als verworfen."""
    conn.execute("UPDATE ki_auftrag SET status = 'abgebrochen', beendet = now() WHERE status = 'veraltet' "
                 "AND angelegt < now() - make_interval(days => %s)", (KEEP_DAYS,))
    conn.execute(
        "UPDATE ki_auftrag SET abgeholt = coalesce(abgeholt, now()), ergebnis = NULL, "
        "auftrag = jsonb_build_object('text', left(auftrag->>'text', 80)) "
        "WHERE art = 'chat' AND (ergebnis IS NOT NULL OR auftrag ? 'verlauf') AND status IN ('fertig', 'fehler', 'abgebrochen') "
        "AND (abgeholt < now() - make_interval(mins => %s) OR beendet < now() - make_interval(days => %s))",
        (KEEP_MINUTES, KEEP_DAYS))
    conn.commit()


def collect(conn: psycopg.Connection, job_id: int) -> bool:
    """Die Seite hat die Antwort eines Gespraechs angezeigt. Eine neu geladene Seite bekommt sie danach
    nicht mehr; geleert wird sie zehn Minuten spaeter."""
    done = conn.execute(
        "UPDATE ki_auftrag SET abgeholt = now() "
        "WHERE id = %s AND art = 'chat' AND status IN ('fertig', 'fehler', 'abgebrochen') AND abgeholt IS NULL", (job_id,)).rowcount
    sweep(conn)
    return bool(done)


def last_results(conn: psycopg.Connection, task_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Je Karte der juengste abgeschlossene Auftrag: Daran sieht man auf der Karte, dass und wonach die
    KI sie ueberarbeitet hat, oder woran sie gescheitert ist."""
    if not task_ids:
        return {}
    rows = conn.execute(
        "SELECT DISTINCT ON (aufgabe_id) aufgabe_id, id, art, status, auftrag->>'text', meldung, beendet "
        "FROM ki_auftrag WHERE aufgabe_id = ANY(%s) AND status IN ('fertig', 'fehler') AND art IN ('aendern', 'stapel') "
        "ORDER BY aufgabe_id, id DESC", (task_ids,)).fetchall()
    return {row[0]: {"id": row[1], "art": row[2], "status": row[3], "text": row[4] or "", "meldung": row[5],
                     "beendet": row[6].isoformat() if row[6] else None} for row in rows}
