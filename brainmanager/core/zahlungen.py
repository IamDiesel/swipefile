"""Zahlungen aus dem Kontoauszug: einlesen, ablegen, ergaenzen, finden.

Du laedst den CSV-Export deines Kontos hoch (z. B. aus dem Online-Banking der BW-Bank). Jede gebuchte Buchung wird
eine Zahlung, Abbuchungen wie Eingaenge; noch nicht gebuchte (vorgemerkte) Umsaetze nicht. Wer denselben Zeitraum
zweimal hochlaedt, bekommt keine Doppelten: Jede Buchung hat einen Schluessel aus Konto, Tag, Betrag, Empfaenger und
Verwendungszweck. Jede Zahlung hat eine UUID und eine Adresse (zahlung:17), ist durchsuchbar, haengt sich an
Vorgaenge, Vertraege, Termine und Aufgaben und erscheint im Graphen, sobald sie an etwas haengt.

Zu Amazon-Zahlungen sucht BrainManager die Bestellung in den Amazon-Mails (Produkte, Menge, Bestelldatum, siehe
core/amazon.py). Was davon nach Splitwise soll, entscheidest du auf den Splitwise-Karten (core/splitwisekarten.py).
Alles bleibt auf dem Rechner.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from . import amazon, datum
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS zahlung_import (
    id          serial PRIMARY KEY,
    datei       text NOT NULL DEFAULT '',
    zeit        timestamptz NOT NULL DEFAULT now(),
    neu         integer NOT NULL DEFAULT 0,
    doppelt     integer NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS zahlung (
    id             serial PRIMARY KEY,
    schluessel     text NOT NULL UNIQUE,
    import_id      integer REFERENCES zahlung_import ON DELETE SET NULL,
    quelle         text NOT NULL DEFAULT 'csv',
    konto          text NOT NULL DEFAULT '',
    datum          date NOT NULL,
    betrag         numeric(12,2) NOT NULL,          -- immer positiv; die Richtung steht in "richtung"
    waehrung       text NOT NULL DEFAULT 'EUR',
    empfaenger     text NOT NULL DEFAULT '',
    empfaenger_key text NOT NULL DEFAULT '',
    iban           text NOT NULL DEFAULT '',
    zweck          text NOT NULL DEFAULT '',
    buchungstext   text NOT NULL DEFAULT '',
    stand          text NOT NULL DEFAULT 'offen',   -- frueher fuer das Teilen; das steht jetzt an der Splitwise-Karte
    beschreibung   text NOT NULL DEFAULT '',
    partner_anteil numeric(12,2),
    splitwise_id   bigint,
    importiert     timestamptz NOT NULL DEFAULT now(),
    entschieden    timestamptz
);
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS aufteilung jsonb;
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS anteile jsonb;
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS ziel text NOT NULL DEFAULT '';
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS bestellung jsonb;   -- was die Mails zur Bestellung sagen (Amazon)
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS abgleich jsonb;
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS uuid uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE zahlung ADD COLUMN IF NOT EXISTS richtung text NOT NULL DEFAULT 'ab';   -- ab | ein
CREATE UNIQUE INDEX IF NOT EXISTS zahlung_uuid ON zahlung (uuid);
CREATE INDEX IF NOT EXISTS zahlung_datum ON zahlung (datum);
"""

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
CENT = Decimal("0.01")
ORDER_NO = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


@tabellen.once("zahlung_import", "zahlung")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


# ---- CSV lesen ------------------------------------------------------------------------------

class CsvError(ValueError):
    """Die Datei ist kein Kontoauszug, den BrainManager versteht."""


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)   # Abbuchungen und Eingaenge, Betrag immer positiv, dazu "richtung"
    incoming: int = 0                                 # davon Eingaenge
    pending: int = 0                                  # vorgemerkt, noch nicht gebucht
    unreadable: int = 0                               # Zeilen ohne lesbaren Tag oder Betrag
    columns: dict[str, str] = field(default_factory=dict)   # Feld -> Spaltenname in der Datei


def _norm(text: str) -> str:
    text = (text or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text)


def _role(header: str) -> str | None:
    """Welches Feld eine Spalte ist, nach ihrem Namen in der Kopfzeile."""
    h = _norm(header)
    if not h:
        return None
    if h in ("auftragskonto", "konto", "kontoiban", "ibanauftragskonto", "eigeneskonto"):
        return "konto"
    if h in ("buchungstag", "buchungsdatum", "datum", "buchung", "buchungstagdatum"):
        return "datum"
    if h in ("valutadatum", "valuta", "wertstellung", "wertstellungsdatum", "wert"):
        return "valuta"
    if h in ("soll", "sollbetrag", "ausgang", "belastung"):
        return "soll"
    if h in ("haben", "habenbetrag", "eingang", "gutschrift"):
        return "haben"
    if h in ("sh", "sollhaben", "sollhabenkennzeichen", "kennzeichen"):
        return "sh"
    if (h.startswith("betrag") or h.startswith("umsatz")) and not h.startswith(("umsatzart", "umsatztyp")):
        return "betrag"
    if "iban" in h or "kontonummer" in h:
        return "iban"
    if "bic" in h or "swift" in h or "bankleitzahl" in h or h == "blz":
        return None
    if "verwendungszweck" in h or h == "zweck":
        return "zweck"
    if h in ("buchungstext", "umsatzart", "umsatztyp", "vorgang", "buchungsart", "transaktionstyp"):
        return "buchungstext"
    if "beguenstigt" in h or "empfaenger" in h or "zahlungsbeteiligter" in h or h in ("name", "namegegenkonto", "gegenpartei"):
        return "empfaenger"
    if "zahlungspflichtig" in h or "auftraggeber" in h:
        return "zahler"   # bei manchen Banken eine eigene Spalte; bei einer Abbuchung steht dort meist man selbst
    if h in ("waehrung", "whrg", "currency"):
        return "waehrung"
    if "glaeubiger" in h:
        return "glaeubiger"
    if "mandat" in h:
        return "mandat"
    if "kundenreferenz" in h or "endtoend" in h:
        return "referenz"
    if h in ("info", "status", "buchungsstatus"):
        return "info"
    return None


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:40])
    counts = {d: sample.count(d) for d in (";", "\t", ",", "|")}
    return max(counts, key=lambda d: (counts[d], d == ";"))


parse_date = datum.parse_bank   # Zellen eines Kontoauszugs (core/datum.py)


def parse_amount(text: str) -> Decimal | None:
    raw = (text or "").replace(" ", "").replace(" ", "").replace("EUR", "").replace("€", "").replace("+", "").strip()
    if not raw:
        return None
    negative = raw.startswith("-") or raw.endswith("-") or (raw.startswith("(") and raw.endswith(")"))
    raw = raw.strip("-()")
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".") if raw.rfind(",") > raw.rfind(".") else raw.replace(",", "")
    elif "," in raw:
        raw = raw.replace(",", ".")
    elif raw.count(".") == 1 and len(raw.split(".")[1]) == 3:
        raw = raw.replace(".", "")   # 1.234 ist ein Tausenderpunkt
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return -value if negative else value


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def recipient_key(name: str, iban: str = "") -> str:
    key = re.sub(r"\s+", " ", (name or "").strip().lower())
    return key or _norm(iban)


def parse_csv(data: bytes) -> Parsed:
    if len(data) > MAX_BYTES:
        raise CsvError("Die Datei ist größer als 5 MB. Bitte einen kürzeren Zeitraum exportieren.")
    text = _decode(data)
    if "\x00" in text:
        raise CsvError("Das ist keine Textdatei. Bitte den Kontoauszug als CSV exportieren.")
    reader = list(csv.reader(io.StringIO(text), delimiter=_delimiter(text)))
    header_at, roles = -1, {}
    for index, row in enumerate(reader[:60]):   # manche Banken schreiben ein paar Zeilen vor die Kopfzeile
        found: dict[str, int] = {}
        for col, name in enumerate(row):
            role = _role(name)
            if role and role not in found:
                found[role] = col
        if "datum" in found and ("betrag" in found or "soll" in found):
            header_at, roles = index, found
            break
    if header_at < 0:
        raise CsvError("In der Datei steht keine Kopfzeile mit Buchungstag und Betrag. Bitte im Online-Banking "
                       "den Umsatz-Export als CSV wählen (bei Sparkassen heißt er z. B. „CSV-CAMT“).")
    header = reader[header_at]
    parsed = Parsed(columns={role: header[col].strip() for role, col in roles.items()})
    for row in reader[header_at + 1:header_at + 1 + MAX_ROWS]:
        if not any(cell.strip() for cell in row):
            continue
        cell = lambda role: row[roles[role]].strip() if role in roles and roles[role] < len(row) else ""   # noqa: E731
        day = parse_date(cell("datum")) or parse_date(cell("valuta"))
        if "betrag" in roles:
            amount = parse_amount(cell("betrag"))
            if amount is not None and cell("sh").upper().startswith("S") and amount > 0:
                amount = -amount
        else:
            out, inn = parse_amount(cell("soll")), parse_amount(cell("haben"))
            amount = -abs(out) if out else (abs(inn) if inn else None)
        if day is None or amount is None:
            parsed.unreadable += 1
            continue
        if "vorgemerkt" in cell("info").lower() or "vorgemerkt" in cell("buchungstext").lower():
            parsed.pending += 1
            continue
        if amount == 0:
            parsed.unreadable += 1
            continue
        if amount > 0:
            parsed.incoming += 1
        parsed.rows.append({
            "konto": _clean(cell("konto")), "datum": day, "betrag": abs(amount).quantize(CENT), "richtung": "ab" if amount < 0 else "ein",
            "waehrung": (cell("waehrung") or "EUR").upper()[:3], "empfaenger": _clean(cell("empfaenger") or cell("zahler")),
            "iban": _clean(cell("iban")).replace(" ", ""), "zweck": _clean(cell("zweck")),
            "buchungstext": _clean(cell("buchungstext")), "mandat": cell("mandat"), "referenz": cell("referenz")})
    if not parsed.rows and not parsed.pending:
        raise CsvError("In der Datei steht keine Buchung, die BrainManager lesen kann.")
    return parsed


def _key(row: dict, occurrence: int) -> str:
    referenz = row["referenz"] if row["referenz"] and row["referenz"].upper() not in ("NOTPROVIDED", "NONREF") else ""
    base = "|".join([_norm(row["konto"]), row["datum"].isoformat(), str(row["betrag"]), recipient_key(row["empfaenger"], row["iban"]),
                     _norm(row["zweck"]), _norm(row["mandat"]), _norm(referenz)])
    if row.get("richtung") == "ein":   # Abbuchungen behalten ihren bisherigen Schluessel, damit nichts doppelt eingelesen wird
        base += "|ein"
    return hashlib.sha256(base.encode()).hexdigest()[:32] + f"#{occurrence}"


# ---- Quellen: welche Zahlungen ein Modul (vorerst Amazon) erkennt -------------------------------

def is_amazon(name: str, purpose: str) -> bool:
    text = f"{name} {purpose}".lower()
    return "amazon" in text or "amzn" in text


def is_klarna(name: str, purpose: str) -> bool:
    return "klarna" in f"{name} {purpose}".lower()


SOURCES = {"amazon": is_amazon}   # weitere Zahlungsquellen hier eintragen (z. B. Klarna, sobald es dafuer Bausteine gibt)
ACTIVE = ("amazon",)


def source_of(row: dict) -> str:
    """Welche eingeschaltete Quelle eine Abbuchung erkennt ("" fuer keine). Eingaenge gehoeren zu keiner."""
    if row.get("richtung", "ab") != "ab":
        return ""
    return next((name for name in ACTIVE if SOURCES[name](row.get("empfaenger", ""), row.get("zweck", ""))), "")


# ---- Speichern ------------------------------------------------------------------------------

def loose_key(day: date, amount: Any, direction: str, name: str, iban: str = "") -> tuple:
    """Woran dieselbe Buchung auch in einem anderen Exportformat zu erkennen ist: Tag, Betrag, Richtung und der Anfang
    des Empfaengers. Verwendungszweck, Mandat und Referenz fehlen bewusst: Die schreibt jedes Format anders."""
    return (day, Decimal(str(amount)).quantize(CENT), direction or "ab", (_norm(name) or _norm(iban))[:16])


def probable_duplicates(rows: list[dict], keys: list[str], known_keys: set[str], existing: dict[tuple, int]) -> set[int]:
    """Welche Zeilen (nach ihrer Stelle in rows) vermutlich schon da sind, obwohl ihr genauer Schluessel neu ist.
    Je Tag, Betrag und Empfaenger: Was schon in der Ablage liegt und in dieser Datei nicht genau wiedergefunden wurde,
    deckt ebenso viele der uebrigen Zeilen. So bleiben zwei echte Buchungen am selben Tag (zwei Bestellungen zu 9,99)
    zwei Buchungen, sobald die eine genau wiedererkannt ist."""
    exact: dict[tuple, int] = {}
    for row, key in zip(rows, keys):
        if key in known_keys:
            loose = loose_key(row["datum"], row["betrag"], row["richtung"], row["empfaenger"], row["iban"])
            exact[loose] = exact.get(loose, 0) + 1
    left = {loose: count - exact.get(loose, 0) for loose, count in existing.items()}
    out: set[int] = set()
    for index, (row, key) in enumerate(zip(rows, keys)):
        if key in known_keys:
            continue
        loose = loose_key(row["datum"], row["betrag"], row["richtung"], row["empfaenger"], row["iban"])
        if left.get(loose, 0) > 0:
            left[loose] -= 1
            out.add(index)
    return out


def import_csv(conn: psycopg.Connection, filename: str, data: bytes, force: bool = False) -> dict[str, Any]:
    """Liest einen Kontoauszug ein. Was schon da ist, wird uebergangen: genau gleiche Buchungen ("doppelt") und solche,
    die nach Tag, Betrag und Empfaenger schon in der Ablage liegen, etwa aus einem anderen Exportformat ("vermutlich
    doppelt"). force: die vermutlich doppelten trotzdem einlesen."""
    parsed = parse_csv(data)
    seen: dict[str, int] = {}
    keys = []
    for row in parsed.rows:
        base = _key(row, 0)[:-2]
        seen[base] = seen.get(base, 0) + 1   # zwei gleiche Kaffees am selben Tag sind zwei Buchungen
        keys.append(_key(row, seen[base]))
    known = {r[0] for r in conn.execute("SELECT schluessel FROM zahlung WHERE schluessel = ANY(%s)", (keys,)).fetchall()} if keys else set()
    likely: set[int] = set()
    if parsed.rows and not force:
        days = [row["datum"] for row in parsed.rows]
        existing: dict[tuple, int] = {}
        for day, amount, direction, name, iban in conn.execute(
                "SELECT datum, betrag, richtung, empfaenger, iban FROM zahlung WHERE datum BETWEEN %s AND %s", (min(days), max(days))).fetchall():
            loose = loose_key(day, amount, direction, name, iban)
            existing[loose] = existing.get(loose, 0) + 1
        likely = probable_duplicates(parsed.rows, keys, known, existing)
    import_id = conn.execute("INSERT INTO zahlung_import (datei) VALUES (%s) RETURNING id", (filename[:200],)).fetchone()[0]
    new = double = 0
    sources: dict[str, int] = {}
    examples = []
    for index, (row, key) in enumerate(zip(parsed.rows, keys)):
        if index in likely:
            if len(examples) < 5:
                examples.append({"datum": row["datum"].isoformat(), "betrag": f"{row['betrag']:.2f}", "richtung": row["richtung"], "empfaenger": row["empfaenger"]})
            continue
        source = source_of(row)
        inserted = conn.execute(
            "INSERT INTO zahlung (schluessel, import_id, konto, datum, betrag, richtung, waehrung, empfaenger, empfaenger_key, iban, zweck, "
            "buchungstext, beschreibung, quelle) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (schluessel) DO NOTHING RETURNING id",
            (key, import_id, row["konto"], row["datum"], row["betrag"], row["richtung"], row["waehrung"], row["empfaenger"],
             recipient_key(row["empfaenger"], row["iban"]), row["iban"], row["zweck"], row["buchungstext"], default_description(row), source or "csv")).fetchone()
        if not inserted:
            double += 1
            continue
        new += 1
        if source:
            sources[source] = sources.get(source, 0) + 1
    if new:
        conn.execute("UPDATE zahlung_import SET neu = %s, doppelt = %s WHERE id = %s", (new, double + len(likely), import_id))
    else:   # nichts Neues: kein Eintrag in der Liste der Importe
        conn.execute("DELETE FROM zahlung_import WHERE id = %s", (import_id,))
        import_id = None
    conn.commit()
    enrich(conn)
    span = [r["datum"] for r in parsed.rows]
    return {"id": import_id, "neu": new, "doppelt": double, "vermutlich_doppelt": len(likely), "vermutlich_beispiele": examples,
            "eingaenge": sum(1 for index, row in enumerate(parsed.rows) if row["richtung"] == "ein" and index not in likely and keys[index] not in known),
            "quellen": sources, "vorgemerkt": parsed.pending, "unlesbar": parsed.unreadable, "spalten": parsed.columns,
            "von": min(span).isoformat() if span else None, "bis": max(span).isoformat() if span else None}


MANUAL = "manuell"   # Quelle einer von Hand (oder auf Zuruf von der KI) eingetragenen Zahlung, z. B. bar bezahlt


def add_manual(conn: psycopg.Connection, day: Any, amount: Any, recipient: str, purpose: str = "", direction: str = "ab") -> dict:
    """Traegt eine Zahlung ein, die nicht im Kontoauszug steht, z. B. eine Barzahlung vom Kassenzettel."""
    if isinstance(day, str):
        day = parse_date(day)
    if not isinstance(day, date):
        raise ValueError("Das Datum fehlt oder ist nicht lesbar.")
    if day > date.today() + timedelta(days=1) or day.year < 2000:
        raise ValueError("Das Datum liegt in der Zukunft oder zu weit zurück.")
    value = amount if isinstance(amount, Decimal) else parse_amount(str(amount).replace("€", "").replace("EUR", "").strip())
    if value is None:
        raise ValueError("Der Betrag fehlt oder ist keine Zahl.")
    value = abs(value).quantize(CENT, rounding=ROUND_HALF_UP)
    if not Decimal("0") < value <= Decimal("1000000"):
        raise ValueError("Der Betrag muss größer als 0 sein.")
    recipient, purpose = _clean(recipient)[:140], _clean(purpose)[:400]
    if not recipient and not purpose:
        raise ValueError("Bitte angeben, bei wem oder wofür bezahlt wurde.")
    if direction not in ("ab", "ein"):
        raise ValueError("Unbekannte Richtung.")
    row = {"empfaenger": recipient, "zweck": purpose, "richtung": direction, "quelle": MANUAL, "bestellung": None}
    new_id = conn.execute(
        "INSERT INTO zahlung (schluessel, quelle, datum, betrag, richtung, empfaenger, empfaenger_key, zweck, buchungstext, beschreibung) "
        "VALUES ('manuell-' || gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, '', %s) RETURNING id",
        (MANUAL, day, value, direction, recipient, recipient_key(recipient), purpose, default_description(row))).fetchone()[0]
    conn.commit()
    return get(conn, new_id)


def delete_manual(conn: psycopg.Connection, ref: int | str) -> None:
    """Loescht eine von Hand eingetragene Zahlung samt ihrer offenen Karte. Zahlungen aus dem Kontoauszug nimmst du
    ueber ihren Import zurueck; eine, die in Splitwise steht oder an etwas haengt, bleibt."""
    row = get(conn, ref)
    if row["quelle"] != MANUAL:
        raise ValueError("Nur von Hand eingetragene Zahlungen lassen sich löschen. Zahlungen aus dem Kontoauszug nimmst du über „Letzte Importe“ zurück.")
    has = lambda table: bool(conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0])
    own = [f"zahlung:{row['id']}"]
    if has("splitwise_karte"):
        for card_id, state in conn.execute("SELECT id, stand FROM splitwise_karte WHERE zahlung_id = %s", (row["id"],)).fetchall():
            if state == "geteilt":
                raise ValueError("Diese Zahlung ist in Splitwise eingetragen und bleibt deshalb.")
            own.append(f"splitwise:{card_id}")
    if has("verknuepfung"):
        conn.execute("DELETE FROM verknuepfung WHERE von = ANY(%s) OR zu = ANY(%s)", (own, own))
    if has("kommentar"):
        conn.execute("DELETE FROM kommentar WHERE adresse = ANY(%s)", (own,))
    conn.execute("DELETE FROM zahlung WHERE id = %s", (row["id"],))
    conn.commit()


def undo_import(conn: psycopg.Connection, import_id: int) -> int:
    """Nimmt die Zahlungen eines Imports wieder heraus, ausser denen, die du schon verwendet hast: deren Splitwise-Karte
    du entschieden oder selbst vorgelegt hast, die an etwas haengen, einen Beleg oder einen Kommentar haben."""
    if not conn.execute("SELECT 1 FROM zahlung_import WHERE id = %s", (import_id,)).fetchone():
        raise LookupError("Diesen Import gibt es nicht.")
    has = lambda table: bool(conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0])
    has_cards, nothing = has("splitwise_karte"), "SELECT 1 WHERE false"
    # die Zahlung selbst oder ihre Karte haengt an etwas, hat einen Beleg oder einen Kommentar
    own = "('zahlung:' || z.id)" + (", (SELECT 'splitwise:' || k.id FROM splitwise_karte k WHERE k.zahlung_id = z.id)" if has_cards else "")
    links = f"SELECT 1 FROM verknuepfung v WHERE v.von IN ({own}) OR v.zu IN ({own})" if has("verknuepfung") else nothing
    notes = f"SELECT 1 FROM kommentar c WHERE c.adresse IN ({own})" if has("kommentar") else nothing
    # eine Karte, die du entschieden oder selbst (bzw. eine KI auf deinen Zuruf) vorgelegt hast
    cards = ("SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id AND (k.vorgelegt_von <> 'automatisch' "
             "OR NOT (k.stand = 'offen' OR (k.stand = 'schon_drin' AND coalesce(k.abgleich->>'auto', '') = 'ja')))" if has_cards else nothing)
    gone = conn.execute(f"DELETE FROM zahlung z WHERE import_id = %s AND NOT EXISTS ({cards}) AND NOT EXISTS ({links}) AND NOT EXISTS ({notes})",
                        (import_id,)).rowcount
    if not conn.execute("SELECT 1 FROM zahlung WHERE import_id = %s", (import_id,)).fetchone():
        conn.execute("DELETE FROM zahlung_import WHERE id = %s", (import_id,))
    conn.commit()
    return gone


def enrich(conn: psycopg.Connection) -> int:
    """Sucht zu Amazon-Zahlungen die Bestellung in den Mails. Gesucht wird erneut, wenn seither Amazon-Mails
    dazugekommen sind. Gibt zurueck, zu wie vielen Zahlungen dabei eine Bestellung gefunden wurde."""
    mark = amazon.mail_mark(conn)
    found = 0
    for row in rows(conn, "richtung = 'ab' AND (empfaenger ILIKE '%%amazon%%' OR zweck ILIKE '%%amazon%%' OR zweck ILIKE '%%amzn%%') AND (bestellung IS NULL OR (bestellung->>'mailstand')::int < %s) "
                          "AND (bestellung IS NULL OR jsonb_array_length(coalesce(bestellung->'artikel', '[]'::jsonb)) = 0)", (mark,)):
        if not is_amazon(row["empfaenger"], row["zweck"]):
            continue
        number = amazon.order_number(row["zweck"])
        info = amazon.lookup(conn, number, row["betrag"]) if number else None
        info = {**(info or {"nr": number, "artikel": []}), "mailstand": mark}
        conn.execute("UPDATE zahlung SET bestellung = %s WHERE id = %s", (json.dumps(info, ensure_ascii=False), row["id"]))
        found += bool(info["artikel"])
    conn.commit()
    return found


def default_description(row: dict) -> str:
    name, purpose = row.get("empfaenger") or "", row.get("zweck") or ""
    if is_amazon(name, purpose):
        return "Amazon"
    if name:
        name = re.sub(r"\s+(GmbH|AG|KG|SE|e\.?\s?K\.?|S\.?a\.?r\.?l\.?|S\.?C\.?A\.?|Co\.?|& Co\.?|mbH|Ltd\.?|Inc\.?)(?=\s|,|$).*$", "", name, flags=re.I).strip(" ,")
        return name[:80] or row.get("empfaenger", "")[:80]
    return (row.get("buchungstext") or purpose or "Zahlung")[:80]


def title(row: dict) -> str:
    """Wie eine Zahlung in Listen heisst: bei Amazon das Produkt, sonst der Empfaenger."""
    items = ((row.get("bestellung") or {}).get("artikel")) or []
    if items:
        return f"Amazon: {amazon.short_name(items[0]['name'])}" + (f" und {len(items) - 1} weitere" if len(items) > 1 else "")
    return default_description(row)


# ---- Lesen ----------------------------------------------------------------------------------

COLUMNS = ("id, uuid, import_id, konto, datum, betrag, richtung, waehrung, empfaenger, iban, zweck, buchungstext, quelle, bestellung, importiert")


def rows(conn: psycopg.Connection, where: str = "true", params: tuple = (), tail: str = "") -> list[dict]:
    cur = conn.execute(f"SELECT {COLUMNS} FROM zahlung z WHERE {where} {tail}", params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def get(conn: psycopg.Connection, ref: int | str) -> dict:
    """Eine Zahlung ueber ihre Nummer oder ihre UUID."""
    found = rows(conn, "uuid = %s::uuid", (str(ref),)) if isinstance(ref, str) and UUID.match(ref) else rows(conn, "id = %s", (int(ref),))
    if not found:
        raise LookupError("Diese Zahlung gibt es nicht.")
    return found[0]


def public(row: dict) -> dict[str, Any]:
    out = {key: row.get(key) for key in ("id", "konto", "richtung", "waehrung", "empfaenger", "iban", "zweck", "buchungstext", "quelle", "bestellung")}
    out.update(uuid=str(row["uuid"]), adresse=f"zahlung:{row['id']}", datum=row["datum"].isoformat(), betrag=f"{row['betrag']:.2f}",
               titel=title(row), importiert=row["importiert"].isoformat() if row.get("importiert") else None)
    hints = {}
    if is_klarna(row["empfaenger"], row["zweck"]):
        hints["klarna"] = True
    if is_amazon(row["empfaenger"], row["zweck"]):
        match = ORDER_NO.search(row["zweck"])
        hints["amazon"] = match.group(1) if match else ""
    out["hinweise"] = hints
    return out


def search_where(words: list[str]) -> tuple[str, list]:
    """Wo eine Zahlung zu den Woertern passt: Empfaenger, Verwendungszweck, Buchungstext, Produkte, Betrag, UUID."""
    return " AND ".join(f"({SEARCH_TEXT}) ILIKE %s" for _ in words) or "true", [f"%{w}%" for w in words]


SEARCH_TEXT = ("z.empfaenger || ' ' || z.zweck || ' ' || z.buchungstext || ' ' || coalesce(z.bestellung::text, '') || ' ' "
               "|| replace(z.betrag::text, '.', ',') || ' ' || z.betrag::text || ' ' || z.uuid::text || ' ' || to_char(z.datum, 'DD.MM.YYYY')")


CARD_FILTERS = {   # Filter "Splitwise" in der Ablage
    "drin": "EXISTS (SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id AND k.stand IN ('geteilt', 'schon_drin'))",
    "offen": "EXISTS (SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id AND k.stand IN ('offen', 'vorgemerkt'))",
    "nicht": "EXISTS (SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id AND k.stand = 'nicht_teilen')",
    "ohne": "NOT EXISTS (SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id)",
}


def listing(conn: psycopg.Connection, *, words: list[str] | None = None, direction: str = "", month: str = "",
            limit: int = 100, offset: int = 0, card: str = "") -> dict[str, Any]:
    """Zahlungen zum Blaettern und Filtern, neueste zuerst. card: drin | offen | nicht | ohne (Splitwise)."""
    where, params = search_where(words or [])
    if card in CARD_FILTERS and conn.execute("SELECT to_regclass('splitwise_karte')").fetchone()[0]:
        where += " AND " + CARD_FILTERS[card]
    if direction in ("ab", "ein"):
        where += " AND z.richtung = %s"
        params.append(direction)
    if re.fullmatch(r"\d{4}-\d{2}", month or ""):
        where += " AND to_char(z.datum, 'YYYY-MM') = %s"
        params.append(month)
    total, out_sum, in_sum = conn.execute(
        f"SELECT count(*), coalesce(sum(betrag) FILTER (WHERE richtung = 'ab'), 0), coalesce(sum(betrag) FILTER (WHERE richtung = 'ein'), 0) "
        f"FROM zahlung z WHERE {where}", params).fetchone()
    found = rows(conn, where, tuple(params), "ORDER BY datum DESC, id DESC LIMIT %s OFFSET %s" % (max(1, min(limit, 500)), max(0, offset)))
    months = [m for (m,) in conn.execute("SELECT DISTINCT to_char(datum, 'YYYY-MM') FROM zahlung ORDER BY 1 DESC").fetchall()]
    imports = [{"id": i, "datei": d, "zeit": t.isoformat(), "neu": n, "doppelt": dd} for i, d, t, n, dd in conn.execute(
        "SELECT id, datei, zeit, neu, doppelt FROM zahlung_import ORDER BY zeit DESC LIMIT 5").fetchall()]
    return {"zahlungen": [public(r) for r in found], "anzahl": total, "summe_ab": f"{out_sum:.2f}", "summe_ein": f"{in_sum:.2f}",
            "monate": months, "importe": imports}


def describe_line(row: dict) -> str:
    """Eine Zahlung in einer Zeile, fuer die lokale KI."""
    sign = "-" if row["richtung"] == "ab" else "+"
    items = ((row.get("bestellung") or {}).get("artikel")) or []
    goods = "; ".join(f"{i['menge']}x {i['name'][:80]}" for i in items[:4])
    return (f"zahlung:{row['id']} | {row['datum'].isoformat()} | {sign}{row['betrag']:.2f} {row['waehrung']} | {row['empfaenger']}"
            + (f" | {row['zweck'][:120]}" if row["zweck"] else "") + (f" | Produkte: {goods}" if goods else ""))
