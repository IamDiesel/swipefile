"""Einheitliche Adressen fuer alles, was BrainManager kennt, und Verknuepfungen dazwischen.

Jedes Artefakt hat eine Adresse aus Art und Nummer: brief:412, mail:88, aufgabe:901, vertrag:7,
vorgang:3, termin:15. Die Nummern gibt es schon (ein Brief traegt seine Paperless-Nummer); die Adresse macht sie
ueber alle Arten hinweg eindeutig und lesbar, fuer dich, fuer die KI und fuer Claude ueber MCP.

Eine Verknuepfung sagt "A gehoert zu B". Damit kann jedes Artefakt an einem Vorgang haengen, auch ein
Vertrag oder ein einzelnes Schreiben eines Vertrags, ohne dass es dafuer je eine eigene Tabelle braucht.
Die aelteren Sonderwege (Karte im Vorgang, Schreiben am Vertrag) bleiben daneben bestehen.

Termine liegen im Kalender, nicht hier. Damit sie trotzdem eine Adresse haben, merkt sich BrainManager
jeden Termin, den es im Kalender gesehen hat (Titel, Beginn, Ort). Zu jeder Adresse lassen sich
Kommentare schreiben; sie bleiben auf diesem Rechner.
"""

from __future__ import annotations

import re
from typing import Any

import psycopg

SCHEMA = """
CREATE TABLE IF NOT EXISTS verknuepfung (
    id       serial PRIMARY KEY,
    von      text NOT NULL,
    zu       text NOT NULL,
    von_hand boolean NOT NULL DEFAULT true,
    erstellt timestamptz NOT NULL DEFAULT now(),
    UNIQUE (von, zu)
);
CREATE INDEX IF NOT EXISTS verknuepfung_zu ON verknuepfung (zu);
CREATE TABLE IF NOT EXISTS termin (
    id         serial PRIMARY KEY,
    schluessel text NOT NULL UNIQUE,
    titel      text NOT NULL DEFAULT '',
    beginn     text NOT NULL DEFAULT '',
    ganztaegig boolean NOT NULL DEFAULT false,
    ort        text NOT NULL DEFAULT '',
    kalender   text NOT NULL DEFAULT '',
    gesehen    timestamptz NOT NULL DEFAULT now()
);
-- Termine liegen lokal als Abbild des Kalenders: mit Ende, Beschreibung und dem, was zum Zurueckschreiben noetig ist
ALTER TABLE termin ADD COLUMN IF NOT EXISTS ende text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS beschreibung text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS kalender_id text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS uid text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS href text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS etag text NOT NULL DEFAULT '';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS serie boolean NOT NULL DEFAULT false;
ALTER TABLE termin ADD COLUMN IF NOT EXISTS stand text NOT NULL DEFAULT 'aktiv';
ALTER TABLE termin ADD COLUMN IF NOT EXISTS abgeglichen timestamptz;
CREATE INDEX IF NOT EXISTS termin_beginn ON termin (beginn);
-- Fristen aus abgelegten Schreiben, die du als erledigt abgehakt hast (sonst stuenden sie jedes Jahr wieder da)
CREATE TABLE IF NOT EXISTS frist_erledigt (
    adresse text NOT NULL,
    tag     date NOT NULL,
    zeit    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (adresse, tag)
);
CREATE TABLE IF NOT EXISTS kalender_abgleich (
    kalender_id text PRIMARY KEY,
    name        text NOT NULL DEFAULT '',
    zeit        timestamptz,
    fehler      text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS kommentar (
    id       serial PRIMARY KEY,
    adresse  text NOT NULL,
    text     text NOT NULL,
    nutzer   text NOT NULL DEFAULT '',
    erstellt timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS kommentar_adresse ON kommentar (adresse, id);
"""

KINDS = ("brief", "mail", "eintrag", "aufgabe", "vertrag", "vorgang", "termin", "wissen", "zahlung", "splitwise", "notiz")
NAMES = {"brief": "Brief", "mail": "E-Mail", "eintrag": "Eintrag", "aufgabe": "Aufgabe", "vertrag": "Vertrag", "vorgang": "Vorgang",
         "termin": "Termin", "wissen": "Wissen", "zahlung": "Zahlung", "splitwise": "Splitwise-Karte", "notiz": "Notiz"}
PATTERN = re.compile(r"^(brief|mail|eintrag|aufgabe|vertrag|vorgang|termin|wissen|zahlung|splitwise|notiz):([1-9][0-9]{0,9})$")
IN_TEXT = re.compile(r"(?<![\w:])(brief|mail|eintrag|aufgabe|vertrag|vorgang|termin|wissen|zahlung|splitwise|notiz):([1-9][0-9]{0,9})(?![\w:])", re.IGNORECASE)
COMMENT_CHARS = 2000
NOTE_CHARS = 3000      # so viel einer Notiz bekommt das Modell im Gespraech zu sehen


def find_all(text: str, limit: int = 6) -> list[str]:
    """Die Adressen, die in einem Text genannt sind, in ihrer Reihenfolge und ohne Doppelte."""
    return list(dict.fromkeys(f"{kind.lower()}:{int(ref)}" for kind, ref in IN_TEXT.findall(text or "")))[:limit]


def event_key(event: dict[str, Any]) -> str:
    """Woran ein Termin wiedererkannt wird: an seiner Kennung im Kalender und dem Tag (ein Serientermin
    hat je Tag dieselbe Kennung). Ohne Kennung an Titel und Beginn."""
    uid, begin = str(event.get("uid") or "").strip(), str(event.get("beginn") or "")
    return f"{uid}|{begin[:10]}"[:300] if uid else f"ohne|{event.get('titel') or ''}|{begin}"[:300]


def register_events(conn: psycopg.Connection, events: list[dict[str, Any]], synced: Any = None) -> None:
    """Merkt sich die Termine aus dem Kalender und traegt an jedem seine Adresse ein. Was der Kalender liefert,
    wird dabei aufgefrischt; Verknuepfungen und Kommentare bleiben an der Adresse.

    Ein einzelner Termin (kein Serientermin), der auf einen anderen Tag verschoben wurde, bleibt derselbe: Er wird an
    seiner Kennung im Kalender wiedererkannt und behaelt Adresse, Kommentare und Zuordnungen. synced: Zeitpunkt des
    Abgleichs, an dem diese Termine gesehen wurden."""
    for event in events:
        key, uid, calendar = event_key(event), str(event.get("uid") or "")[:300], str(event.get("kalender_id") or "")[:200]
        values = (key, str(event.get("titel") or "")[:300], str(event.get("beginn") or "")[:32], str(event.get("ende") or "")[:32],
                  bool(event.get("ganztaegig")), str(event.get("ort") or "")[:300], str(event.get("beschreibung") or "")[:4000],
                  str(event.get("kalender") or "")[:120], calendar, uid, str(event.get("href") or "")[:1000], str(event.get("etag") or "")[:300],
                  bool(event.get("serie")), synced)
        row = conn.execute("SELECT id FROM termin WHERE schluessel = %s", (key,)).fetchone()
        if not row and uid and calendar and not event.get("serie"):
            row = conn.execute("SELECT id FROM termin WHERE uid = %s AND kalender_id = %s AND NOT serie ORDER BY id LIMIT 1", (uid, calendar)).fetchone()
        if row:
            conn.execute("UPDATE termin SET schluessel = %s, titel = %s, beginn = %s, ende = %s, ganztaegig = %s, ort = %s, beschreibung = %s, kalender = %s, "
                         "kalender_id = %s, uid = %s, href = %s, etag = %s, serie = %s, abgeglichen = coalesce(%s, abgeglichen), stand = 'aktiv', gesehen = now() "
                         "WHERE id = %s", (*values, row[0]))
        else:
            row = conn.execute("INSERT INTO termin (schluessel, titel, beginn, ende, ganztaegig, ort, beschreibung, kalender, kalender_id, uid, href, etag, serie, abgeglichen) "
                               "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id", values).fetchone()
        event["adresse"] = make("termin", row[0])
    conn.commit()


def make(kind: str, ref: int) -> str:
    if kind not in KINDS:
        raise ValueError(f"Unbekannte Art: {kind}")
    return f"{kind}:{int(ref)}"


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
BY_UUID = (("zahlung", "zahlung"), ("splitwise", "splitwise_karte"))   # Arten, die eine UUID tragen, und ihre Tabelle


def from_uuid(conn: psycopg.Connection, text: Any) -> str | None:
    """Die Adresse zu einer UUID (Zahlungen und Splitwise-Karten tragen eine). None, wenn es keine UUID ist oder
    niemand sie traegt."""
    value = str(text or "").strip().lower()
    if not UUID.match(value):
        return None
    for kind, table in BY_UUID:
        if conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is None:
            continue
        row = conn.execute(f"SELECT id FROM {table} WHERE uuid = %s", (value,)).fetchone()
        if row:
            return make(kind, row[0])
    return None


def resolve(conn: psycopg.Connection, text: Any) -> str:
    """Eine Adresse wie zahlung:17 oder eine UUID, als Adresse. Unbekannte UUIDs und alles andere bleiben, wie sie
    sind; parse meldet dann den Fehler."""
    return from_uuid(conn, text) or str(text or "").strip()


def parse(address: Any) -> tuple[str, int]:
    match = PATTERN.match(str(address or "").strip().lower())
    if not match:
        raise ValueError(f"Keine gültige Adresse: {address!r}. Erwartet wird z. B. brief:412 oder vorgang:3.")
    return match.group(1), int(match.group(2))


def of_task(task: dict[str, Any]) -> str:
    """Die Adresse dessen, worum es bei einer Karte geht: der Brief, die Mail, sonst die Aufgabe selbst."""
    if task.get("dokument_id"):
        return make("brief", task["dokument_id"])
    if task.get("eintrag_id"):
        return make("mail" if (task.get("quelle") or "mail") == "mail" else "eintrag", task["eintrag_id"])
    return make("aufgabe", task.get("aufgabe_id") or task["id"])


def describe(conn: psycopg.Connection, address: str) -> dict[str, Any] | None:
    """Was hinter einer Adresse steht: Titel, Absender, Datum. None, wenn es das nicht (mehr) gibt. Statt der
    Adresse geht bei Zahlungen und Splitwise-Karten auch die UUID."""
    kind, ref = parse(resolve(conn, address))
    base = {"adresse": make(kind, ref), "art": kind, "art_name": NAMES[kind], "nummer": ref,
            "titel": "", "absender": "", "datum": None, "dokument_id": None, "eintrag_id": None, "vertrag_id": None}
    if kind == "brief":
        row = conn.execute("SELECT titel, absender, datum FROM dokument WHERE paperless_id = %s", (ref,)).fetchone()
        extra = {"dokument_id": ref}
    elif kind in ("mail", "eintrag"):
        row = conn.execute("SELECT titel, absender, empfangen::date FROM eintrag WHERE id = %s", (ref,)).fetchone()
        extra = {"eintrag_id": ref}
    elif kind == "aufgabe":
        row = conn.execute("SELECT titel, '', coalesce(faellig, erstellt::date) FROM aufgabe WHERE id = %s", (ref,)).fetchone()
        extra = {}
    elif kind == "vertrag":
        row = conn.execute("SELECT name, anbieter, coalesce(stand, erstellt::date) FROM vertrag WHERE id = %s", (ref,)).fetchone()
        extra = {"vertrag_id": ref}
    elif kind == "wissen":   # ein Eintrag im Wissensspeicher: Thema als Titel, der Satz als Auszug
        found = conn.execute("SELECT thema, text, erstellt::date, ort, status FROM wissen WHERE id = %s", (ref,)).fetchone()
        if not found:
            return None
        return {**base, "titel": found[0] or "Wissen", "datum": found[2].isoformat() if found[2] else None, "auszug": found[1], "ort": found[3], "stand": found[4]}
    elif kind == "zahlung":   # eine Buchung aus dem Kontoauszug
        from . import zahlungen
        try:
            row = zahlungen.get(conn, ref)
        except LookupError:
            return None
        sign = "−" if row["richtung"] == "ab" else "+"
        return {**base, "titel": zahlungen.title(row), "absender": row["empfaenger"], "datum": row["datum"].isoformat(),
                "betrag": f"{sign}{row['betrag']:.2f} {row['waehrung']}", "uuid": str(row["uuid"]), "auszug": row["zweck"],
                "richtung": row["richtung"], "von_hand": row.get("quelle") == "manuell"}
    elif kind == "splitwise":   # eine Splitwise-Karte zu einer Zahlung
        from . import splitwisekarten
        try:
            row = splitwisekarten.get(conn, ref)
        except LookupError:
            return None
        return {**base, "titel": row["beschreibung"] or "Splitwise-Karte", "absender": row["empfaenger"], "datum": row["datum"].isoformat(),
                "betrag": f"{row['betrag']:.2f} {row['waehrung']}", "uuid": str(row["uuid"]), "stand": row["stand"],
                "zahlung": f"zahlung:{row['zahlung_id']}"}
    elif kind == "notiz":   # von Hand geschrieben, steht in der Zeitleiste eines Vorgangs (auch "Ergebnis" und "Termin" von Hand)
        found = conn.execute("SELECT x.titel, v.name, x.datum, x.text, v.id, x.art FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
                             "WHERE x.id = %s AND x.aufgabe_id IS NULL AND x.vertrag_id IS NULL", (ref,)).fetchone()
        if not found:
            return None
        words = " ".join((found[3] or "").split())
        return {**base, "titel": found[0] or words[:60] or "Notiz", "absender": found[1], "datum": found[2].isoformat() if found[2] else None,
                "auszug": words[:300], "vorgang": make("vorgang", found[4]), "eintragsart": found[5]}
    elif kind == "termin":
        found = conn.execute("SELECT titel, ort, beginn, ganztaegig, kalender FROM termin WHERE id = %s", (ref,)).fetchone()
        if not found:
            return None
        return {**base, "titel": found[0], "absender": found[1], "datum": found[2][:10] or None, "beginn": found[2],
                "ganztaegig": found[3], "ort": found[1], "kalender": found[4]}
    else:
        row = conn.execute("SELECT name, kategorie, erstellt::date FROM vorgang WHERE id = %s", (ref,)).fetchone()
        extra = {}
    if not row:
        return None
    return {**base, **extra, "titel": row[0] or "", "absender": row[1] or "", "datum": row[2].isoformat() if row[2] else None}


def link(conn: psycopg.Connection, source: str, target: str, by_hand: bool = True) -> int:
    """Haelt fest, dass source zu target gehoert. Beide muessen existieren. Gibt die Nummer der
    Verknuepfung zurueck (die vorhandene, wenn es sie schon gibt)."""
    source, target = make(*parse(source)), make(*parse(target))
    if source == target:
        raise ValueError("Ein Artefakt kann nicht an sich selbst hängen.")
    for address in (source, target):
        if describe(conn, address) is None:
            raise LookupError(f"{address} gibt es nicht.")
    row = conn.execute(
        "INSERT INTO verknuepfung (von, zu, von_hand) VALUES (%s, %s, %s) ON CONFLICT (von, zu) DO UPDATE SET von = EXCLUDED.von "
        "RETURNING id", (source, target, by_hand)).fetchone()
    conn.commit()
    return row[0]


def unlink(conn: psycopg.Connection, link_id: int) -> None:
    if not conn.execute("DELETE FROM verknuepfung WHERE id = %s", (link_id,)).rowcount:
        conn.rollback()
        raise LookupError("Diese Verknüpfung gibt es nicht mehr.")
    conn.commit()


def linked_to(conn: psycopg.Connection, target: str) -> list[dict[str, Any]]:
    """Alles, was an target haengt, mit Titel und Datum. Was es nicht mehr gibt, faellt weg."""
    target = make(*parse(target))
    found = []
    for link_id, source in conn.execute("SELECT id, von FROM verknuepfung WHERE zu = %s ORDER BY id", (target,)).fetchall():
        item = describe(conn, source)
        if item:
            found.append({**item, "verknuepfung_id": link_id})
    return found


def targets_of(conn: psycopg.Connection, source: str) -> list[dict[str, Any]]:
    """Woran source haengt."""
    source = make(*parse(source))
    found = []
    for link_id, target in conn.execute("SELECT id, zu FROM verknuepfung WHERE von = %s ORDER BY id", (source,)).fetchall():
        item = describe(conn, target)
        if item:
            found.append({**item, "verknuepfung_id": link_id})
    return found


def link_counts(conn: psycopg.Connection, targets: list[str]) -> dict[str, int]:
    """Wie viel an jedem Ziel haengt (ueber eine Verknuepfung)."""
    found = [target for target in targets if target]
    if not found:
        return {}
    return dict(conn.execute("SELECT zu, count(*) FROM verknuepfung WHERE zu = ANY(%s) GROUP BY 1", (found,)).fetchall())


def links_of_many(conn: psycopg.Connection, sources: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Woran mehrere Artefakte haengen, je Adresse: fuer Listen, die das an jeder Zeile zeigen."""
    found = [source for source in sources if source]
    out: dict[str, list[dict[str, Any]]] = {}
    if not found:
        return out
    for source, target in conn.execute("SELECT von, zu FROM verknuepfung WHERE von = ANY(%s) ORDER BY id", (found,)).fetchall():
        item = describe(conn, target)
        if item:
            out.setdefault(source, []).append({"adresse": item["adresse"], "art": item["art"], "art_name": item["art_name"], "titel": item["titel"]})
    return out


def events(conn: psycopg.Connection, *, words: tuple[str, ...] = (), since: str = "", limit: int = 80) -> list[dict[str, Any]]:
    """Die Termine, die BrainManager aus dem Kalender kennt, ab dem Tag since (JJJJ-MM-TT), frueheste zuerst.
    Zum Aussuchen, wenn etwas an einen Termin gehaengt wird."""
    where, params = ["beginn >= %s", "stand = 'aktiv'"], [since]
    for word in words:
        where.append("(titel || ' ' || ort) ILIKE %s")
        params.append(f"%{word}%")
    rows = conn.execute(f"SELECT id, titel, beginn, ganztaegig, ort, kalender FROM termin WHERE {' AND '.join(where)} "
                        "ORDER BY beginn, id LIMIT %s", (*params, max(1, min(limit, 300)))).fetchall()
    return [{"adresse": make("termin", r[0]), "titel": r[1], "beginn": r[2], "datum": r[2][:10] or None, "ganztaegig": r[3],
             "ort": r[4], "kalender": r[5]} for r in rows]


def forget(conn: psycopg.Connection, address: str) -> None:
    """Ein Artefakt gibt es nicht mehr: seine Verknuepfungen auch nicht."""
    address = make(*parse(address))
    conn.execute("DELETE FROM verknuepfung WHERE von = %s OR zu = %s", (address, address))


def comment(conn: psycopg.Connection, address: str, text: str, user: str = "") -> dict[str, Any]:
    """Ein Kommentar zu irgendeinem Artefakt: eine Notiz zum Termin, zum Brief, zum Vertrag."""
    address = make(*parse(address))
    text = text.strip()[:COMMENT_CHARS]
    if not text:
        raise ValueError("Der Kommentar ist leer.")
    if describe(conn, address) is None:
        raise LookupError(f"{address} gibt es nicht.")
    row = conn.execute("INSERT INTO kommentar (adresse, text, nutzer) VALUES (%s, %s, %s) RETURNING id, erstellt",
                       (address, text, user[:80])).fetchone()
    conn.commit()
    return {"id": row[0], "text": text, "nutzer": user, "erstellt": row[1].isoformat()}


def comments(conn: psycopg.Connection, address: str) -> list[dict[str, Any]]:
    return [{"id": row[0], "text": row[1], "nutzer": row[2], "erstellt": row[3].isoformat()}
            for row in conn.execute("SELECT id, text, nutzer, erstellt FROM kommentar WHERE adresse = %s ORDER BY id",
                                    (make(*parse(address)),)).fetchall()]


def comment_counts(conn: psycopg.Connection, addresses: list[str]) -> dict[str, int]:
    found = [address for address in addresses if address]
    if not found:
        return {}
    return dict(conn.execute("SELECT adresse, count(*) FROM kommentar WHERE adresse = ANY(%s) GROUP BY 1", (found,)).fetchall())


def uncomment(conn: psycopg.Connection, comment_id: int) -> None:
    if not conn.execute("DELETE FROM kommentar WHERE id = %s", (comment_id,)).rowcount:
        conn.rollback()
        raise LookupError("Diesen Kommentar gibt es nicht mehr.")
    conn.commit()


def detail(conn: psycopg.Connection, address: str) -> str:
    """Ein Artefakt in ein paar Zeilen, fuer das Gespraech mit einem lokalen Modell: was es ist, was
    drinsteht, woran es haengt, was du dazu notiert hast. "" wenn es das nicht gibt."""
    item = describe(conn, address)
    if item is None:
        return ""
    kind, ref = item["art"], item["nummer"]
    body = ""
    if kind == "brief":
        row = conn.execute("SELECT coalesce(kategorie, ''), coalesce(dokumenttyp, ''), coalesce(kurzfassung, '') FROM dokument WHERE paperless_id = %s", (ref,)).fetchone()
        body = " | ".join(part for part in (row[1], row[0]) if part) + f"\n  Kurzfassung: {' '.join(row[2].split())[:400] or '-'}"
    elif kind in ("mail", "eintrag"):
        row = conn.execute("SELECT left(text, 500) FROM eintrag WHERE id = %s", (ref,)).fetchone()
        body = f"\n  Anfang: {' '.join((row[0] or '-').split())}"
    elif kind == "aufgabe":
        row = conn.execute("SELECT status, faellig, coalesce(notiz, '') FROM aufgabe WHERE id = %s", (ref,)).fetchone()
        body = f"Stand {row[0]}" + (f", fällig {row[1].isoformat()}" if row[1] else "") + (f"\n  Notiz: {' '.join(row[2].split())[:300]}" if row[2] else "")
    elif kind == "vertrag":
        row = conn.execute("SELECT status, betrag_eur, turnus, laufzeit_ende FROM vertrag WHERE id = %s", (ref,)).fetchone()
        body = ", ".join(part for part in (row[0], f"{float(row[1]):.2f} EUR {row[2]}".strip() if row[1] else "", f"läuft bis {row[3].isoformat()}" if row[3] else "") if part)
    elif kind == "vorgang":
        row = conn.execute("SELECT status, beschreibung, (SELECT count(*) FROM vorgang_eintrag x WHERE x.vorgang_id = v.id) FROM vorgang v WHERE id = %s", (ref,)).fetchone()
        body = f"{row[0]}, {row[2]} Einträge" + (f"\n  {row[1][:300]}" if row[1] else "")
        own = conn.execute("SELECT id, titel FROM vorgang_eintrag WHERE vorgang_id = %s AND aufgabe_id IS NULL AND vertrag_id IS NULL "
                           "ORDER BY datum DESC, id DESC LIMIT 12", (ref,)).fetchall()
        if own:   # deine Notizen im Vorgang: mit Adresse, damit das Modell (oder du) gezielt nachfragen kann
            body += "\n  Notizen: " + ", ".join(f"notiz:{note_id} „{title or 'ohne Titel'}“" for note_id, title in own)
    elif kind == "wissen":
        body = f"\n  Text: {' '.join((item['auszug'] or '').split())[:500]}"
    elif kind == "notiz":   # deine eigene Notiz: im Gespraech in voller Laenge, soweit sie ins Fenster des Modells passt
        row = conn.execute("SELECT text FROM vorgang_eintrag WHERE id = %s", (ref,)).fetchone()
        body = f"im Vorgang „{item['absender']}“\n  Text: {' '.join((row[0] or '-').split())[:NOTE_CHARS]}"
    elif kind == "zahlung":
        from . import zahlungen
        body = "\n  " + zahlungen.describe_line(zahlungen.get(conn, ref)) + f"\n  UUID: {item['uuid']}"
    elif kind == "splitwise":
        from . import splitwisekarten
        body = "\n  " + splitwisekarten.describe_line(splitwisekarten.get(conn, ref)) + f"\n  UUID: {item['uuid']}"
    elif kind == "termin":
        body = (item["beginn"][11:16] + " Uhr" if not item["ganztaegig"] and len(item["beginn"]) > 11 else "ganztägig") + (f", Kalender {item['kalender']}" if item["kalender"] else "")
    head = " | ".join(str(part) for part in (item["adresse"], item["art_name"], item["titel"], item["absender"], item["datum"]) if part)
    lines = [f"- {head}" + (f" | {body}" if body and not body.startswith("\n") else body)]
    hangs = [target["adresse"] + " " + target["titel"] for target in targets_of(conn, address)]
    if hangs:
        lines.append("  Hängt an: " + "; ".join(hangs)[:300])
    notes = [note["text"] for note in comments(conn, address)]
    if notes:
        lines.append("  Kommentare des Nutzers: " + " / ".join(" ".join(note.split()) for note in notes)[:600])
    return "\n".join(lines)
