"""Wissensspeicher: was sich die KI ueber dich und deine Angelegenheiten merkt.

Ein Eintrag ist eine kurze, dauerhafte Tatsache ("Vermieter ist Herr Beispiel, erreichbar nur per
Brief"). Die KI liest nie alles neu ein: Zu jeder Anfrage werden nur die wenigen Eintraege
herausgesucht, die zum Thema passen, plus die als wichtig markierten.

Regeln:
- Nichts wird ohne dich gemerkt. Vorschlaege der KI (Status "vorschlag") gelten erst, wenn du sie
  bestaetigst. Ein Vorschlag zu einem Thema, das es schon gibt, ERSETZT beim Bestaetigen den alten
  Eintrag; der alte bleibt als "veraltet" nachlesbar.
- Zwei Speicher, einer davon Teilmenge. Der lokale Speicher ist die Referenz: Dort steht alles,
  und die Modelle auf diesem Rechner lesen alles. Der Online-Speicher sind die Eintraege mit dem
  Ort "online"; jeder davon steht also auch im lokalen Speicher. Was Claude bekommt, bestimmt
  eine von drei Stufen (policy.knowledge_mode): "lokal" - es gibt keinen Online-Speicher, Claude
  bekommt nichts; "online" - Claude liest den Online-Speicher; "alles" - Claude liest auch den
  lokalen Speicher.
- Wissen altert. Eintraege mit abgelaufenem Datum oder ohne Aenderung seit einem Jahr werden zum
  Pruefen vorgelegt und bis dahin weiter benutzt.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Sequence

import psycopg

SCHEMA = """
CREATE TABLE IF NOT EXISTS wissen (
    id           serial PRIMARY KEY,
    thema        text NOT NULL,
    text         text NOT NULL,
    ort          text NOT NULL DEFAULT 'lokal',
    status       text NOT NULL DEFAULT 'aktiv',
    quelle       text NOT NULL DEFAULT 'nutzer',
    wichtig      boolean NOT NULL DEFAULT false,
    gueltig_bis  date,
    ersetzt      integer REFERENCES wissen ON DELETE SET NULL,
    vektor       jsonb,
    erstellt     timestamptz NOT NULL DEFAULT now(),
    aktualisiert timestamptz NOT NULL DEFAULT now(),
    genutzt      timestamptz,
    nutzungen    integer NOT NULL DEFAULT 0
);
"""

PLACES = ("lokal", "online")
STATES = ("vorschlag", "aktiv", "veraltet")
SOURCES = ("nutzer", "ki", "claude")
MAX_TOPIC, MAX_TEXT = 60, 600
MAX_PROPOSALS = 30
REVIEW_AFTER = timedelta(days=365)
COLUMNS = ("id", "thema", "text", "ort", "status", "quelle", "wichtig", "gueltig_bis", "ersetzt",
           "erstellt", "aktualisiert", "genutzt", "nutzungen")
WORD = re.compile(r"[a-zäöüß0-9]{3,}")
STOP = frozenset("der die das und oder ist sind ein eine einen einem einer mit von für auf aus bei "
                 "den dem des nicht auch nur noch wie was wer wird werden hat haben ich mein meine "
                 "meinen mir mich dir dich sich zum zur per bis seit nach vor über unter".split())

Embed = Callable[[list[str]], list[list[float]]]
_schema_ready = False


class KnowledgeError(ValueError):
    """Der Eintrag kann so nicht gespeichert werden."""


def ensure_schema(conn: psycopg.Connection, force: bool = False) -> None:
    global _schema_ready
    if _schema_ready and not force:
        return
    conn.execute(SCHEMA)
    conn.commit()
    _schema_ready = True


def key_of(topic: str) -> str:
    return " ".join(WORD.findall(topic.lower()))


def words(text: str) -> set[str]:
    return {word for word in WORD.findall(text.lower()) if word not in STOP}


def clean(topic: str, text: str) -> tuple[str, str]:
    topic, text = " ".join(str(topic).split())[:MAX_TOPIC], " ".join(str(text).split())[:MAX_TEXT]
    if len(text) < 3:
        raise KnowledgeError("Der Eintrag ist leer")
    if not topic:
        topic = " ".join(text.split()[:4])[:MAX_TOPIC]
    return topic, text


def _vector(embed: Embed | None, topic: str, text: str) -> str | None:
    """Vektor fuer die Suche nach Bedeutung. Ohne erreichbare lokale KI bleibt er leer; dann
    zaehlt die Uebereinstimmung der Woerter."""
    if embed is None:
        return None
    try:
        return json.dumps([round(float(x), 5) for x in embed([f"{topic}: {text}"])[0]])
    except Exception:
        return None


def _row(row: Sequence[Any], today: date | None = None) -> dict[str, Any]:
    entry = dict(zip(COLUMNS, row))
    today = today or date.today()
    changed = entry["aktualisiert"]
    expired = bool(entry["gueltig_bis"] and entry["gueltig_bis"] < today)
    old = bool(changed and datetime.now(timezone.utc) - changed > REVIEW_AFTER)
    entry["pruefen"] = ("Das Gültigkeitsdatum ist abgelaufen." if expired
                        else "Seit über einem Jahr unverändert. Stimmt das noch?" if old else "") \
        if entry["status"] == "aktiv" else ""
    for key in ("gueltig_bis", "erstellt", "aktualisiert", "genutzt"):
        entry[key] = entry[key].isoformat() if entry[key] else None
    return entry


def _same_topic(conn: psycopg.Connection, topic: str, except_id: int | None = None) -> int | None:
    """Aktiver Eintrag zum selben Thema (den ein neuer Eintrag abloesen wuerde)."""
    key = key_of(topic)
    if not key:
        return None
    for entry_id, other in conn.execute(
            "SELECT id, thema FROM wissen WHERE status = 'aktiv' ORDER BY aktualisiert DESC"):
        if entry_id != except_id and key_of(other) == key:
            return entry_id
    return None


def add(conn: psycopg.Connection, topic: str, text: str, *, place: str = "lokal",
        status: str = "aktiv", source: str = "nutzer", important: bool = False,
        valid_until: date | None = None, embed: Embed | None = None) -> int:
    """Legt einen Eintrag an. Gibt es wortgleich schon einen, bleibt es bei dem. Ein aktiver
    Eintrag zum selben Thema wird abgeloest: sofort, wenn der neue gleich gilt, sonst beim
    Bestaetigen des Vorschlags."""
    topic, text = clean(topic, text)
    if place not in PLACES or status not in ("vorschlag", "aktiv") or source not in SOURCES:
        raise KnowledgeError("Unbekannter Ort, Status oder unbekannte Quelle")
    same = conn.execute("SELECT id FROM wissen WHERE lower(text) = lower(%s) AND status <> "
                        "'veraltet'", (text,)).fetchone()
    if same:
        return same[0]
    if status == "vorschlag":
        waiting = conn.execute("SELECT count(*) FROM wissen WHERE status = 'vorschlag'").fetchone()[0]
        if waiting >= MAX_PROPOSALS:
            raise OverflowError(f"Es warten schon {waiting} Vorschläge auf deine Entscheidung")
    replaces = _same_topic(conn, topic)
    new_id = conn.execute(
        "INSERT INTO wissen (thema, text, ort, status, quelle, wichtig, gueltig_bis, ersetzt, "
        "vektor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (topic, text, place, status, source, important, valid_until, replaces,
         _vector(embed, topic, text))).fetchone()[0]
    if status == "aktiv" and replaces:
        conn.execute("UPDATE wissen SET status = 'veraltet' WHERE id = %s", (replaces,))
    conn.commit()
    return new_id


def confirm(conn: psycopg.Connection, entry_id: int) -> None:
    """Macht aus einem Vorschlag geltendes Wissen und legt den abgeloesten Eintrag ab."""
    row = conn.execute("UPDATE wissen SET status = 'aktiv', aktualisiert = now() WHERE id = %s "
                       "AND status = 'vorschlag' RETURNING ersetzt", (entry_id,)).fetchone()
    if not row:
        raise LookupError(f"Kein Vorschlag mit der Nummer {entry_id}")
    if row[0]:
        conn.execute("UPDATE wissen SET status = 'veraltet' WHERE id = %s", (row[0],))
    conn.commit()


def update(conn: psycopg.Connection, entry_id: int, changes: dict[str, Any],
           embed: Embed | None = None) -> None:
    """Aendert Thema, Text, Ort, Wichtigkeit, Gueltigkeit oder Status. Jede Aenderung gilt als
    "geprueft": Das Aenderungsdatum rueckt auf heute."""
    row = conn.execute("SELECT thema, text, status FROM wissen WHERE id = %s", (entry_id,)).fetchone()
    if not row:
        raise LookupError(f"Wissenseintrag {entry_id} nicht gefunden")
    sets, values = ["aktualisiert = now()"], []
    if "thema" in changes or "text" in changes:
        topic, text = clean(changes.get("thema", row[0]), changes.get("text", row[1]))
        sets += ["thema = %s", "text = %s", "vektor = %s"]
        values += [topic, text, _vector(embed, topic, text)]
    if "ort" in changes:
        if changes["ort"] not in PLACES:
            raise KnowledgeError("Der Ort ist entweder lokal oder online")
        sets.append("ort = %s"); values.append(changes["ort"])
    if "wichtig" in changes:
        sets.append("wichtig = %s"); values.append(bool(changes["wichtig"]))
    if "gueltig_bis" in changes:
        raw = changes["gueltig_bis"]
        try:
            sets.append("gueltig_bis = %s"); values.append(date.fromisoformat(raw) if raw else None)
        except (TypeError, ValueError) as exc:
            raise KnowledgeError("Das Datum bitte als JJJJ-MM-TT") from exc
    if "status" in changes:
        if changes["status"] == "aktiv" and row[2] == "vorschlag":
            conn.execute("UPDATE wissen SET " + ", ".join(sets) + " WHERE id = %s",
                         (*values, entry_id))
            return confirm(conn, entry_id)
        if changes["status"] not in STATES:
            raise KnowledgeError("Unbekannter Status")
        sets.append("status = %s"); values.append(changes["status"])
    conn.execute("UPDATE wissen SET " + ", ".join(sets) + " WHERE id = %s", (*values, entry_id))
    conn.commit()


def remove(conn: psycopg.Connection, entry_id: int) -> None:
    conn.execute("DELETE FROM wissen WHERE id = %s", (entry_id,))
    conn.commit()


def list_entries(conn: psycopg.Connection, query: str = "", status: str = "") -> list[dict]:
    """Alle Eintraege fuer die Oberflaeche: Vorschlaege zuerst, dann wichtige, dann neueste."""
    rows = conn.execute(
        f"SELECT {', '.join(COLUMNS)} FROM wissen ORDER BY (status = 'vorschlag') DESC, "
        "(status = 'veraltet'), wichtig DESC, aktualisiert DESC").fetchall()
    entries = [_row(row) for row in rows]
    if status:
        entries = [entry for entry in entries if entry["status"] == status]
    wanted = words(query)
    if wanted:
        entries = [entry for entry in entries
                   if wanted & words(entry["thema"] + " " + entry["text"])
                   or query.lower().strip() in (entry["thema"] + " " + entry["text"]).lower()]
    topics = {entry["id"]: entry["thema"] for entry in entries}
    for entry in entries:
        entry["ersetzt_thema"] = topics.get(entry["ersetzt"], "") if entry["ersetzt"] else ""
    return entries


def _alike(a: str, b: str) -> bool:
    return a == b or (len(a) >= 4 and len(b) >= 4 and (a in b or b in a))


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def relevant(conn: psycopg.Connection, query: str, *, online: bool = False,
             embed: Embed | None = None, limit: int = 8, note_use: bool = True) -> list[dict]:
    """Die Eintraege, die zu einer Anfrage passen. Wichtige sind immer dabei. `online=True`
    liefert ausschliesslich Eintraege mit dem Ort "online"."""
    rows = conn.execute(
        "SELECT id, thema, text, wichtig, vektor FROM wissen WHERE status = 'aktiv'"
        + (" AND ort = 'online'" if online else "")).fetchall()
    if not rows:
        return []
    wanted, query_vector = words(query), None
    if embed is not None and query.strip() and any(row[4] for row in rows):
        try:
            query_vector = embed([query[:1000]])[0]
        except Exception:
            query_vector = None
    scored = []
    for entry_id, topic, text, important, vector in rows:
        # Gemessen wird am Eintrag, nicht an der Anfrage: Ein langer Brief soll einen Eintrag
        # finden, sobald dessen Stichwort darin vorkommt. Wortteile zaehlen ("Arzt" trifft "Hausarzt").
        have = words(topic + " " + text)
        common = sum(1 for h in have if any(_alike(h, w) for w in wanted))
        topic_hit = any(_alike(t, w) for t in words(topic) for w in wanted)
        score = (0.6 if topic_hit else 0.0) + common / max(len(have), 1)
        if query_vector is not None and vector:
            score = max(score, _cosine(query_vector, vector) - 0.35)   # bge-m3: unter 0,35 ist Rauschen
        if important:
            score += 1.0
        if score > 0.3:
            scored.append((score, entry_id, topic, text))
    scored.sort(reverse=True)
    chosen = scored[:limit]
    if chosen and note_use:
        conn.execute("UPDATE wissen SET genutzt = now(), nutzungen = nutzungen + 1 "
                     "WHERE id = ANY(%s)", ([entry_id for _, entry_id, _, _ in chosen],))
        conn.commit()
    return [{"id": entry_id, "thema": topic, "text": text} for _, entry_id, topic, text in chosen]


def block(entries: list[dict], transform: Callable[[str], str] = lambda text: text) -> str:
    """Die Eintraege als Abschnitt fuer eine Anweisung an ein Modell."""
    return "\n".join(f"- {transform(entry['thema'])}: {transform(entry['text'])}" for entry in entries)


def counts(conn: psycopg.Connection) -> dict[str, int]:
    rows = [_row(row) for row in conn.execute(f"SELECT {', '.join(COLUMNS)} FROM wissen")]
    return {"aktiv": sum(r["status"] == "aktiv" for r in rows),
            "vorschlaege": sum(r["status"] == "vorschlag" for r in rows),
            "pruefen": sum(bool(r["pruefen"]) for r in rows),
            "online": sum(r["status"] == "aktiv" and r["ort"] == "online" for r in rows)}
