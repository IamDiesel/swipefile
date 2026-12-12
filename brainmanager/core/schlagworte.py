"""Schlagworte an Briefen und Mails, und der Routine-Weg fuer neue Mails.

Ein Vorgang ist ein Thema, das sich ueber laengere Zeit zieht. Fuer alles andere reichen
Schlagworte: "Bestellung", "Amazon", "Newsletter". Sie entstehen auf drei Wegen:

- automatisch, ohne KI, aus Betreff und Absender (Art der Mail, Haendler),
- gelernt: Aenderst du die Schlagworte eines Schreibens, gelten sie kuenftig fuer diesen Absender,
- von Hand (oder von Claude ueber MCP, wenn du das freigegeben hast).

Routine-Mails (Bestellung und Versand, Konto-Hinweise, Rundschreiben) brauchen keine Karte und
keinen Vorgang: Sie werden ohne KI abgelegt, bekommen ihre Schlagworte und stehen in der Liste
"Heute abgelegt". Von dort holst du eine einzelne Mail mit einem Tipp doch als Karte.
"""

from __future__ import annotations

import re
from typing import Any

import psycopg
from . import tabellen

SCHEMA = """
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS schlagworte text[] NOT NULL DEFAULT '{}';
-- eigen: von dir (oder Claude) gesetzt; die Automatik fasst sie nicht mehr an
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS schlagworte_eigen boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS schlagwort_regel (
    absender    text PRIMARY KEY,
    schlagworte text[] NOT NULL,
    geaendert   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS aufgabe_schlagworte ON aufgabe USING gin (schlagworte);
"""

ORDER, ACCOUNT, BULK = "Bestellung", "Konto-Hinweis", "Newsletter"
ROUTINE = (ORDER, ACCOUNT, BULK)   # diese Arten brauchen keine Karte

# Der ganze Weg einer Bestellung: bestellt, bezahlt, versendet, unterwegs, zugestellt, Retoure.
ORDER_WORDS = re.compile(
    r"\bbestell(?:t|ung|bestätigung|eingang)|\bauftragsbestätigung|\bversand(?:t|bestätigung|benachrichtigung)?\b|"
    r"\bversendet|\bverschickt|\bzugestellt|\bzustellung|\bgeliefert|\blieferung|\blieferstatus|\bsendung(?:sverfolgung)?\b|"
    r"\bpaket\b|\bretoure|\brücksendung|\berstattung|"
    r"\border (?:confirm|#|number|update)|\byour order\b|\bshipped\b|\bdelivered\b|\bout for delivery|\btracking\b|\brefund", re.IGNORECASE)
ACCOUNT_WORDS = re.compile(
    r"sicherheitshinweis|sicherheitswarnung|neue anmeldung|anmeldung (?:bei|von|auf)|anmeldeversuch|bestätigungscode|"
    r"verifizierungscode|einmalcode|passwort (?:geändert|zurück|wurde)|anwendungsspezifisches passwort|zwei-faktor|"
    r"security alert|new sign-?in|verification code|password (?:reset|changed)|confirm your e-?mail", re.IGNORECASE)
# Steht so etwas im Betreff, ist es keine Routine mehr, auch wenn es um eine Bestellung oder ein Konto
# geht: Dann soll die KI das Schreiben lesen, statt dass es ungesehen abgelegt wird.
ALERT_WORDS = re.compile(
    r"fehlgeschlagen|nicht zugestellt|nicht zustellbar|konnte nicht|problem|mahnung|zahlungserinnerung|überfällig|"
    r"zahlung (?:offen|ausstehend|fällig)|offene (?:rechnung|zahlung|forderung)|aktion erforderlich|handlungsbedarf|"
    r"bitte bestätigen|gesperrt|sperrung|verdächtig|ungewöhnlich|letzte erinnerung|läuft ab|rückfrage|"
    r"\bfailed\b|action required|overdue|suspended|unusual|could not|payment due", re.IGNORECASE)
MAIL_HOSTS = {"gmail", "googlemail", "gmx", "web", "outlook", "hotmail", "live", "yahoo", "icloud", "t-online", "posteo", "mailbox", "freenet", "aol"}
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov"}   # amazon.co.uk -> amazon


@tabellen.once("schlagwort_regel")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def clean(tags: Any, limit: int = 8) -> list[str]:
    """Schlagworte in verlaesslicher Form: ohne Leeres, ohne Doppelte (Gross/Klein egal), kurz."""
    out: list[str] = []
    for tag in tags if isinstance(tags, (list, tuple)) else []:
        text = re.sub(r"\s+", " ", tag).strip(" ,;#")[:30] if isinstance(tag, str) else ""
        if text and text.lower() not in {known.lower() for known in out}:
            out.append(text)
    return out[:limit]


def domain_label(address: str | None) -> str:
    """Der Namensteil der Absenderadresse: "versand@mail.amazon.de" -> "amazon"."""
    host = str(address or "").rsplit("@", 1)[-1].lower().strip(" >")
    parts = [part for part in host.split(".") if part]
    if len(parts) < 2:
        return ""
    label = parts[-3] if len(parts) >= 3 and parts[-2] in SECOND_LEVEL else parts[-2]
    return label if re.fullmatch(r"[a-z0-9-]{2,}", label) else ""


def sender_key(sender: str | None, address: str | None = None) -> str:
    """Woran ein Absender wiedererkannt wird: bei Mails die Domain (ausser bei Freemail-Adressen,
    dort die ganze Adresse), bei Briefen der Name."""
    label = domain_label(address)
    if label and label not in MAIL_HOSTS:
        return f"@{label}"
    if address and "@" in address:
        return address.strip().lower()
    return re.sub(r"\s+", " ", str(sender or "")).strip().lower()


def merchant(sender: str | None, address: str | None) -> str:
    """Der Haendler als Schlagwort: "Amazon.de" <versand@amazon.de> -> "Amazon"."""
    label = domain_label(address)
    if label and label not in MAIL_HOSTS:
        named = re.search(rf"\b{re.escape(label)}\b", str(sender or ""), re.IGNORECASE)
        return named.group() if named and not named.group().islower() else label.capitalize()
    name = re.sub(r"\.(?:de|com|net|org|eu|at|ch)\b|\b(?:gmbh|ag|se|kg|ug|inc|ltd)\b\.?|[<>\"]", " ", str(sender or ""), flags=re.IGNORECASE)
    return " ".join(name.split())[:30]


def kind_of(title: str | None, sender: str | None = "", bulk: bool = False) -> str:
    """Die Art einer Mail, soweit sie sich ohne KI am Betreff erkennen laesst; sonst leer."""
    subject = str(title or "")
    if ALERT_WORDS.search(subject):   # im Zweifel lesen lassen statt ungesehen ablegen
        return BULK if bulk else ""
    if ACCOUNT_WORDS.search(subject):
        return ACCOUNT
    if ORDER_WORDS.search(subject):
        return ORDER
    return BULK if bulk else ""


def rule_for(conn: psycopg.Connection, sender: str | None, address: str | None = None) -> list[str] | None:
    key = sender_key(sender, address)
    row = conn.execute("SELECT schlagworte FROM schlagwort_regel WHERE absender = %s", (key,)).fetchone() if key else None
    return list(row[0]) if row else None


def auto_tags(conn: psycopg.Connection, *, title: str | None, sender: str | None, address: str | None = None,
              bulk: bool = False) -> tuple[list[str], str]:
    """Schlagworte fuer ein neues Schreiben und seine Art. Eine gelernte Regel fuer den Absender
    geht vor; sonst Art und, bei Bestellungen, der Haendler."""
    kind = kind_of(title, sender, bulk)
    learned = rule_for(conn, sender, address)
    if learned is not None:
        return clean(learned), kind
    tags = [kind] if kind else []
    if kind == ORDER:
        tags.append(merchant(sender, address))
    return clean(tags), kind


def _sender_of(conn: psycopg.Connection, task_id: int) -> tuple[str, str]:
    row = conn.execute(
        "SELECT coalesce(d.absender, e.absender, ''), coalesce(e.absender_adresse, '') FROM aufgabe a "
        "LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id "
        "WHERE a.id = %s", (task_id,)).fetchone()
    if not row:
        raise LookupError(f"Eintrag {task_id} nicht gefunden")
    return row[0], row[1]


def set_tags(conn: psycopg.Connection, task_id: int, tags: Any, *, learn: bool = True) -> list[str]:
    """Setzt die Schlagworte eines Schreibens. Mit learn gelten sie kuenftig fuer neue Schreiben
    desselben Absenders (leere Liste: die Regel entfaellt)."""
    cleaned = clean(tags)
    sender, address = _sender_of(conn, task_id)
    conn.execute("UPDATE aufgabe SET schlagworte = %s, schlagworte_eigen = true WHERE id = %s", (cleaned, task_id))
    key = sender_key(sender, address)
    # Schlagworte mit Jahreszahl ("Steuer 2026") gehoeren zu diesem einen Schreiben, nicht zum Absender
    lasting = [tag for tag in cleaned if not re.search(r"\b(?:19|20)\d\d\b", tag)]
    if learn and key:
        if lasting:
            conn.execute("INSERT INTO schlagwort_regel (absender, schlagworte) VALUES (%s, %s) ON CONFLICT (absender) "
                         "DO UPDATE SET schlagworte = EXCLUDED.schlagworte, geaendert = now()", (key, lasting))
        else:
            conn.execute("DELETE FROM schlagwort_regel WHERE absender = %s", (key,))
    conn.commit()
    return cleaned


def change_tags(conn: psycopg.Connection, task_ids: list[int], add: Any = (), remove: Any = ()) -> int:
    """Mehrere Schreiben auf einmal: Schlagworte dazu oder weg. Lernt keine Absender-Regel (eine
    Sammelaktion sagt nichts ueber kuenftige Post). Gibt zurueck, wie viele geaendert wurden."""
    add, gone = clean(add), {tag.lower() for tag in clean(remove)}
    changed = 0
    for task_id, tags in conn.execute("SELECT id, schlagworte FROM aufgabe WHERE id = ANY(%s)", (list(task_ids),)).fetchall():
        new = clean([tag for tag in tags if tag.lower() not in gone] + add)
        if new != list(tags):
            conn.execute("UPDATE aufgabe SET schlagworte = %s, schlagworte_eigen = true WHERE id = %s", (new, task_id))
            changed += 1
    conn.commit()
    return changed


def backfill(conn: psycopg.Connection) -> int:
    """Gibt schon abgelegten Mails ohne Schlagworte nachtraeglich die automatischen. Aendert nichts
    an dem, was du gesetzt hast, und nichts am Status."""
    rows = conn.execute(
        "SELECT a.id, e.titel, e.absender, e.absender_adresse, coalesce(e.meta->>'massenmail', 'nein') = 'ja' "
        "FROM aufgabe a JOIN eintrag e ON e.id = a.eintrag_id "
        "WHERE a.schlagworte = '{}' AND NOT a.schlagworte_eigen").fetchall()
    done = 0
    for task_id, title, sender, address, bulk in rows:
        tags, _ = auto_tags(conn, title=title, sender=sender, address=address, bulk=bulk)
        if tags:
            conn.execute("UPDATE aufgabe SET schlagworte = %s WHERE id = %s", (tags, task_id))
            done += 1
    conn.commit()
    return done


def all_tags(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Alle vergebenen Schlagworte mit ihrer Haeufigkeit, die haeufigsten zuerst."""
    return [{"name": name, "anzahl": count} for name, count in conn.execute(
        "SELECT tag, count(*) FROM aufgabe, unnest(schlagworte) AS tag GROUP BY tag ORDER BY 2 DESC, lower(tag)")]


FILED_SQL = """
SELECT a.id, coalesce(d.titel, e.titel, a.titel), coalesce(d.absender, e.absender, ''),
       coalesce(d.datum, e.empfangen::date, a.erstellt::date), a.paperless_id, a.eintrag_id,
       CASE WHEN a.paperless_id IS NOT NULL THEN 'brief' WHEN e.art IS NOT NULL THEN e.art ELSE 'aufgabe' END,
       a.schlagworte, a.grund, coalesce(d.kategorie, ''), a.erstellt::date, a.status,
       coalesce(a.empfehlung->>'vermutung', ''), coalesce(a.empfehlung->>'hinweis', '')
FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id
WHERE {where} ORDER BY coalesce(a.empfehlung->>'vermutung', '') = '', a.erstellt DESC, a.id DESC LIMIT %s
"""


def filed(conn: psycopg.Connection, *, tag: str = "", words: tuple[str, ...] = (), days: int | None = None,
          limit: int = 100) -> list[dict[str, Any]]:
    """Abgelegte Schreiben (ohne Karte oder schon entschieden): nach Schlagwort, Woertern oder
    den letzten Tagen. Die Liste "Heute abgelegt" ist days=0."""
    # auch was du selbst nur abgelegt hast (Wisch nach links), solange ein Schreiben dahintersteht
    where, params = ["(a.status = 'abgelegt' OR (a.status = 'verworfen' AND (a.paperless_id IS NOT NULL OR a.eintrag_id IS NOT NULL)))"], []
    if tag:
        where.append("EXISTS (SELECT 1 FROM unnest(a.schlagworte) AS t WHERE lower(t) = lower(%s))")
        params.append(tag)
    for word in words:
        where.append("(coalesce(d.titel, e.titel, a.titel) || ' ' || coalesce(d.absender, e.absender, '') || ' ' "
                     "|| array_to_string(a.schlagworte, ' ')) ILIKE %s")
        params.append(f"%{word}%")
    if days is not None:
        where.append("a.erstellt::date >= current_date - %s")
        params.append(days)
    rows = conn.execute(FILED_SQL.format(where=" AND ".join(where)), (*params, limit)).fetchall()
    return [{"aufgabe_id": r[0], "titel": r[1], "absender": r[2], "datum": r[3].isoformat() if r[3] else None,
             "dokument_id": r[4], "eintrag_id": r[5], "quelle": r[6], "schlagworte": list(r[7]), "grund": r[8],
             "kategorie": r[9], "abgelegt_am": r[10].isoformat() if r[10] else None,
             "vermutung": r[12], "hinweis": r[13], "von_dir": r[11] == "verworfen"} for r in rows]
