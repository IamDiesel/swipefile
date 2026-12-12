"""Anhaenge von E-Mails: lokal abgelegt, an der Mail verlinkt, PDFs zusaetzlich in Paperless.

Die Dateien liegen im lokalen Datenordner unter ihrer Pruefsumme, nie unter dem Namen aus der
Mail. Ein Anhang ist immer Daten: Im Browser angezeigt werden nur PDFs und Bilder, alles andere
wird nur zum Herunterladen angeboten.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import psycopg

from .models import Attachment, Retry

TO_PAPERLESS = "mail.anhaenge_paperless"   # Einstellung: PDF-Anhaenge an Paperless geben (Standard: an)
TAG = "Mail-Anhang"                        # Schlagwort in Paperless
TEXT_LIMIT = 12000                         # so viel Text eines PDFs wird fuer Karte und Suche behalten
CONTEXT_LIMIT = 3500                       # so viel davon sieht die KI je Mail

SCHEMA = """
CREATE TABLE IF NOT EXISTS eintrag_anhang (
    id            serial PRIMARY KEY,
    eintrag_id    integer NOT NULL REFERENCES eintrag ON DELETE CASCADE,
    nr            integer NOT NULL,
    name          text NOT NULL,
    typ           text NOT NULL DEFAULT '',
    groesse       bigint NOT NULL DEFAULT 0,
    digest        text NOT NULL,
    text          text NOT NULL DEFAULT '',
    uebergabe     text NOT NULL DEFAULT 'keine',
    import_datei  integer,
    vermerkt      boolean NOT NULL DEFAULT false,
    erstellt      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (eintrag_id, nr)
);
CREATE INDEX IF NOT EXISTS eintrag_anhang_uebergabe ON eintrag_anhang (uebergabe);
"""
# uebergabe: keine (bleibt bei der Mail) | offen (PDF, wartet auf Paperless) | uebergeben |
#            doppelt (lag schon im Archiv) | abgelehnt

# Was der Browser anzeigen darf. Alles andere wird nur heruntergeladen: Eine HTML- oder SVG-Datei
# aus einer Mail koennte sonst im Namen der App Befehle ausfuehren.
MAGIC = ((b"%PDF-", "application/pdf"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
         (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))


def root() -> Path:
    return Path(os.environ.get("BM_ANHANG_DIR", "/secrets/anhaenge"))


def path_of(digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise ValueError("ungültige Prüfsumme")
    return root() / digest[:2] / digest


def shown_type(data: bytes) -> str:
    """Der Typ, mit dem die Datei ausgeliefert wird, bestimmt am Inhalt und nicht an der Angabe
    in der Mail. Leer: nur herunterladen."""
    head = data[:16]
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for magic, kind in MAGIC if head.startswith(magic)), "")


def is_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(b"%PDF-")


def pdf_text(data: bytes, limit: int = TEXT_LIMIT) -> str:
    """Der Text eines PDFs, soweit es einen enthaelt. Gescannte PDFs ohne Textebene liest erst
    Paperless; hier bleibt der Text dann leer."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            return ""
        parts, size = [], 0
        for page in reader.pages[:30]:
            text = (page.extract_text() or "").strip()
            if text:
                parts.append(text)
                size += len(text)
            if size >= limit:
                break
        return re.sub(r"[ \t]+", " ", "\n\n".join(parts)).replace("\x00", "")[:limit]
    except Exception:   # kaputtes oder ungewoehnliches PDF: dann eben ohne Text
        return ""


def save(conn: psycopg.Connection, entry_id: int, attachments: Iterable[Attachment],
         to_paperless: bool = True) -> int:
    """Legt die Anhaenge einer Mail ab. Gibt zurueck, wie viele neu dazukamen. Ohne commit."""
    start = conn.execute("SELECT coalesce(max(nr), 0) FROM eintrag_anhang WHERE eintrag_id = %s",
                         (entry_id,)).fetchone()[0]
    have = {row[0] for row in conn.execute("SELECT digest FROM eintrag_anhang WHERE eintrag_id = %s", (entry_id,))}
    new = 0
    for attachment in attachments:
        data = attachment.data
        digest = hashlib.sha256(data).hexdigest()
        if not data or digest in have:
            continue
        have.add(digest)
        file = path_of(digest)
        if not file.is_file():
            file.parent.mkdir(parents=True, exist_ok=True)
            temp = file.with_suffix(".teil")
            temp.write_bytes(data)
            temp.replace(file)
        pdf = is_pdf(data)
        new += 1
        conn.execute(
            "INSERT INTO eintrag_anhang (eintrag_id, nr, name, typ, groesse, digest, text, uebergabe) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (entry_id, start + new, clean_name(attachment.name, pdf), shown_type(data) or attachment.content_type[:100],
             len(data), digest, pdf_text(data) if pdf else "", "offen" if pdf and to_paperless else "keine"))
    return new


def clean_name(name: str, pdf: bool = False) -> str:
    name = re.sub(r"[\x00-\x1f\x7f/\\]+", " ", name or "").strip(" .")[:160] or "anhang"
    return name + ".pdf" if pdf and not name.lower().endswith(".pdf") else name


def mark(conn: psycopg.Connection, entry_id: int, state: str) -> None:
    """Haelt an der Mail fest, was aus dem Versuch wurde, ihre Anhaenge zu holen."""
    conn.execute("UPDATE eintrag SET meta = meta || jsonb_build_object('anhaenge_stand', %s::text) WHERE id = %s",
                 (state[:200], entry_id))


def _paperless_id(doc_id: int | None, status: str | None, reason: str | None, digest_id: int | None) -> int | None:
    """Das Dokument in Paperless: das eingelesene, sonst das, das dort schon lag."""
    if doc_id:
        return doc_id
    hit = re.search(r"Dokument (\d+)", reason or "") if status == "doppelt" else None
    return int(hit.group(1)) if hit else digest_id


OF_ENTRY = """
SELECT a.id, a.name, a.typ, a.groesse, a.uebergabe, a.digest, d.paperless_id, d.status, d.grund,
       (SELECT max(x.paperless_id) FROM import_datei x WHERE d.digest <> '' AND x.digest = d.digest) AS gleich
FROM eintrag_anhang a LEFT JOIN import_datei d ON d.id = a.import_datei
WHERE a.eintrag_id = %s ORDER BY a.nr
"""
PLAIN = ("SELECT id, name, typ, groesse, uebergabe, digest, NULL, NULL, NULL, NULL FROM eintrag_anhang "
         "WHERE eintrag_id = %s ORDER BY nr")


def of_entry(conn: psycopg.Connection, entry_id: int) -> list[dict]:
    """Die abgelegten Anhaenge einer Mail, so wie die Oberflaeche sie zeigt."""
    try:
        rows = conn.execute(OF_ENTRY, (entry_id,)).fetchall()
    except psycopg.errors.UndefinedTable:   # der Import-Dienst wurde noch nie benutzt
        conn.rollback()
        rows = conn.execute(PLAIN, (entry_id,)).fetchall()
    out = []
    for anhang_id, name, kind, size, handed, digest, doc_id, status, reason, same in rows:
        paperless = _paperless_id(doc_id, status, reason, same)
        state = handed
        if handed == "uebergeben" and status in ("abgelehnt", "abgebrochen"):
            state = "abgelehnt"
        elif handed in ("uebergeben", "doppelt") and paperless:
            state = "in_paperless"
        out.append({"id": anhang_id, "name": name, "typ": kind, "groesse": size, "stand": state,
                    "paperless_id": paperless, "anzeigbar": kind in {k for _, k in MAGIC} | {"image/webp"},
                    "grund": (reason or "") if state == "abgelehnt" else ""})
    return out


def get(conn: psycopg.Connection, anhang_id: int) -> dict | None:
    row = conn.execute("SELECT id, eintrag_id, name, typ, groesse, digest FROM eintrag_anhang WHERE id = %s",
                       (anhang_id,)).fetchone()
    return dict(zip(("id", "eintrag_id", "name", "typ", "groesse", "digest"), row)) if row else None


def read(digest: str) -> bytes:
    return path_of(digest).read_bytes()


def context(conn: psycopg.Connection, entry_id: int, limit: int = CONTEXT_LIMIT) -> str:
    """Was die KI zu den Anhaengen einer Mail erfaehrt: Namen und der Anfang des Textes."""
    rows = conn.execute("SELECT name, text FROM eintrag_anhang WHERE eintrag_id = %s ORDER BY nr", (entry_id,)).fetchall()
    if not rows:
        return ""
    share = max(600, limit // len(rows))
    parts = []
    for name, text in rows:
        text = (text or "").strip()
        parts.append(f"Anhang „{name}“:\n{text[:share]}" if text else f"Anhang „{name}“ (kein lesbarer Text)")
    return "\n\n".join(parts)


def texts(conn: psycopg.Connection, entry_id: int) -> list[tuple[str, str, str]]:
    """(Name, Text, Uebergabe) je Anhang, fuer den Suchindex."""
    return conn.execute("SELECT name, text, uebergabe FROM eintrag_anhang WHERE eintrag_id = %s ORDER BY nr",
                        (entry_id,)).fetchall()


# ---- Uebergabe an Paperless ---------------------------------------------------------------------

MAIL = ("e.titel, e.absender, e.absender_adresse, e.empfangen, e.meta->>'konto'")


def _mail(row: tuple) -> dict:
    return dict(zip(("betreff", "absender", "adresse", "empfangen", "konto"), row))


def work_waiting(conn: psycopg.Connection) -> bool:
    """Ob etwas auf Paperless wartet: eine Uebergabe oder ein Vermerk."""
    return bool(conn.execute("SELECT 1 FROM eintrag_anhang WHERE uebergabe = 'offen' "
                             "OR (uebergabe = 'uebergeben' AND NOT vermerkt) LIMIT 1").fetchone())


def waiting(conn: psycopg.Connection, limit: int = 20) -> list[dict]:
    """PDF-Anhaenge, die noch an Paperless gehen sollen."""
    rows = conn.execute(f"SELECT a.id, a.name, a.digest, {MAIL} FROM eintrag_anhang a JOIN eintrag e ON e.id = a.eintrag_id "
                        "WHERE a.uebergabe = 'offen' ORDER BY a.id LIMIT %s", (limit,)).fetchall()
    return [{"id": row[0], "name": row[1], "digest": row[2], **_mail(row[3:])} for row in rows]


def handed(conn: psycopg.Connection, anhang_id: int, status: str, import_file: int | None) -> None:
    state = status if status in ("uebergeben", "doppelt", "abgelehnt") else "abgelehnt"
    conn.execute("UPDATE eintrag_anhang SET uebergabe = %s, import_datei = %s WHERE id = %s",
                 (state, import_file, anhang_id))
    conn.commit()


def unnoted(conn: psycopg.Connection, limit: int = 20) -> list[dict]:
    """Anhaenge, die in Paperless angekommen sind, dort aber noch keinen Vermerk zur Mail tragen."""
    try:
        rows = conn.execute(
            f"SELECT a.id, a.name, d.paperless_id, {MAIL} FROM eintrag_anhang a JOIN eintrag e ON e.id = a.eintrag_id "
            "JOIN import_datei d ON d.id = a.import_datei WHERE a.uebergabe = 'uebergeben' AND NOT a.vermerkt "
            "AND d.paperless_id IS NOT NULL ORDER BY a.id LIMIT %s", (limit,)).fetchall()
    except psycopg.errors.UndefinedTable:
        conn.rollback()
        return []
    return [{"id": row[0], "name": row[1], "paperless_id": row[2], **_mail(row[3:])} for row in rows]


def noted(conn: psycopg.Connection, anhang_id: int) -> None:
    conn.execute("UPDATE eintrag_anhang SET vermerkt = true WHERE id = %s", (anhang_id,))
    conn.commit()


def source_label(item: dict) -> str:
    """Woher die Datei stammt, fuer die Import-Uebersicht."""
    day = f", {item['empfangen']:%d.%m.%Y}" if item.get("empfangen") else ""
    return f"Mail: {item.get('betreff') or '(ohne Betreff)'} ({item.get('absender') or 'unbekannt'}{day})"[:300]


def note_text(item: dict) -> str:
    """Der Vermerk am Dokument in Paperless: aus welcher Mail es stammt."""
    sender = item.get("absender") or "unbekannt"
    if item.get("adresse") and item["adresse"] != sender:
        sender += f" <{item['adresse']}>"
    day = f" vom {item['empfangen']:%d.%m.%Y}" if item.get("empfangen") else ""
    box = f" Postfach: {item['konto']}." if item.get("konto") else ""
    return (f"Anhang „{item['name']}“ der E-Mail „{item.get('betreff') or '(ohne Betreff)'}“ von {sender}{day}."
            f"{box} Von BrainManager aus der Mail übernommen.")


# ---- Nachholen fuer schon gespeicherte Mails ----------------------------------------------------

MISSING = ("FROM eintrag e WHERE e.art = 'mail' AND e.modul = 'mail' AND coalesce(e.meta->>'anhaenge', '') <> '' "
           "AND coalesce(e.meta->>'massenmail', 'nein') <> 'ja' AND e.meta->>'anhaenge_stand' IS NULL "
           "AND NOT EXISTS (SELECT 1 FROM eintrag_anhang a WHERE a.eintrag_id = e.id)")


def missing_count(conn: psycopg.Connection) -> int:
    """Mails, die laut Abruf Anhaenge haben, von denen aber noch keiner abgelegt ist."""
    return conn.execute("SELECT count(*) " + MISSING).fetchone()[0]


def missing(conn: psycopg.Connection, limit: int = 20, skip: Iterable[int] = ()) -> list[tuple[int, str]]:
    """Die naechsten Mails zum Nachholen, neueste zuerst. `skip`: in diesem Lauf schon versucht."""
    return conn.execute("SELECT e.id, e.extern_id " + MISSING + " AND e.id <> ALL(%s) "
                        "ORDER BY e.empfangen DESC NULLS LAST, e.id DESC LIMIT %s", (list(skip), limit)).fetchall()


def can_fetch(meta: dict[str, Any], stored: int) -> bool:
    return bool(meta.get("anhaenge")) and not stored and not meta.get("anhaenge_stand") and meta.get("massenmail") != "ja"


def take(conn: psycopg.Connection, entry_id: int, result: list[Attachment] | str, to_paperless: bool = True) -> int:
    """Uebernimmt das Ergebnis eines Nachhol-Abrufs: legt die Anhaenge ab oder haelt fest, warum
    es keine gibt. Gibt die Zahl der neuen Anhaenge zurueck."""
    if isinstance(result, Retry):   # spaeter noch einmal: nichts festhalten
        return 0
    if isinstance(result, str):
        mark(conn, entry_id, result)
        conn.commit()
        return 0
    new = save(conn, entry_id, result, to_paperless)
    if not new and not conn.execute("SELECT 1 FROM eintrag_anhang WHERE eintrag_id = %s LIMIT 1", (entry_id,)).fetchone():
        mark(conn, entry_id, "keine")
    conn.commit()
    return new
