"""Splitwise-Karten: welche Zahlungen nach Splitwise gehoeren, zum Wischen.

Zu jeder Abbuchung einer eingeschalteten Quelle (vorerst Amazon) ab dem Stichtag (Einstellung, Standard 01.05.2026)
gibt es automatisch eine Karte. Jede andere Abbuchung legst du (oder auf Zuruf die KI) selbst als Karte vor, mit einer
Notiz, was es war, und Belegen (Briefe, Mails), die an der Karte haengen. Geteilt wird der ganze Betrag oder ein
Teilbetrag. Bevor eine Karte in den Stapel kommt, gleicht BrainManager mit Splitwise ab (reconcile): Steht
dort schon eine passende Ausgabe, gilt die Karte als erledigt; ist es unsicher oder gibt es nichts, wischst du sie:
rechts teilen (mit Aufteilung, wer bezahlt hat und wie viel jeder traegt), links nicht teilen.

Jede Karte hat eine UUID und eine Adresse (splitwise:5); sie haengt sich wie jedes Artefakt an Vorgaenge, Vertraege,
Termine und Aufgaben, erscheint dann im Graphen und ist durchsuchbar.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

from . import einstellungen, zahlungen
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS splitwise_karte (
    id           serial PRIMARY KEY,
    uuid         uuid NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    zahlung_id   integer NOT NULL UNIQUE REFERENCES zahlung ON DELETE CASCADE,
    quelle       text NOT NULL DEFAULT 'amazon',
    stand        text NOT NULL DEFAULT 'offen',   -- offen | vorgemerkt | geteilt | schon_drin | nicht_teilen
    beschreibung text NOT NULL DEFAULT '',        -- wie die Ausgabe in Splitwise heisst
    aufteilung   jsonb,                           -- wie du geteilt hast: {zahler, modus, voll, prozent}
    anteile      jsonb,                           -- was daraus wurde: [{id, name, bezahlt, schuldet}]
    ziel         text NOT NULL DEFAULT '',        -- gruppe:<id> oder freund:<id>
    splitwise_id bigint,                          -- die Ausgabe in Splitwise, angelegt oder als "schon drin" erkannt
    abgleich     jsonb,                           -- was der Abgleich mit Splitwise ergab
    erstellt     timestamptz NOT NULL DEFAULT now(),
    entschieden  timestamptz
);
CREATE INDEX IF NOT EXISTS splitwise_karte_stand ON splitwise_karte (stand);
ALTER TABLE splitwise_karte ADD COLUMN IF NOT EXISTS notiz text NOT NULL DEFAULT '';          -- was es war
ALTER TABLE splitwise_karte ADD COLUMN IF NOT EXISTS teilbetrag numeric(12,2);               -- nur so viel teilen; leer: alles
ALTER TABLE splitwise_karte ADD COLUMN IF NOT EXISTS vorgelegt_von text NOT NULL DEFAULT 'automatisch';
ALTER TABLE splitwise_karte ADD COLUMN IF NOT EXISTS entschieden_von text;
"""
# Wer eine Karte vorgelegt oder entschieden hat
PEOPLE = {"automatisch": "automatisch", "ich": "du", "lokale_ki": "die lokale KI", "online_ki": "die Online-KI im Chat", "claude": "Claude"}
STATE_NAMES = {"offen": "liegt im Stapel", "vorgemerkt": "zum Teilen vorgemerkt", "geteilt": "in Splitwise eingetragen",
               "schon_drin": "war schon in Splitwise", "nicht_teilen": "nicht geteilt"}

STATES = ("offen", "vorgemerkt", "geteilt", "schon_drin", "nicht_teilen")
CUTOFF = "splitwise.karten_ab"      # Karten gibt es fuer Zahlungen ab diesem Tag
CUTOFF_DEFAULT = "2026-05-01"
CENT = Decimal("0.01")
BEFORE, AFTER = 4, 92          # Abgleich: Ausgaben in Splitwise von 4 Tagen vor bis 3 Monate nach der Buchung
SIMILAR = Decimal("0.02")      # "aehnlicher Betrag": bis 2 % Abweichung (mindestens 10 Cent, hoechstens 2 Euro) ...
SIMILAR_DAYS = 31              # ... und hoechstens einen Monat entfernt; solche Kandidaten zeigt die Karte, entscheiden tust du
SURE_DAYS = 21                 # ein Treffer auf den Cent gilt als sicher, wenn er hoechstens 3 Wochen von der Buchung entfernt ist


@tabellen.once("splitwise_karte")
def ensure_schema(conn: psycopg.Connection) -> None:
    zahlungen.ensure_schema(conn)
    fresh = conn.execute("SELECT to_regclass('splitwise_karte')").fetchone()[0] is None
    conn.execute(SCHEMA)
    if fresh:
        _migrate(conn)
    # Entscheidungen von vor Dezember 2026 hast du getroffen, ausser was der Abgleich selbst erkannt hat
    conn.execute("UPDATE splitwise_karte SET entschieden_von = CASE WHEN abgleich->>'auto' = 'ja' THEN 'automatisch' ELSE 'ich' END "
                 "WHERE entschieden_von IS NULL AND stand <> 'offen'")
    conn.commit()


def _migrate(conn: psycopg.Connection) -> None:
    """Einmalig: Bis Dezember 2026 stand das Teilen an der Zahlung selbst. Was davon zu einer Karte gehoert (Amazon ab
    dem Stichtag), zieht mit allen Entscheidungen auf die Karte um; der Rest bleibt eine ganz normale Zahlung."""
    day = cutoff()
    for row in conn.execute("SELECT id, empfaenger, zweck, richtung, stand, beschreibung, aufteilung, anteile, ziel, splitwise_id, abgleich, entschieden "
                            "FROM zahlung WHERE datum >= %s", (day,)).fetchall():
        (pid, name, purpose, direction, state, title, how, shares, target, sid, check, decided) = row
        source = zahlungen.source_of({"empfaenger": name, "zweck": purpose, "richtung": direction})
        if not source:
            continue
        state = state if state in STATES else "offen"
        conn.execute("INSERT INTO splitwise_karte (zahlung_id, quelle, stand, beschreibung, aufteilung, anteile, ziel, splitwise_id, abgleich, entschieden) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (zahlung_id) DO NOTHING",
                     (pid, source, state, title or "", json.dumps(how) if how else None, json.dumps(shares) if shares else None, target or "",
                      sid, json.dumps(check, ensure_ascii=False) if check else None, decided))


def from_old_payments(conn: psycopg.Connection) -> int:
    """Nach dem Einspielen einer Sicherung von vor den Splitwise-Karten: die Entscheidungen, die damals an der Zahlung
    standen, auf Karten uebernehmen. Gibt die Zahl der Karten zurueck."""
    _migrate(conn)
    conn.execute("UPDATE splitwise_karte SET entschieden_von = CASE WHEN abgleich->>'auto' = 'ja' THEN 'automatisch' ELSE 'ich' END "
                 "WHERE entschieden_von IS NULL AND stand <> 'offen'")
    conn.commit()
    return conn.execute("SELECT count(*) FROM splitwise_karte").fetchone()[0]


def cutoff() -> date:
    raw = einstellungen.get_text(CUTOFF, CUTOFF_DEFAULT)
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return date.fromisoformat(CUTOFF_DEFAULT)


def set_cutoff(conn: psycopg.Connection, day: date) -> dict[str, int]:
    """Stellt den Stichtag um: fehlende Karten ab dem Tag entstehen, offene und automatisch erkannte Karten davor
    verschwinden. Was du entschieden, selbst vorgelegt oder an etwas gehaengt hast, bleibt."""
    einstellungen.put(CUTOFF, day.isoformat())
    return {"entfernt": cleanup(conn), "neu": make_cards(conn)}


def cleanup(conn: psycopg.Connection) -> int:
    day = cutoff()
    linked = ("AND NOT EXISTS (SELECT 1 FROM verknuepfung v WHERE v.von = 'splitwise:' || k.id OR v.zu = 'splitwise:' || k.id)"
              if conn.execute("SELECT to_regclass('verknuepfung')").fetchone()[0] else "")
    if conn.execute("SELECT to_regclass('kommentar')").fetchone()[0]:   # eine kommentierte Karte bleibt
        linked += " AND NOT EXISTS (SELECT 1 FROM kommentar c WHERE c.adresse = 'splitwise:' || k.id)"
    gone = conn.execute(
        "DELETE FROM splitwise_karte k USING zahlung z WHERE z.id = k.zahlung_id AND z.datum < %s "
        f"AND k.vorgelegt_von = 'automatisch' AND (k.stand = 'offen' OR (k.stand = 'schon_drin' AND k.abgleich->>'auto' = 'ja')) {linked}",
        (day,)).rowcount
    conn.commit()
    return gone


def make_cards(conn: psycopg.Connection) -> int:
    """Legt die fehlenden Karten an: fuer Abbuchungen eingeschalteter Quellen ab dem Stichtag."""
    made = 0
    for row in zahlungen.rows(conn, "richtung = 'ab' AND datum >= %s AND NOT EXISTS (SELECT 1 FROM splitwise_karte k WHERE k.zahlung_id = z.id)",
                              (cutoff(),)):
        source = zahlungen.source_of(row)
        if source:
            conn.execute("INSERT INTO splitwise_karte (zahlung_id, quelle, beschreibung) VALUES (%s, %s, %s) ON CONFLICT (zahlung_id) DO NOTHING",
                         (row["id"], source, zahlungen.title(row)))
            made += 1
    # Bestellungen, die erst spaeter aus den Mails kamen: die Beschreibung offener Karten nachziehen
    for card in rows(conn, "k.stand = 'offen' AND k.beschreibung IN ('', 'Amazon')"):
        better = zahlungen.title(card)
        if better != card["beschreibung"]:
            conn.execute("UPDATE splitwise_karte SET beschreibung = %s WHERE id = %s", (better, card["id"]))
    conn.commit()
    return made


# ---- Lesen ----------------------------------------------------------------------------------

COLUMNS = ("k.id, k.uuid, k.zahlung_id, k.quelle, k.stand, k.beschreibung, k.aufteilung, k.anteile, k.ziel, k.splitwise_id, k.abgleich, "
           "k.erstellt, k.entschieden, k.notiz, k.teilbetrag, k.vorgelegt_von, k.entschieden_von, z.uuid AS zahlung_uuid, z.datum, z.betrag, z.richtung, z.waehrung, z.empfaenger, z.zweck, z.buchungstext, "
           "z.bestellung, z.konto, z.iban")


def rows(conn: psycopg.Connection, where: str = "true", params: tuple = (), tail: str = "") -> list[dict]:
    cur = conn.execute(f"SELECT {COLUMNS} FROM splitwise_karte k JOIN zahlung z ON z.id = k.zahlung_id WHERE {where} {tail}", params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def get(conn: psycopg.Connection, ref: int | str) -> dict:
    """Eine Karte ueber ihre Nummer oder ihre UUID."""
    found = rows(conn, "k.uuid = %s::uuid", (str(ref),)) if isinstance(ref, str) and zahlungen.UUID.match(ref) else rows(conn, "k.id = %s", (int(ref),))
    if not found:
        raise LookupError("Diese Splitwise-Karte gibt es nicht.")
    return found[0]


def amount_of(row: dict) -> Decimal:
    """Was in Splitwise geteilt wird: der Teilbetrag, sonst die ganze Zahlung."""
    return Decimal(str(row["teilbetrag"] if row.get("teilbetrag") is not None else row["betrag"]))


def parse_part(value: Any, total: Decimal) -> Decimal | None:
    """Ein Teilbetrag aus der Oberflaeche oder von der KI ("60,00", "60.5", 60). Leer oder der ganze Betrag: None."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip().replace("€", "").replace("EUR", "").strip()
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        part = Decimal(text).quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("Der Teilbetrag ist keine Zahl.") from exc
    total = Decimal(str(total))
    if part <= 0:
        raise ValueError("Der Teilbetrag muss größer als 0 sein.")
    if part > total:
        raise ValueError(f"Der Teilbetrag ist größer als die Zahlung ({total:.2f} €).")
    return None if part == total else part


def public(row: dict, belege: list[dict] | None = None) -> dict[str, Any]:
    payment = zahlungen.public({**row, "id": row["zahlung_id"], "uuid": row["zahlung_uuid"], "quelle": row["quelle"], "importiert": None})
    return {"id": row["id"], "uuid": str(row["uuid"]), "adresse": f"splitwise:{row['id']}", "quelle": row["quelle"], "stand": row["stand"],
            "beschreibung": row["beschreibung"], "aufteilung": row["aufteilung"], "anteile": row["anteile"], "ziel": row["ziel"],
            "splitwise_id": row["splitwise_id"], "abgleich": row["abgleich"],
            "notiz": row.get("notiz") or "", "teilbetrag": f"{row['teilbetrag']:.2f}" if row.get("teilbetrag") is not None else None,
            "betrag_splitwise": f"{amount_of(row):.2f}", "vorgelegt_von": row.get("vorgelegt_von") or "automatisch",
            "entschieden_von": row.get("entschieden_von"), "belege": belege or [],
            "entschieden": row["entschieden"].isoformat() if row.get("entschieden") else None,
            "zahlung": {"id": row["zahlung_id"], "uuid": str(row["zahlung_uuid"]), "adresse": f"zahlung:{row['zahlung_id']}"},
            # was die Karte von ihrer Zahlung zeigt
            "datum": payment["datum"], "betrag": payment["betrag"], "waehrung": row["waehrung"], "empfaenger": row["empfaenger"],
            "zweck": row["zweck"], "buchungstext": row["buchungstext"], "bestellung": row["bestellung"], "hinweise": payment["hinweise"]}


def overview(conn: psycopg.Connection, limit: int = 60) -> dict[str, Any]:
    open_rows = rows(conn, "k.stand = 'offen'", (), "ORDER BY z.datum, k.id")
    marked = rows(conn, "k.stand = 'vorgemerkt'", (), "ORDER BY z.datum, k.id")
    done = rows(conn, "k.stand IN ('geteilt', 'schon_drin', 'nicht_teilen') AND coalesce(k.abgleich->>'auto', '') <> 'ja'", (),
                "ORDER BY k.entschieden DESC NULLS LAST, k.id DESC LIMIT %s" % int(limit))
    auto = rows(conn, "k.stand = 'schon_drin' AND k.abgleich->>'auto' = 'ja'", (), "ORDER BY z.datum DESC, k.id DESC")
    return {"offen": [public(r) for r in open_rows], "vorgemerkt": [public(r) for r in marked], "entschieden": [public(r) for r in done],
            "erkannt": [public(r) for r in auto], "stichtag": cutoff().isoformat()}


def count_open(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM splitwise_karte WHERE stand = 'offen'").fetchone()[0]


def describe_line(row: dict) -> str:
    """Eine Karte in einer Zeile, fuer die lokale KI."""
    state = {"offen": "wartet auf Entscheidung", "vorgemerkt": "zum Teilen vorgemerkt", "geteilt": "in Splitwise eingetragen",
             "schon_drin": "war schon in Splitwise", "nicht_teilen": "nicht geteilt"}.get(row["stand"], row["stand"])
    extra = [f"geteilt werden {row['teilbetrag']:.2f}" if row.get("teilbetrag") is not None else "", f"Notiz: {row['notiz']}" if row.get("notiz") else "",
             f"entschieden von {PEOPLE.get(row.get('entschieden_von') or '', '')}" if row.get("entschieden_von") else ""]
    return " | ".join([f"splitwise:{row['id']}", row["datum"].isoformat(), f"{row['betrag']:.2f} {row['waehrung']}", row["beschreibung"], state,
                       f"zahlung:{row['zahlung_id']}", *[x for x in extra if x]])


# ---- Vorlegen -------------------------------------------------------------------------------

def offer(conn: psycopg.Connection, payment: int | str, by: str = "ich", *, description: str | None = None,
          note: str | None = None, part: Any = None) -> tuple[dict, bool]:
    """Legt eine Abbuchung als Splitwise-Karte in den Stapel, gleich welcher Quelle und welchen Datums. Gibt es schon
    eine offene Karte, werden nur die genannten Felder ergaenzt; eine entschiedene bleibt, wie sie ist (ValueError).
    Gibt die Karte zurueck und ob sie neu ist."""
    if by not in PEOPLE or by == "automatisch":
        raise ValueError("Unbekannt, wer die Karte vorlegt.")
    row = zahlungen.get(conn, payment)
    if row["richtung"] != "ab":
        raise ValueError("Teilen lassen sich nur Abbuchungen, keine Eingänge.")
    existing = rows(conn, "k.zahlung_id = %s", (row["id"],))
    if existing:
        card = existing[0]
        if card["stand"] != "offen":
            raise ValueError(f"Zu dieser Zahlung gibt es schon eine Splitwise-Karte: {STATE_NAMES.get(card['stand'], card['stand'])}. "
                             "Zurück in den Stapel holst du sie in der Zahlung.")
        return update_fields(conn, card["id"], description=description, note=note, part=part), False
    amount = parse_part(part, row["betrag"])
    cur = conn.execute("INSERT INTO splitwise_karte (zahlung_id, quelle, beschreibung, notiz, teilbetrag, vorgelegt_von) "
                       "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                       (row["id"], zahlungen.source_of(row) or "zahlung", (description or "").strip()[:200] or zahlungen.title(row),
                        (note or "").strip()[:1000], amount, by))
    card_id = cur.fetchone()[0]
    conn.commit()
    return get(conn, card_id), True


KEEP = object()   # Feld nicht aendern


def update_fields(conn: psycopg.Connection, card_id: int, *, description: Any = KEEP, note: Any = KEEP, part: Any = KEEP) -> dict:
    """Beschreibung, Notiz und Teilbetrag einer Karte, solange sie nicht in Splitwise steht. None oder KEEP: unveraendert;
    ein leerer Teilbetrag heisst: der ganze Betrag."""
    row = get(conn, card_id)
    if row["stand"] == "geteilt" and any(v is not KEEP and v is not None for v in (description, note, part)):
        raise ValueError("Diese Karte ist schon in Splitwise eingetragen. Ändern bitte dort.")
    if description is not KEEP and description is not None and description.strip():
        conn.execute("UPDATE splitwise_karte SET beschreibung = %s WHERE id = %s", (description.strip()[:200], card_id))
    if note is not KEEP and note is not None:
        conn.execute("UPDATE splitwise_karte SET notiz = %s WHERE id = %s", (str(note).strip()[:1000], card_id))
    if part is not KEEP and part is not None:
        conn.execute("UPDATE splitwise_karte SET teilbetrag = %s WHERE id = %s", (parse_part(part, row["betrag"]), card_id))
    conn.commit()
    return get(conn, card_id)


# ---- Teilen ---------------------------------------------------------------------------------

MODES = ("gleich", "voll", "prozent")


def plan(payer: int | None = None, mode: str = "gleich", full: int | None = None, percent: dict | None = None) -> dict:
    """Wie geteilt wird, so wie du es auf der Karte waehlst. payer None: ich."""
    if mode not in MODES:
        raise ValueError("Unbekannte Aufteilung.")
    out: dict[str, Any] = {"zahler": int(payer) if payer else None, "modus": mode}
    if mode == "voll":
        if not full:
            raise ValueError("Bitte wählen, wer den vollen Betrag schuldet.")
        out["voll"] = int(full)
    if mode == "prozent":
        if not percent:
            raise ValueError("Bitte die Prozente eintragen.")
        out["prozent"] = {str(int(k)): str(v) for k, v in percent.items()}
    return out


def split(amount: Decimal, members: list[dict], me: int, how: dict) -> list[dict]:
    """Was jeder bezahlt hat und schuldet. `members`: [{id, name}] der Gruppe (oder ich und der Freund).
    Bezahlt hat eine Person den ganzen Betrag; geschuldet wird gleichmaessig, voll von einer Person oder nach Prozenten.
    Cent-Reste gehen an die Ersten der Liste, damit die Summe genau stimmt."""
    ids = [int(m["id"]) for m in members]
    names = {int(m["id"]): m.get("name", "") for m in members}
    payer = int(how.get("zahler") or me)
    if payer not in ids:
        raise ValueError("Wer bezahlt hat, gehört nicht zu dieser Gruppe.")
    owed: dict[int, Decimal] = {}
    mode = how.get("modus", "gleich")
    if mode == "gleich":
        base = (amount / len(ids)).quantize(CENT, rounding=ROUND_DOWN)
        rest = int((amount - base * len(ids)) / CENT)
        order = [payer] + [i for i in ids if i != payer]
        owed = {i: base + (CENT if n < rest else 0) for n, i in enumerate(order)}
    elif mode == "voll":
        target = int(how.get("voll") or 0)
        if target not in ids:
            raise ValueError("Wer den vollen Betrag schuldet, gehört nicht zu dieser Gruppe.")
        if target == payer:
            raise ValueError("Wer bezahlt hat, kann nicht zugleich den vollen Betrag schulden.")
        owed = {target: amount}
    elif mode == "prozent":
        try:
            parts = {int(k): Decimal(str(v).replace(",", ".")) for k, v in (how.get("prozent") or {}).items() if str(v).strip()}
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Die Prozente sind keine Zahlen.") from exc
        if any(k not in ids for k in parts) or any(v < 0 or v > 100 for v in parts.values()):
            raise ValueError("Die Prozente passen nicht zur Gruppe.")
        if abs(sum(parts.values()) - 100) > Decimal("0.01"):
            raise ValueError("Die Prozente ergeben zusammen nicht 100.")
        owed = {k: (amount * v / 100).quantize(CENT, rounding=ROUND_HALF_UP) for k, v in parts.items()}
        biggest = max(owed, key=lambda k: owed[k])
        owed[biggest] += amount - sum(owed.values())
    else:
        raise ValueError("Unbekannte Aufteilung.")
    out = []
    for i in ids:
        paid, owes = amount if i == payer else Decimal("0.00"), owed.get(i, Decimal("0.00"))
        if paid or owes:
            out.append({"id": i, "name": names.get(i, ""), "bezahlt": f"{paid:.2f}", "schuldet": f"{owes:.2f}"})
    return out


def decide(conn: psycopg.Connection, card_id: int, state: str, *, description: str | None = None,
           how: dict | None = None, shares: list | None = None, target: str = "", splitwise_id: int | None = None,
           by: str = "ich") -> dict:
    if state not in STATES:
        raise ValueError("Unbekannter Stand.")
    if by not in PEOPLE:
        raise ValueError("Unbekannt, wer entscheidet.")
    row = get(conn, card_id)
    if row["stand"] == "geteilt" and state != "geteilt":
        raise ValueError("Diese Karte ist schon in Splitwise eingetragen. Ändern oder löschen bitte dort.")
    keep = state in ("vorgemerkt", "geteilt")
    check = row.get("abgleich")
    if state == "offen" and check and check.get("auto") == "ja":   # "doch nicht drin": diesen Treffer nie wieder automatisch nehmen
        refused = [*check.get("abgelehnt", []), row["splitwise_id"]]
        rest = [t for t in check.get("treffer", []) if t.get("id") not in refused]
        conn.execute("UPDATE splitwise_karte SET abgleich = %s, splitwise_id = NULL WHERE id = %s",
                     (json.dumps({"stand": "unsicher" if rest else "keiner", "treffer": rest, "abgelehnt": refused}, ensure_ascii=False), card_id))
    if state == "offen":
        conn.execute("UPDATE splitwise_karte SET splitwise_id = NULL WHERE id = %s", (card_id,))
    conn.execute(
        "UPDATE splitwise_karte SET stand = %s, beschreibung = coalesce(%s, beschreibung), aufteilung = %s, anteile = %s, ziel = %s, "
        "splitwise_id = coalesce(%s, splitwise_id), entschieden = CASE WHEN %s = 'offen' THEN NULL ELSE now() END, "
        "entschieden_von = CASE WHEN %s = 'offen' THEN NULL ELSE %s END WHERE id = %s",
        (state, (description or "").strip()[:200] or None, json.dumps(how) if keep and how else None,
         json.dumps(shares) if keep and shares else None, target if keep else "", splitwise_id, state, state, by, card_id))
    conn.commit()
    return get(conn, card_id)


# ---- Abgleich mit Splitwise ----------------------------------------------------------------

def matches(row: dict, expenses: list[dict]) -> list[dict]:
    """Ausgaben in Splitwise mit demselben Betrag (dem geteilten, also dem Teilbetrag, wenn es einen gibt), die naechsten zuerst."""
    amount = amount_of(row)
    found = []
    for item in expenses:
        try:
            cost = Decimal(item["betrag"])
        except (InvalidOperation, KeyError):
            continue
        if abs(cost - amount) <= CENT / 2 and (not item.get("waehrung") or item["waehrung"] == row["waehrung"]):
            try:
                gap = abs((date.fromisoformat(item["datum"]) - row["datum"]).days)
            except ValueError:
                gap = 99
            found.append({**item, "abstand": gap})
    return sorted(found, key=lambda x: x["abstand"])


def similar(amount: Decimal, cost: Decimal) -> bool:
    return abs(cost - amount) <= min(Decimal("2.00"), max(Decimal("0.10"), amount * SIMILAR))


def reconcile(conn: psycopg.Connection, expenses: list[dict]) -> dict[str, int]:
    """Gleicht offene Karten mit den Splitwise-Ausgaben ab (von 4 Tagen vor bis 3 Monate nach der Buchung).
    Jede Ausgabe gehoert hoechstens zu einer Karte: Paare mit gleichem Betrag werden nach zeitlicher Naehe vergeben.
    Sicher (die Karte gilt als schon eingetragen, in der Liste zuruecknehmbar) ist ein Paar auf den Cent, das
    hoechstens 3 Wochen auseinanderliegt. Ein spaeteres Paar, eine schon vergebene Ausgabe oder nur ein aehnlicher
    Betrag: unsicher, die Karte bleibt im Stapel und zeigt die Kandidaten. Ausgaben, die schon zu einer Karte
    gehoeren, zaehlen nicht; einen Treffer, den du mit "Doch nicht drin" abgelehnt hast, nimmt der Abgleich nie wieder."""
    claimed = {sid for (sid,) in conn.execute("SELECT splitwise_id FROM splitwise_karte WHERE splitwise_id IS NOT NULL").fetchall()}
    cards = rows(conn, "k.stand = 'offen'")
    pool = []
    for item in expenses:
        try:
            pool.append({**item, "_cost": Decimal(str(item["betrag"])), "_day": date.fromisoformat(item["datum"][:10])})
        except (InvalidOperation, KeyError, ValueError):
            continue
    gap = lambda e, row: (e["_day"] - row["datum"]).days   # noqa: E731
    exact: dict[int, list[dict]] = {}
    near: dict[int, list[dict]] = {}
    pairs = []
    for row in cards:
        refused = set((row.get("abgleich") or {}).get("abgelehnt", []))
        window = [e for e in pool if e["id"] not in claimed and e["id"] not in refused and -BEFORE <= gap(e, row) <= AFTER
                  and (not e.get("waehrung") or e["waehrung"] == row["waehrung"])]
        amount = amount_of(row)
        exact[row["id"]] = [e for e in window if abs(e["_cost"] - amount) <= CENT / 2]
        near[row["id"]] = [e for e in window if e not in exact[row["id"]] and gap(e, row) <= SIMILAR_DAYS and similar(amount, e["_cost"])]
        pairs += [(abs(gap(e, row)), row["id"], e["id"]) for e in exact[row["id"]]]
    given: dict[int, int] = {}   # Karte -> Ausgabe
    taken: set = set()
    for _distance, card_id, expense_id in sorted(pairs, key=lambda p: (p[0], p[1])):
        if card_id not in given and expense_id not in taken:
            given[card_id] = expense_id
            taken.add(expense_id)
    clean = lambda e, row: {"id": e["id"], "betrag": f"{e['_cost']:.2f}", "beschreibung": e.get("beschreibung", ""),   # noqa: E731
                            "datum": e["_day"].isoformat(), "abstand": gap(e, row)}
    stats = {"sicher": 0, "unsicher": 0, "keiner": 0}
    for row in cards:
        refused = (row.get("abgleich") or {}).get("abgelehnt", [])
        mine = next((e for e in exact[row["id"]] if e["id"] == given.get(row["id"])), None)
        if mine and abs(gap(mine, row)) <= SURE_DAYS and not refused:
            info = {"stand": "sicher", "auto": "ja", "treffer": [clean(mine, row)]}
            conn.execute("UPDATE splitwise_karte SET stand = 'schon_drin', splitwise_id = %s, abgleich = %s, entschieden = now(), "
                         "entschieden_von = 'automatisch' WHERE id = %s",
                         (mine["id"], json.dumps(info, ensure_ascii=False), row["id"]))
            stats["sicher"] += 1
            continue
        others = sorted((e for e in exact[row["id"]] if e is not mine), key=lambda e: abs(gap(e, row)))
        candidates = ([mine] if mine else []) + others + sorted(near[row["id"]], key=lambda e: abs(e["_cost"] - amount_of(row)))
        info = {"stand": "unsicher" if candidates else "keiner", "treffer": [clean(e, row) for e in candidates[:5]], "abgelehnt": refused}
        conn.execute("UPDATE splitwise_karte SET abgleich = %s WHERE id = %s", (json.dumps(info, ensure_ascii=False), row["id"]))
        stats[info["stand"]] += 1
    conn.commit()
    return stats


def reconcile_span(conn: psycopg.Connection) -> tuple[date, date] | None:
    """Von wann bis wann Splitwise-Ausgaben gebraucht werden, um alle offenen Karten abzugleichen."""
    first, last = conn.execute("SELECT min(z.datum), max(z.datum) FROM splitwise_karte k JOIN zahlung z ON z.id = k.zahlung_id "
                               "WHERE k.stand = 'offen'").fetchone()
    if not first:
        return None
    return first - timedelta(days=BEFORE), last + timedelta(days=AFTER)
