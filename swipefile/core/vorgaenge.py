"""Vorgaenge: Straenge, an denen Briefe, Mails, Termine, Aufgaben und Notizen haengen.

Beispiele: "Knie", "Steuer 2025", "Mietwohnung Musterstrasse". Jede Karte (Aufgabe) kann zu
einem oder mehreren Vorgaengen gehoeren; dadurch beruehren sich Straenge. Die KI schlaegt beim
Vorbereiten einer Karte einen Vorgang vor; zugeordnet wird erst, wenn du die Karte ausfuehrst
oder den Vorschlag bestaetigst. Eigene Notizen, Ergebnisse und Termine traegst du direkt ein.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import psycopg

from . import adressen
from . import tabellen

KINDS = ("notiz", "ergebnis", "termin")   # von Hand eingetragene Eintraege
DEFAULT_CATEGORY = "Sonstiges"

SCHEMA = """
CREATE TABLE IF NOT EXISTS vorgang (
    id           serial PRIMARY KEY,
    schluessel   text NOT NULL UNIQUE,
    name         text NOT NULL,
    kategorie    text NOT NULL DEFAULT 'Sonstiges',
    beschreibung text NOT NULL DEFAULT '',
    status       text NOT NULL DEFAULT 'aktiv',
    erstellt     timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS vorgang_eintrag (
    id         serial PRIMARY KEY,
    vorgang_id integer NOT NULL REFERENCES vorgang ON DELETE CASCADE,
    art        text NOT NULL,
    aufgabe_id integer REFERENCES aufgabe ON DELETE CASCADE,
    titel      text NOT NULL DEFAULT '',
    text       text NOT NULL DEFAULT '',
    datum      date NOT NULL DEFAULT current_date,
    erstellt   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (vorgang_id, aufgabe_id)
);
ALTER TABLE vorgang_eintrag ADD COLUMN IF NOT EXISTS vertrag_id integer;
ALTER TABLE vorgang_eintrag ADD COLUMN IF NOT EXISTS geaendert timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS vorgang_eintrag_vertrag ON vorgang_eintrag (vorgang_id, vertrag_id)
    WHERE vertrag_id IS NOT NULL;
"""


@tabellen.once("vorgang", "vorgang_eintrag")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.execute(adressen.SCHEMA)
    conn.commit()


def key_of(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower().replace("ä", "ae").replace("ö", "oe")
                  .replace("ü", "ue").replace("ß", "ss"))


def clean_name(name: Any) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip()[:80]


def names(conn: psycopg.Connection) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT name FROM vorgang WHERE status = 'aktiv' ORDER BY lower(name)")]


SENDERS = """
SELECT coalesce(d.absender, e.absender, ''), coalesce(e.absender_adresse, '')
FROM vorgang v JOIN vorgang_eintrag x ON x.vorgang_id = v.id JOIN aufgabe a ON a.id = x.aufgabe_id
     LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id
WHERE lower(v.name) = lower(%s)
"""


def supported(conn: psycopg.Connection, name: str, sender: str | None, address: str | None, text: str) -> str:
    """Laesst einen Vorgangs-Vorschlag der KI nur stehen, wenn es dafuer einen Anhaltspunkt gibt:
    Der Name des Vorgangs steht im Schreiben, oder der Absender kommt in dem Vorgang schon vor.
    Sonst bleibt der Vorschlag leer; zuordnen kannst du immer selbst."""
    from . import schlagworte   # erst hier: schlagworte kennt die Absender-Schluessel

    if not name:
        return ""
    def norm(value: str) -> str:
        return re.sub(r"[^a-z0-9äöüß]+", " ", (value or "").lower())
    hay = f" {norm(text)} "
    words = [word for word in norm(name).split() if len(word) >= 4]
    if words and all(word in hay for word in words):
        return name
    key = schlagworte.sender_key(sender, address)
    if key and any(schlagworte.sender_key(known, mail) == key for known, mail in conn.execute(SENDERS, (name,)).fetchall()):
        return name
    return ""


def find_or_create(conn: psycopg.Connection, name: str, category: str = "") -> int | None:
    """Vorgang mit diesem Namen; Schreibweise (Gross/Klein, Leerzeichen, Umlaute) ist egal."""
    name = clean_name(name)
    key = key_of(name)
    if not key:
        return None
    row = conn.execute("SELECT id FROM vorgang WHERE schluessel = %s", (key,)).fetchone()
    if row:
        return row[0]
    return conn.execute(
        "INSERT INTO vorgang (schluessel, name, kategorie) VALUES (%s, %s, %s) RETURNING id",
        (key, name, category or DEFAULT_CATEGORY)).fetchone()[0]


def assign(conn: psycopg.Connection, task_id: int, name: str, category: str = "") -> int | None:
    """Haengt eine Karte an einen Vorgang (legt ihn bei Bedarf an). Mehrfach aufrufbar; eine
    Karte kann in mehreren Vorgaengen stehen."""
    thread_id = find_or_create(conn, name, category)
    if thread_id is None:
        return None
    conn.execute("INSERT INTO vorgang_eintrag (vorgang_id, art, aufgabe_id) "
                 "VALUES (%s, 'aufgabe', %s) ON CONFLICT (vorgang_id, aufgabe_id) DO NOTHING",
                 (thread_id, task_id))
    conn.commit()
    return thread_id


def assign_contract(conn: psycopg.Connection, contract_id: int, contract_name: str,
                    thread_name: str) -> int | None:
    """Haengt einen Vertrag an einen Vorgang; er erscheint dort in der Zeitleiste."""
    thread_id = find_or_create(conn, thread_name)
    if thread_id is None:
        return None
    exists = conn.execute("SELECT 1 FROM vorgang_eintrag WHERE vorgang_id = %s AND vertrag_id = %s",
                          (thread_id, contract_id)).fetchone()
    if not exists:
        conn.execute("INSERT INTO vorgang_eintrag (vorgang_id, art, vertrag_id, titel) "
                     "VALUES (%s, 'vertrag', %s, %s)", (thread_id, contract_id, contract_name[:80]))
    conn.commit()
    return thread_id


def of_contracts(conn: psycopg.Connection) -> dict[int, list[str]]:
    """Vertrag -> Namen der Vorgaenge, an denen er haengt."""
    found: dict[int, list[str]] = {}
    for contract_id, name in conn.execute(
            "SELECT x.vertrag_id, v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
            "WHERE x.vertrag_id IS NOT NULL ORDER BY v.name"):
        found.setdefault(contract_id, []).append(name)
    return found


def unassign(conn: psycopg.Connection, thread_id: int, task_id: int) -> None:
    conn.execute("DELETE FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id = %s",
                 (thread_id, task_id))
    conn.commit()


def add_entry(conn: psycopg.Connection, thread_id: int, kind: str, title: str, text: str = "",
              day: date | None = None) -> int:
    """Eigener Eintrag in der Zeitleiste: Notiz, Ergebnis oder Termin."""
    if kind not in KINDS:
        raise ValueError(f"Unbekannte Art: {kind}. Erlaubt: {', '.join(KINDS)}")
    title = clean_name(title)
    if not (title or text.strip()):
        raise ValueError("Titel oder Text fehlt")
    row = conn.execute(
        "INSERT INTO vorgang_eintrag (vorgang_id, art, titel, text, datum) "
        "SELECT id, %s, %s, %s, %s FROM vorgang WHERE id = %s RETURNING id",
        (kind, title, text.strip()[:NOTE_MAX], day or date.today(), thread_id)).fetchone()
    if not row:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    conn.commit()
    return row[0]


NOTE_MAX = 20000   # Zeichen je Notiz


def get_entry(conn: psycopg.Connection, entry_id: int) -> dict[str, Any]:
    """Ein von Hand geschriebener Eintrag (Notiz, Ergebnis, Termin) mit vollem Text."""
    row = conn.execute(
        "SELECT x.id, x.vorgang_id, v.name, x.art, x.titel, x.text, x.datum, x.erstellt, x.geaendert FROM vorgang_eintrag x "
        "JOIN vorgang v ON v.id = x.vorgang_id WHERE x.id = %s AND x.aufgabe_id IS NULL AND x.vertrag_id IS NULL", (entry_id,)).fetchone()
    if not row:
        raise LookupError("Diese Notiz gibt es nicht mehr.")
    out = dict(zip(("id", "vorgang_id", "vorgang", "art", "titel", "text", "datum", "erstellt", "geaendert"), row))
    out["datum"] = out["datum"].isoformat() if out["datum"] else None
    return out


def update_entry(conn: psycopg.Connection, entry_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    """Aendert Titel, Text, Datum oder Art eines von Hand geschriebenen Eintrags."""
    entry = get_entry(conn, entry_id)
    title = clean_name(changes["titel"]) if changes.get("titel") is not None else entry["titel"]
    text = str(changes["text"]).strip()[:NOTE_MAX] if changes.get("text") is not None else entry["text"]
    kind = changes.get("art") or entry["art"]
    if kind not in KINDS:
        raise ValueError(f"Unbekannte Art: {kind}. Erlaubt: {', '.join(KINDS)}")
    if not (title or text):
        raise ValueError("Titel oder Text fehlt")
    conn.execute("UPDATE vorgang_eintrag SET titel = %s, text = %s, art = %s, datum = coalesce(%s, datum), geaendert = now() WHERE id = %s",
                 (title, text, kind, changes.get("datum"), entry_id))
    conn.commit()
    return get_entry(conn, entry_id)


def notes(conn: psycopg.Connection, thread_id: int) -> list[dict[str, Any]]:
    """Alle von Hand geschriebenen Eintraege eines Vorgangs, neueste zuerst, mit vollem Text."""
    return [{"id": row[0], "art": row[1], "titel": row[2], "text": row[3], "datum": row[4].isoformat() if row[4] else None}
            for row in conn.execute("SELECT id, art, titel, text, datum FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id IS NULL "
                                    "AND vertrag_id IS NULL ORDER BY datum DESC, id DESC", (thread_id,)).fetchall()]


def remove_entry(conn: psycopg.Connection, entry_id: int) -> None:
    """Entfernt einen Eintrag aus der Zeitleiste. Die Karte selbst und das Dokument bleiben."""
    row = conn.execute("DELETE FROM vorgang_eintrag WHERE id = %s RETURNING aufgabe_id, vertrag_id", (entry_id,)).fetchone()
    if not row:
        raise LookupError(f"Eintrag {entry_id} nicht gefunden")
    if row[0] is None and row[1] is None:   # eine Notiz: Mit ihr gehen ihre Verweise und Kommentare
        address = adressen.make("notiz", entry_id)
        adressen.forget(conn, address)
        if conn.execute("SELECT to_regclass('kommentar')").fetchone()[0]:
            conn.execute("DELETE FROM kommentar WHERE adresse = %s", (address,))
    conn.commit()


def update(conn: psycopg.Connection, thread_id: int, changes: dict[str, Any]) -> None:
    current = conn.execute("SELECT name, kategorie, beschreibung, status FROM vorgang "
                           "WHERE id = %s", (thread_id,)).fetchone()
    if not current:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    name = clean_name(changes.get("name", current[0])) or current[0]
    status = changes.get("status", current[3])
    if status not in ("aktiv", "abgeschlossen"):
        raise ValueError("Status muss aktiv oder abgeschlossen sein")
    clash = conn.execute("SELECT 1 FROM vorgang WHERE schluessel = %s AND id <> %s",
                         (key_of(name), thread_id)).fetchone()
    if clash:
        raise ValueError(f"Einen Vorgang „{name}“ gibt es schon")
    conn.execute("UPDATE vorgang SET name = %s, schluessel = %s, kategorie = %s, "
                 "beschreibung = %s, status = %s WHERE id = %s",
                 (name, key_of(name), clean_name(changes.get("kategorie", current[1])) or current[1],
                  str(changes.get("beschreibung", current[2]))[:2000], status, thread_id))
    conn.commit()


def delete(conn: psycopg.Connection, thread_id: int) -> None:
    """Loescht den Vorgang samt seiner Notizen. Karten und Dokumente bleiben erhalten."""
    if not conn.execute("DELETE FROM vorgang WHERE id = %s", (thread_id,)).rowcount:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    adressen.forget(conn, adressen.make("vorgang", thread_id))
    conn.commit()


SMALL = 2   # bis zu so vielen Eintraegen ist ein Vorgang ohne offene Aufgabe eher ein Schlagwort als ein Vorgang


def small(conn: psycopg.Connection) -> list[dict]:
    """Vorgaenge, die keine sind: hoechstens zwei Eintraege und nichts mehr zu tun. Ein Vorgang ist ein
    Strang von Aufgaben, um den du dich laenger kuemmerst; ein Thema fuer zwei abgelegte Mails ist ein
    Schlagwort. Die Liste ist ein Angebot zum Aufraeumen, umgewandelt wird nur auf deinen Klick."""
    return [{"id": row["id"], "name": row["name"], "eintraege": row["eintraege"], "kategorie": row["kategorie"]}
            for row in overview(conn) if row["status"] == "aktiv" and 1 <= row["eintraege"] <= SMALL and not row["offen"]]   # ein leerer ist frisch angelegt


def to_tag(conn: psycopg.Connection, thread_id: int) -> dict:
    """Macht aus einem Vorgang ein Schlagwort: Seine Schreiben und Aufgaben bekommen den Namen als
    Schlagwort, der Vorgang verschwindet. Hat er eigene Notizen, Termine oder Ergebnisse, bleibt er,
    denn die gingen dabei verloren."""
    head = conn.execute("SELECT name FROM vorgang WHERE id = %s", (thread_id,)).fetchone()
    if not head:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    rows = conn.execute("SELECT aufgabe_id, vertrag_id FROM vorgang_eintrag WHERE vorgang_id = %s", (thread_id,)).fetchall()
    if any(task_id is None and contract_id is None for task_id, contract_id in rows):
        conn.rollback()
        raise ValueError("Dieser Vorgang hat eigene Notizen, Termine oder Ergebnisse. Die gingen verloren; er bleibt deshalb ein Vorgang.")
    task_ids = [task_id for task_id, _ in rows if task_id is not None]
    from . import schlagworte   # erst hier: schlagworte kennt die Vorgaenge selbst
    tagged = schlagworte.change_tags(conn, task_ids, add=[head[0]]) if task_ids else 0
    delete(conn, thread_id)
    return {"schlagwort": head[0], "schreiben": tagged}


OVERVIEW_SQL = """
SELECT v.id, v.name, v.kategorie, v.beschreibung, v.status, count(x.id),
       count(*) FILTER (WHERE a.status IN ('offen', 'angenommen', 'spaeter')),
       count(*) FILTER (WHERE a.status IN ('offen', 'angenommen', 'spaeter') AND a.faellig < current_date),
       min(coalesce(d.datum, e.empfangen::date, a.erstellt::date, x.datum)),
       max(coalesce(d.datum, e.empfangen::date, a.erstellt::date, x.datum))
FROM vorgang v LEFT JOIN vorgang_eintrag x ON x.vorgang_id = v.id
     LEFT JOIN aufgabe a ON a.id = x.aufgabe_id
     LEFT JOIN dokument d ON d.paperless_id = a.paperless_id
     LEFT JOIN eintrag e ON e.id = a.eintrag_id
GROUP BY v.id ORDER BY v.status, max(coalesce(d.datum, e.empfangen::date, a.erstellt::date,
                                              x.datum)) DESC NULLS LAST, lower(v.name)
"""


def overview(conn: psycopg.Connection) -> list[dict]:
    columns = ["id", "name", "kategorie", "beschreibung", "status", "eintraege", "offen", "ueberfaellig",
               "von", "bis"]
    rows = [dict(zip(columns, row)) for row in conn.execute(OVERVIEW_SQL).fetchall()]
    ahead = next_dates(conn)
    for row in rows:
        row["von"] = row["von"].isoformat() if row["von"] else None
        row["bis"] = row["bis"].isoformat() if row["bis"] else None
        row["naechstes"] = ahead.get(row["id"])
    return rows


NEXT_SQL = """
SELECT x.vorgang_id, s.tag, s.was FROM vorgang_eintrag x LEFT JOIN aufgabe a ON a.id = x.aufgabe_id
CROSS JOIN LATERAL (VALUES
    (CASE WHEN a.status IN ('offen', 'angenommen', 'spaeter') THEN a.faellig END, 'fällig: ' || coalesce(a.titel, '')),
    (CASE WHEN a.status NOT IN ('verworfen', 'abgelegt') AND (a.empfehlung->'termin'->>'datum') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
               AND (a.empfehlung->>'aktion' = 'termin' OR a.empfehlung->'zusatz' ? 'termin')
          THEN (a.empfehlung->'termin'->>'datum')::date END, 'Termin: ' || coalesce(nullif(a.empfehlung->'termin'->>'titel', ''), a.titel, '')),
    (CASE WHEN x.aufgabe_id IS NULL AND x.art = 'termin' THEN x.datum END, 'Termin: ' || x.titel)
) AS s(tag, was)
WHERE s.tag >= current_date ORDER BY s.tag
"""


def next_dates(conn: psycopg.Connection) -> dict[int, dict[str, str]]:
    """Je Vorgang das naechste, was ansteht: eine Frist einer offenen Aufgabe oder ein Termin."""
    found: dict[int, dict[str, str]] = {}
    for thread_id, day, what in conn.execute(NEXT_SQL).fetchall():
        found.setdefault(thread_id, {"datum": day.isoformat(), "was": what.strip()[:120]})
    return found


TIMELINE_SQL = """
SELECT x.id, x.art, x.aufgabe_id,
       coalesce(d.datum, e.empfangen::date, a.erstellt::date, x.datum) AS tag,
       CASE WHEN x.aufgabe_id IS NULL THEN x.titel ELSE coalesce(d.titel, e.titel, a.titel) END,
       CASE WHEN x.aufgabe_id IS NULL THEN x.text
            ELSE coalesce(d.kurzfassung, left(e.text, 400), a.notiz, '') END,
       coalesce(d.absender, e.absender, ''),
       CASE WHEN x.aufgabe_id IS NULL THEN x.art WHEN a.paperless_id IS NOT NULL THEN 'brief'
            WHEN e.art IS NOT NULL THEN e.art ELSE 'aufgabe' END,
       a.titel, a.status, a.faellig, a.paperless_id, a.empfehlung->>'aktion',
       a.empfehlung->'termin'->>'datum', a.notiz, x.vertrag_id, a.eintrag_id
FROM vorgang_eintrag x LEFT JOIN aufgabe a ON a.id = x.aufgabe_id
     LEFT JOIN dokument d ON d.paperless_id = a.paperless_id
     LEFT JOIN eintrag e ON e.id = a.eintrag_id
WHERE x.vorgang_id = %s
ORDER BY tag DESC, x.id DESC
"""
TIMELINE_COLUMNS = ["id", "art", "aufgabe_id", "datum", "titel", "text", "absender", "quelle",
                    "aufgabe", "status", "faellig", "dokument_id", "aktion", "termin", "notiz",
                    "vertrag_id", "eintrag_id"]


def timeline(conn: psycopg.Connection, thread_id: int, query: str = "") -> dict:
    """Der Vorgang mit seiner Zeitleiste, neueste zuerst. `query` filtert nach Text."""
    head = conn.execute("SELECT id, name, kategorie, beschreibung, status FROM vorgang "
                        "WHERE id = %s", (thread_id,)).fetchone()
    if not head:
        raise LookupError(f"Vorgang {thread_id} nicht gefunden")
    entries = [dict(zip(TIMELINE_COLUMNS, row))
               for row in conn.execute(TIMELINE_SQL, (thread_id,)).fetchall()]
    words = [word for word in query.lower().split() if word]
    shown = []
    for entry in entries:
        for field in ("datum", "faellig"):
            entry[field] = entry[field].isoformat() if entry[field] else None
        haystack = " ".join(str(entry.get(f) or "") for f in
                            ("titel", "text", "absender", "aufgabe", "notiz")).lower()
        if all(word in haystack for word in words):
            shown.append(entry)
    # In welchen anderen Vorgaengen steht dieselbe Karte? Das sind die Beruehrungspunkte.
    task_ids = [entry["aufgabe_id"] for entry in shown if entry["aufgabe_id"]]
    touching: dict[int, list[dict]] = {}
    if task_ids:
        for task_id, other_id, other_name in conn.execute(
                "SELECT x.aufgabe_id, v.id, v.name FROM vorgang_eintrag x JOIN vorgang v "
                "ON v.id = x.vorgang_id WHERE x.aufgabe_id = ANY(%s) AND v.id <> %s",
                (task_ids, thread_id)):
            touching.setdefault(task_id, []).append({"id": other_id, "name": other_name})
    contract_ids = [entry["vertrag_id"] for entry in shown if entry["vertrag_id"]]
    if contract_ids and conn.execute("SELECT to_regclass('vertrag')").fetchone()[0]:
        details = {row[0]: row[1:] for row in conn.execute(
            "SELECT id, name, anbieter, betrag_eur, turnus, laufzeit_ende, status FROM vertrag "
            "WHERE id = ANY(%s)", (contract_ids,))}
        for entry in shown:
            if entry["vertrag_id"] in details:
                name, provider, amount, interval, end, status = details[entry["vertrag_id"]]
                entry["titel"], entry["absender"], entry["status"] = name, provider, status
                entry["text"] = ", ".join(part for part in (
                    f"{float(amount):.2f} EUR {interval}".replace(".", ",") if amount else "",
                    f"läuft bis {end:%d.%m.%Y}" if end else "") if part)
    for entry in shown:
        entry["auch_in"] = touching.get(entry["aufgabe_id"], [])
        entry["adresse"] = (adressen.make("vertrag", entry["vertrag_id"]) if entry["vertrag_id"] else
                            adressen.of_task(entry) if entry["aufgabe_id"] else adressen.make("notiz", entry["id"]))   # von Hand: eine Notiz
    # was ueber eine Verknuepfung am Vorgang haengt: ein Vertrag, ein einzelnes Schreiben eines Vertrags, ...
    linked = adressen.linked_to(conn, adressen.make("vorgang", thread_id))
    for item in linked:
        haystack = f"{item['titel']} {item['absender']}".lower()
        if all(word in haystack for word in words):
            shown.append({**dict.fromkeys(TIMELINE_COLUMNS), "id": None, "art": "verweis", "quelle": item["art"],
                          "datum": item["datum"], "titel": item["titel"], "absender": item["absender"], "text": item.get("auszug") or "",
                          "dokument_id": item["dokument_id"], "eintrag_id": item["eintrag_id"], "auch_in": [],
                          "adresse": item["adresse"], "verknuepfung_id": item["verknuepfung_id"]})
    counts = adressen.comment_counts(conn, [entry["adresse"] for entry in shown])
    for entry in shown:
        entry["kommentare"] = counts.get(entry["adresse"], 0)
    shown.sort(key=lambda entry: entry["datum"] or "", reverse=True)
    return {"id": head[0], "name": head[1], "kategorie": head[2], "beschreibung": head[3],
            "status": head[4], "eintraege": shown, "gesamt": len(entries) + len(linked)}


def of_tasks(conn: psycopg.Connection, task_ids: list[int]) -> dict[int, list[str]]:
    """Karte -> Namen der Vorgaenge, in denen sie steht."""
    found: dict[int, list[str]] = {}
    if task_ids:
        for task_id, name in conn.execute(
                "SELECT x.aufgabe_id, v.name FROM vorgang_eintrag x JOIN vorgang v "
                "ON v.id = x.vorgang_id WHERE x.aufgabe_id = ANY(%s) ORDER BY v.name", (task_ids,)):
            found.setdefault(task_id, []).append(name)
    return found


def suggestions(conn: psycopg.Connection, limit: int = 50, known_only: bool = False) -> list[dict]:
    """Bereits erledigte oder abgelegte Karten, fuer die die KI einen Vorgang vorgeschlagen hat,
    die aber noch keinem zugeordnet sind. Du bestaetigst sie mit einem Tipp.

    known_only: nur Vorschlaege fuer einen vorhandenen, laufenden Vorgang; sie tragen dessen Nummer
    (vorgang_id). So zeigt die App sie: im Vorgang selbst, nicht als Stapel. Vorschlaege mit einem
    Namen, den es als Vorgang nicht gibt, stammen aus der Zeit, als die KI noch Namen erfand."""
    if known_only:
        running = {name.lower(): thread_id for thread_id, name in conn.execute("SELECT id, name FROM vorgang WHERE status = 'aktiv'")}
        found = [{**row, "vorgang_id": running[row["vorgang"].lower()]}
                 for row in suggestions(conn, limit=5000) if row["vorgang"].lower() in running]
        return found[:limit]
    rows = conn.execute(
        "SELECT a.id, coalesce(d.titel, e.titel, a.titel), coalesce(d.absender, e.absender, ''), "
        "coalesce(d.datum, e.empfangen::date, a.erstellt::date), a.empfehlung->>'vorgang', "
        "coalesce(d.kategorie, ''), a.paperless_id, a.eintrag_id, "
        "CASE WHEN a.paperless_id IS NOT NULL THEN 'brief' WHEN e.art IS NOT NULL THEN e.art ELSE 'aufgabe' END, "
        "coalesce(d.kurzfassung, left(e.text, 400), a.notiz, ''), coalesce(d.dokumenttyp, ''), a.schlagworte "
        "FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id "
        "LEFT JOIN eintrag e ON e.id = a.eintrag_id "
        "WHERE coalesce(a.empfehlung->>'vorgang', '') <> '' AND a.status <> 'offen' "
        "AND a.status <> 'verworfen' AND coalesce(a.empfehlung->>'vorgang_abgelehnt', '') = '' "
        "AND NOT EXISTS (SELECT 1 FROM vorgang_eintrag x WHERE x.aufgabe_id = a.id) "
        "ORDER BY 4 DESC NULLS LAST LIMIT %s", (limit,)).fetchall()
    return [{"aufgabe_id": r[0], "titel": r[1], "absender": r[2],
             "datum": r[3].isoformat() if r[3] else None, "vorgang": r[4], "kategorie": r[5],
             "dokument_id": r[6], "eintrag_id": r[7], "quelle": r[8], "kurzfassung": r[9], "dokumenttyp": r[10],
             "schlagworte": list(r[11] or [])}
            for r in rows]


def stale(conn: psycopg.Connection) -> list[dict]:
    """Vorschlaege, deren Vorgang es nicht gibt (oder der abgeschlossen ist)."""
    known = {row["aufgabe_id"] for row in suggestions(conn, limit=5000, known_only=True)}
    return [row for row in suggestions(conn, limit=5000) if row["aufgabe_id"] not in known]


def decline_stale(conn: psycopg.Connection) -> int:
    """Verwirft alle Vorschlaege, deren Vorgang es nicht gibt. Die Schreiben bleiben abgelegt, mit
    Kategorie und Schlagworten; nur der Vorschlag verschwindet."""
    ids = [row["aufgabe_id"] for row in stale(conn)]
    if ids:
        conn.execute("UPDATE aufgabe SET empfehlung = empfehlung || '{\"vorgang_abgelehnt\": \"ja\"}' WHERE id = ANY(%s)", (ids,))
    conn.commit()
    return len(ids)


def decline_suggestion(conn: psycopg.Connection, task_id: int) -> None:
    conn.execute("UPDATE aufgabe SET empfehlung = empfehlung || '{\"vorgang_abgelehnt\": \"ja\"}' "
                 "WHERE id = %s", (task_id,))
    conn.commit()


def graph(conn: psycopg.Connection) -> dict:
    """Alle aktiven Vorgaenge als parallele Linien mit ihren Punkten; Karten, die in mehreren
    Vorgaengen stehen, verbinden die Linien."""
    rows = conn.execute(
        "SELECT v.id, v.name, v.kategorie, x.id, x.aufgabe_id, "
        "coalesce(d.datum, e.empfangen::date, a.erstellt::date, x.datum), "
        "CASE WHEN x.aufgabe_id IS NULL THEN x.titel ELSE coalesce(d.titel, e.titel, a.titel) END, "
        "CASE WHEN x.aufgabe_id IS NULL THEN x.art WHEN a.paperless_id IS NOT NULL THEN 'brief' "
        "WHEN e.art IS NOT NULL THEN e.art ELSE 'aufgabe' END, a.status "
        "FROM vorgang v JOIN vorgang_eintrag x ON x.vorgang_id = v.id "
        "LEFT JOIN aufgabe a ON a.id = x.aufgabe_id "
        "LEFT JOIN dokument d ON d.paperless_id = a.paperless_id "
        "LEFT JOIN eintrag e ON e.id = a.eintrag_id WHERE v.status = 'aktiv' "
        "ORDER BY 6, x.id").fetchall()
    lanes: dict[int, dict] = {}
    for thread_id, name, category, entry_id, task_id, day, title, source, status in rows:
        lane = lanes.setdefault(thread_id, {"id": thread_id, "name": name,
                                            "kategorie": category, "punkte": []})
        lane["punkte"].append({"id": entry_id, "aufgabe_id": task_id,
                               "datum": day.isoformat() if day else None, "titel": title,
                               "quelle": source, "offen": status in ("offen", "angenommen", "spaeter")})
    return {"vorgaenge": sorted(lanes.values(),
                                key=lambda lane: lane["punkte"][0]["datum"] or "")}


def open_tasks(conn: psycopg.Connection, thread_id: int) -> list[dict]:
    """Was in diesem Vorgang offen ist, in der Form von /api/aufgaben: Karten im Eingang, angenommene und zurueckgestellte
    Aufgaben, nach Frist (ohne Frist zuletzt). Fuer die Uebersicht oben im Vorgang."""
    from . import aufgaben
    rows = aufgaben._rows(conn, "a.status IN ('offen', 'angenommen', 'spaeter') AND a.id IN "
                                "(SELECT aufgabe_id FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id IS NOT NULL)", (thread_id,))
    return sorted(rows, key=lambda t: (t.get("faellig") or t.get("geplant") or "9999-12-31", t["id"]))
