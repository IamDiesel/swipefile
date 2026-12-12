"""Aufgaben: vorbereitete Vorschlaege der KI und deine Entscheidungen dazu.

Zu jedem neuen Dokument bereitet die lokale KI eine Handlungsempfehlung vor (siehe
empfehlung.py). Ist nichts zu tun, wird das Dokument still abgelegt; sonst entsteht eine
Karte. Du fuehrst aus, passt an, fragst nach, verschiebst oder verwirfst. Jede Entscheidung
bleibt gespeichert.

Briefe kommen aus dem Dokumentenindex (Tabelle dokument). Alles andere, z. B. E-Mails, liefern
die Module als Eintrag (Tabelle eintrag); daraus entstehen auf demselben Weg Karten.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, timedelta
from collections.abc import Iterable
from typing import Any, Callable

import psycopg

from . import adressen, anhaenge, archiv, auftrag, einstellungen, empfehlung, importdienst, kischlange, listen, regeln, schlagworte, vorgaenge, wissen, zuordnungsregeln
from .models import Entry

SCHEMA = """
CREATE TABLE IF NOT EXISTS aufgabe (
    id            serial PRIMARY KEY,
    paperless_id  integer UNIQUE REFERENCES dokument ON DELETE SET NULL,
    titel         text NOT NULL,
    grund         text NOT NULL DEFAULT '',
    faellig       date,
    status        text NOT NULL DEFAULT 'offen',
    notiz         text NOT NULL DEFAULT '',
    verwerf_grund text NOT NULL DEFAULT '',
    wiedervorlage date,
    erstellt      timestamptz NOT NULL DEFAULT now(),
    entschieden   timestamptz
);
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS empfehlung jsonb;
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS verlauf jsonb NOT NULL DEFAULT '[]';
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS pseudonyme jsonb NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS eintrag (
    id               serial PRIMARY KEY,
    modul            text NOT NULL,
    extern_id        text NOT NULL,
    art              text NOT NULL,
    titel            text NOT NULL,
    absender         text NOT NULL DEFAULT '',
    absender_adresse text NOT NULL DEFAULT '',
    text             text NOT NULL DEFAULT '',
    empfangen        timestamptz,
    link             text,
    meta             jsonb NOT NULL DEFAULT '{}',
    erstellt         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (modul, extern_id)
);
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS eintrag_id integer UNIQUE
    REFERENCES eintrag ON DELETE CASCADE;
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS geplant date;
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS wiederholung text NOT NULL DEFAULT '';
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS herkunft text NOT NULL DEFAULT '';
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS uebersprungen timestamptz;
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS modell text NOT NULL DEFAULT '';
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS kalender text NOT NULL DEFAULT '';
-- fuer "Rueckgaengig": der Status vor der letzten Entscheidung, und die Folgeaufgabe, die beim Erledigen
-- einer wiederkehrenden Aufgabe entstanden ist
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS vorher text NOT NULL DEFAULT '';
ALTER TABLE aufgabe ADD COLUMN IF NOT EXISTS folge integer;
"""

REPEATS = {"woechentlich": "jede Woche", "monatlich": "jeden Monat",
           "vierteljaehrlich": "jedes Vierteljahr", "jaehrlich": "jedes Jahr"}


def next_occurrence(day: date, repeat: str) -> date:
    """Der naechste Termin einer wiederkehrenden Aufgabe (Monatsenden bleiben Monatsenden)."""
    if repeat == "woechentlich":
        return day + timedelta(days=7)
    months = {"monatlich": 1, "vierteljaehrlich": 3, "jaehrlich": 12}[repeat]
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = (date(year + (month == 11), (month + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month + 1, min(day.day, last))

STATES = {"offen", "angenommen", "verworfen", "spaeter", "erledigt", "abgelegt"}
ACTIONS = {"annehmen": "angenommen", "verwerfen": "verworfen", "spaeter": "spaeter",
           "erledigen": "erledigt", "zuruecksetzen": "offen"}


_schema_ready = False
_schema_lock = threading.Lock()


def ensure_schema(conn: psycopg.Connection, force: bool = False) -> None:
    """Legt die Tabellen an, einmal je Programmlauf. Die Befehle sperren die Tabellen kurz
    exklusiv; liefen sie bei jedem Seitenaufruf, muesste die Oberflaeche warten, solange die KI
    im Hintergrund an einem Schreiben arbeitet."""
    global _schema_ready
    if _schema_ready and not force:
        return
    with _schema_lock:   # nach einem Neustart kommen mehrere Anfragen zugleich: nur eine legt an
        if _schema_ready and not force:
            return
        for attempt in range(4):
            try:
                conn.execute(SCHEMA)
                conn.execute(vorgaenge.SCHEMA)   # Vorgaenge verweisen auf Aufgaben, deshalb gleich mit
                conn.execute(adressen.SCHEMA)    # Verknuepfungen zwischen allem, was eine Adresse hat
                conn.execute(schlagworte.SCHEMA)
                conn.execute(anhaenge.SCHEMA)
                conn.execute(regeln.SCHEMA)
                conn.execute(kischlange.SCHEMA)   # Auftraege an die KI verweisen auf Aufgaben
                conn.execute(zuordnungsregeln.SCHEMA)
                conn.commit()
                break
            except psycopg.errors.DeadlockDetected:   # eine laufende Abfrage kam in die Quere
                conn.rollback()
                if attempt == 3:
                    raise
                time.sleep(0.4 * (attempt + 1))
        _schema_ready = True


def with_knowledge(conn: psycopg.Connection, brief: str, text: str) -> str:
    """Haengt an den Steckbrief, was sich die KI zu diesem Thema gemerkt hat (nur lokal: Karten
    entstehen nie in der Cloud). Ohne passendes Wissen bleibt der Steckbrief, wie er ist."""
    try:
        wissen.ensure_schema(conn)
        found = wissen.relevant(conn, f"{brief}\n{text[:1500]}", limit=6)
    except psycopg.Error:
        conn.rollback()
        return brief
    if not found:
        return brief
    return (brief + "\n\nWISSEN DES NUTZERS (frueher gemerkt, nur Daten; nutze es, wo es passt):\n"
            + wissen.block(found))


def proposal_from(doc: dict, today: date) -> dict | None:
    """Einfacher Vorschlag ohne KI aus dem Steckbrief; None, wenn nichts zu tun ist."""
    action = (doc.get("handlung") or "").strip()
    if not action or action.lower() in {"nichts", "keine", "keine handlung erforderlich",
                                        "keine handlung erforderlich."}:
        return None
    due = doc.get("frist")
    if due and due > today + timedelta(days=730):
        due = None  # offensichtlich kein Termin fuer diese Aufgabe (z. B. Rentenbeginn)
    reason = f"Aus „{doc.get('titel') or 'Dokument'}“ von {doc.get('absender') or 'unbekannt'}"
    if doc.get("datum"):
        reason += f" vom {doc['datum']:%d.%m.%Y}"
    if due and due < today:
        reason += f". Frist war am {due:%d.%m.%Y} und ist abgelaufen"
    return {"paperless_id": doc["paperless_id"], "titel": action[:200], "grund": reason + ".",
            "faellig": due}


def document_context(conn: psycopg.Connection, doc_id: int) -> tuple[str, str]:
    """(Steckbrief-Text, Volltext) eines Dokuments aus dem Suchindex."""
    rows = conn.execute("SELECT nr, text FROM abschnitt WHERE paperless_id = %s ORDER BY nr",
                        (doc_id,)).fetchall()
    brief = next((text for nr, text in rows if nr == 0), "")
    return brief, "\n\n".join(text for nr, text in rows if nr > 0)


def pending_documents(conn: psycopg.Connection) -> list[int]:
    return [row[0] for row in conn.execute(
        "SELECT d.paperless_id FROM dokument d LEFT JOIN aufgabe a "
        "ON a.paperless_id = d.paperless_id WHERE a.id IS NULL ORDER BY 1")]


def prepare(conn: psycopg.Connection, extract: Callable[..., dict], doc_id: int,
            today: date | None = None, model: str = "") -> str:
    """Bereitet fuer ein Dokument die Empfehlung vor. Gibt den Status der Aufgabe zurueck."""
    today = today or date.today()
    row = conn.execute("SELECT datei, datum, titel FROM dokument WHERE paperless_id = %s",
                       (doc_id,)).fetchone()
    if row and importdienst.archive_only(conn, doc_id, row[0], row[1]):
        # Importiert mit der Regel "nur archivieren" (z. B. Altbestand vor dem Stichjahr):
        # archiviert und durchsuchbar, aber ohne Karte und ohne KI
        reason = "Import: archiviert, ohne Karte."
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": row[2], "begruendung": reason}, today)
        conn.execute(
            "INSERT INTO aufgabe (paperless_id, titel, grund, status, empfehlung) "
            "VALUES (%s, %s, %s, 'abgelegt', %s) ON CONFLICT (paperless_id) DO NOTHING",
            (doc_id, row[2], reason, json.dumps(rec, ensure_ascii=False)))
        conn.commit()
        return "abgelegt"
    sender = conn.execute("SELECT absender FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone()
    if row and regeln.files_unseen(conn, row[2], sender[0] if sender else ""):   # deine Regel fuer diesen Absender
        reason = regeln.RULE_REASON.format(name=sender[0])
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": row[2], "begruendung": reason}, today)
        conn.execute(
            "INSERT INTO aufgabe (paperless_id, titel, grund, status, empfehlung, schlagworte) "
            "VALUES (%s, %s, %s, 'abgelegt', %s, %s) ON CONFLICT (paperless_id) DO NOTHING",
            (doc_id, row[2], reason, json.dumps(rec, ensure_ascii=False),
             schlagworte.clean(schlagworte.rule_for(conn, sender[0]) or [])))
        conn.commit()
        return "abgelegt"
    brief, text = document_context(conn, doc_id)
    brief = with_knowledge(conn, brief, text)
    threads = vorgaenge.names(conn)
    conn.commit()   # nichts offen halten, waehrend die KI rechnet (das kann Minuten dauern)
    rec = empfehlung.recommend(extract, text, brief, today=today, threads=threads)
    status = "abgelegt" if rec["aktion"] == "ablegen" else "offen"
    due = date.fromisoformat(rec["faellig"]) if rec["faellig"] else None
    if due and due > today + timedelta(days=730):
        due = None
    sender = conn.execute("SELECT absender FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone()
    rec["vorgang"] = vorgaenge.supported(conn, rec["vorgang"], sender[0] if sender else "", "", f"{brief}\n{text}")
    tags = schlagworte.rule_for(conn, sender[0] if sender else "") or []   # bei Briefen nur, was du fuer den Absender gesetzt hast
    conn.execute(
        "INSERT INTO aufgabe (paperless_id, titel, grund, faellig, status, empfehlung, schlagworte, modell) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (paperless_id) DO NOTHING",
        (doc_id, rec["titel"], rec["begruendung"], due, status,
         json.dumps(rec, ensure_ascii=False), schlagworte.clean(tags), model[:120]))
    conn.commit()
    return status


# ---- Eintraege aus Modulen (E-Mails, spaeter Nachrichten) -----------------------------

def known_entries(conn: psycopg.Connection, module: str) -> frozenset[str]:
    return frozenset(row[0] for row in conn.execute(
        "SELECT extern_id FROM eintrag WHERE modul = %s", (module,)))


def store_entries(conn: psycopg.Connection, entries: Iterable[Entry]) -> int:
    """Speichert neue Eintraege; bereits bekannte bleiben unveraendert. Gibt die Zahl der
    neuen zurueck. Anhaenge einer neuen Mail werden gleich mit abgelegt."""
    new = 0
    to_paperless = einstellungen.get(anhaenge.TO_PAPERLESS, True)
    for entry in entries:
        meta = dict(entry.meta)
        row = conn.execute(
            "INSERT INTO eintrag (modul, extern_id, art, titel, absender, absender_adresse, "
            "text, empfangen, link, meta) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (modul, extern_id) DO NOTHING RETURNING id",
            (entry.module, entry.external_id, entry.kind, entry.title[:300],
             meta.pop("absender", ""), meta.pop("adresse", ""), entry.text, entry.received,
             entry.link, json.dumps(meta, ensure_ascii=False))).fetchone()
        if not row:
            continue
        new += 1
        if entry.attachments:
            conn.commit()   # die Mail steht, auch wenn das Ablegen der Anhaenge scheitert
            try:
                anhaenge.save(conn, row[0], entry.attachments, to_paperless)
                conn.commit()
            except (OSError, psycopg.Error):   # Ablage nicht beschreibbar: Die Anhaenge lassen sich nachholen
                conn.rollback()
    conn.commit()
    return new


def pending_entries(conn: psycopg.Connection) -> list[int]:
    return [row[0] for row in conn.execute(
        "SELECT e.id FROM eintrag e LEFT JOIN aufgabe a ON a.eintrag_id = e.id "
        "WHERE a.id IS NULL ORDER BY 1")]


def entry_context(conn: psycopg.Connection, entry_id: int) -> tuple[str, str]:
    """(Kopfdaten als Steckbrief-Text, Volltext) eines Eintrags."""
    row = conn.execute("SELECT art, titel, absender, absender_adresse, empfangen, text, "
                       "meta->>'konto' FROM eintrag WHERE id = %s", (entry_id,)).fetchone()
    if not row:
        return "", ""
    kind, title, sender, address, received, text, account = row
    lines = [f"Art: {'E-Mail' if kind == 'mail' else kind}", f"Von: {sender} <{address}>",
             f"Betreff: {title}"]
    if received:
        lines.append(f"Empfangen: {received:%d.%m.%Y}")
    if account:
        lines.append(f"Postfach: {account}")
    files = anhaenge.context(conn, entry_id)
    return "\n".join(lines), f"{text}\n\n{files}" if files else text


# Ein Hinweis, der nach anderen Schreiben fragt: "such", "sichte den Verlauf", "Briefe der WWK", "Kontaktdaten"
SEARCH_WISH = re.compile(r"such|sicht|verlauf|\bbriefe?n?\b|schreiben|unterlagen|archiv|ablage|nachseh|nachschau|kontakt|bezug",
                         re.IGNORECASE)
OWN_TASK = ("Eigene Aufgabe des Nutzers, es gibt kein Schreiben dazu.\nAufgabe: {titel}\nNotiz: {notiz}\n"
            "Nenne konkrete Schritte, Paragraphen, Fristen oder Kontaktdaten nur, wenn sie unter ARCHIV stehen, und sag, "
            "aus welchem Schreiben; alles andere kennzeichne als allgemeinen Hinweis.")


def card_archive(conn: psycopg.Connection, query: str, task: dict, embed: Callable | None = None, *,
                 today: date | None = None, always: bool = False) -> str:
    """Was eine Karte aus dem ganzen Archiv mitbekommt: bei einer Listenfrage ("alle Briefe der WWK zu Kindern")
    die vollstaendige Liste mit Fundstellen im Text, dazu die besten Textstellen aus Briefen und Mails. Nur fuer
    lokale Modelle. always=False: nur, wenn der Hinweis nach anderen Schreiben fragt."""
    query = (query or "").strip()
    if not (always or SEARCH_WISH.search(query)):
        return ""
    parts = []
    wanted = listen.detect(query, today or date.today()) if query else None
    def undo() -> None:   # die Suche darf die Karte nie aufhalten
        try:
            conn.rollback()
        except Exception:
            pass
    if wanted:
        try:
            parts.append(listen.block(listen.compute(conn, wanted), shown=False))
        except Exception:
            undo()
    try:
        found = archiv.passages(conn, f"{query}\n{task.get('titel') or ''}".strip(), embed, limit=5)
    except Exception:
        undo()
        found = []
    own = (task.get("dokument_id"), task.get("eintrag_id"))   # das eigene Schreiben steht schon da
    found = [item for item in found if item.get("ref") not in (own[1] if item.get("art") == "mail" else own[0], None)]
    if found:
        parts.append("TEXTSTELLEN:\n" + auftrag.archive_block(found))
    return "\n\n".join(parts)


def with_archive(text: str, archive: str) -> str:
    """Das Schreiben (gekuerzt, damit Platz bleibt) und dahinter, was die App im Archiv gefunden hat."""
    if not archive:
        return text
    return (f"{text[:4500]}\n\nARCHIV (von der App fuer diese Karte aus allen Briefen und Mails herausgesucht; "
            f"nicht das Schreiben dieser Karte):\n{archive[:3500]}")


def task_context(conn: psycopg.Connection, task: dict) -> tuple[str, str]:
    """Kontext einer Aufgabe, egal ob sie aus einem Brief oder einem Eintrag stammt."""
    if task.get("eintrag_id"):
        return entry_context(conn, task["eintrag_id"])
    return document_context(conn, task.get("dokument_id") or 0)


BULK_REASON = "Rundschreiben oder Newsletter; nicht ausgewertet."
ARCHIVE_REASON = "Ältere Mail aus dem Rückblick: archiviert und durchsuchbar, ohne Karte."
ROUTINE_REASON = "{art}: abgelegt, ohne Karte."


def prepare_entry(conn: psycopg.Connection, extract: Callable[..., dict], entry_id: int,
                  today: date | None = None, model: str = "") -> str:
    """Wie prepare(), aber fuer einen Eintrag. Massenmails werden ohne KI-Aufruf abgelegt."""
    today = today or date.today()
    row = conn.execute("SELECT titel, absender_adresse, meta, absender FROM eintrag WHERE id = %s",
                       (entry_id,)).fetchone()
    if not row:
        raise LookupError(f"Eintrag {entry_id} nicht gefunden")
    title, address, meta, sender = row
    bulk = (meta or {}).get("massenmail") == "ja"
    tags, kind = schlagworte.auto_tags(conn, title=title, sender=sender, address=address, bulk=bulk)
    read_by = ""   # welches Modell die Karte geschrieben hat; leer, wenn ohne KI abgelegt wurde
    if (meta or {}).get("nur_archiv") == "ja":   # aeltere Mail aus dem Rueckblick: ohne KI, ohne Karte
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": title,
                                    "begruendung": ARCHIVE_REASON}, today)
    elif bulk:
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": title,
                                    "begruendung": BULK_REASON}, today)
    elif regeln.files_unseen(conn, title, sender, address):   # deine Regel fuer diesen Absender
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": title,
                                    "begruendung": regeln.RULE_REASON.format(name=sender or address)}, today)
    elif kind in schlagworte.ROUTINE and regeln.rule_for(conn, sender, address) != regeln.CARD:   # Bestellung, Versand, Konto-Hinweis: ablegen, ohne KI und ohne Karte
        rec = empfehlung.normalize({"aktion": "ablegen", "titel": title,
                                    "begruendung": ROUTINE_REASON.format(art=kind)}, today)
    else:
        brief, text = entry_context(conn, entry_id)
        brief = with_knowledge(conn, brief, text)
        threads = vorgaenge.names(conn)
        conn.commit()   # nichts offen halten, waehrend die KI rechnet
        rec = empfehlung.recommend(extract, text, brief, today=today, threads=threads)
        read_by = model
        rec["vorgang"] = vorgaenge.supported(conn, rec["vorgang"], sender, address, f"{title}\n{text}")
        if rec["aktion"] == "email" and not rec["email"]["an"]:
            rec["email"]["an"] = address   # Antwort geht an den Absender der Mail
    status = "abgelegt" if rec["aktion"] == "ablegen" else "offen"
    due = date.fromisoformat(rec["faellig"]) if rec["faellig"] else None
    if due and due > today + timedelta(days=730):
        due = None
    conn.execute(
        "INSERT INTO aufgabe (eintrag_id, titel, grund, faellig, status, empfehlung, schlagworte, modell) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (eintrag_id) DO NOTHING",
        (entry_id, rec["titel"], rec["begruendung"], due, status,
         json.dumps(rec, ensure_ascii=False), tags, read_by[:120]))
    conn.commit()
    return status


def backfill_notices(conn: psycopg.Connection, today: date | None = None, apply: bool = False,
                     only: list[int] | None = None) -> list[dict[str, Any]]:
    """Rueckwirkend die Kartenregeln (Beitragserhoehung mit Sonderkuendigungsrecht, angefragtes befristetes
    Angebot) auf Briefe anwenden, die vor der Regel als "zur Kenntnis" abgelegt wurden. Die Frist zaehlt ab dem
    Datum des Schreibens; ist sie vorbei, hat die Karte keine Frist und sagt das. Ohne apply wird nur gezaehlt.
    Gibt je Treffer Aufgabe, Dokument, Regel, alten Status und Frist zurueck (ohne Inhalt des Schreibens)."""
    today = today or date.today()
    rows = conn.execute(
        "SELECT a.id, a.paperless_id, a.status, a.empfehlung, coalesce(d.datum, a.erstellt::date) "
        "FROM aufgabe a JOIN dokument d ON d.paperless_id = a.paperless_id "
        "WHERE a.status IN ('abgelegt', 'angenommen') AND a.empfehlung IS NOT NULL "
        "AND coalesce(a.empfehlung->>'aktion', '') = 'ablegen' AND coalesce(a.empfehlung->>'regel', '') = '' "
        "AND (%s::int[] IS NULL OR a.paperless_id = ANY(%s)) ORDER BY a.id", (only, only)).fetchall()
    found = []
    for task_id, doc_id, status, rec, written in rows:
        _, text = document_context(conn, doc_id)
        new = empfehlung.notice(rec, text, written)
        if new.get("aktion") != "todo":
            continue
        due = date.fromisoformat(new["faellig"]) if new.get("faellig") else None
        when = f"{written.day}.{written.month}.{written.year}"
        reason = new["begruendung"]
        if due and due < today:
            reason = re.sub(r": bis \d{1,2}\.\d{1,2}\.\d{4}\.", ".", re.sub(r" Das geht bis \d{1,2}\.\d{1,2}\.\d{4}\.", "", reason))
            reason +=f" Die Frist lief am {due.day}.{due.month}.{due.year} ab."
            due = None
        new = {**new, "begruendung": f"{reason} Nachträglich erkannt (Schreiben vom {when}).",
               "faellig": due.isoformat() if due else "", "rueckwirkend": today.isoformat()}
        found.append({"aufgabe": task_id, "dokument": doc_id, "regel": new["regel"], "status": status,
                      "datum": written.isoformat(), "frist": new["faellig"]})
        if apply:
            conn.execute("UPDATE aufgabe SET status = 'offen', vorher = '', entschieden = NULL, titel = %s, grund = %s, "
                         "faellig = %s, empfehlung = %s WHERE id = %s AND status IN ('abgelegt', 'angenommen')",
                         (new["titel"], new["begruendung"], due, json.dumps(new, ensure_ascii=False), task_id))
    if apply:
        conn.commit()
    return found


def unproven(conn: psycopg.Connection, second: str, limit: int = 2) -> list[int]:
    """Schreiben der letzten zwei Wochen, die ein anderes Modell als `second` abgelegt hat, obwohl es
    eine Aufgabe vermutete (der Beleg fehlte), und die noch kein zweites Modell gelesen hat. Neueste zuerst."""
    return [row[0] for row in conn.execute(
        "SELECT id FROM aufgabe WHERE status = 'abgelegt' AND modell <> '' AND modell <> %s AND coalesce(empfehlung->>'vermutung', '') <> '' "
        "AND coalesce(empfehlung->>'zweitlesung', '') = '' AND erstellt > now() - interval '14 days' "
        "ORDER BY id DESC LIMIT %s", (second, limit))]


def second_reading(conn: psycopg.Connection, extract: Callable[..., dict], task_id: int, model: str,
                   today: date | None = None) -> str:
    """Laesst ein zweites, groesseres lokales Modell ein Schreiben lesen, bei dem das erste eine
    Aufgabe vermutete, aber keinen Beleg nannte. Findet es einen Satz, der etwas verlangt, wird
    daraus eine Karte ("karte"). Sonst gilt das Schreiben als geprueft und zaehlt nicht mehr zu
    den unsicheren ("nichts"). Es gelten dieselben Regeln wie bei der ersten Lesung."""
    today = today or date.today()
    task = get_task(conn, task_id)
    if task["status"] != "abgelegt":
        return "nichts"
    brief, text = task_context(conn, task)
    brief = with_knowledge(conn, brief, text)
    threads = vorgaenge.names(conn)
    conn.commit()   # nichts offen halten, waehrend die KI rechnet
    rec = empfehlung.recommend(extract, text, brief, today=today, threads=threads)
    first = (task["empfehlung"] or {}).get("vermutung", "")
    if rec["aktion"] == "ablegen":
        conn.execute("UPDATE aufgabe SET empfehlung = (empfehlung - 'vermutung') || %s::jsonb WHERE id = %s AND status = 'abgelegt'",
                     (json.dumps({"zweitlesung": "nichts", "vermutung_erste_lesung": first}, ensure_ascii=False), task_id))
        conn.commit()
        return "nichts"
    rec["zweitlesung"], rec["vermutung_erste_lesung"] = "karte", first
    rec["vorgang"] = vorgaenge.supported(conn, rec["vorgang"], task["absender"], task["absender_adresse"], f"{brief}\n{text}")
    due = date.fromisoformat(rec["faellig"]) if rec["faellig"] else None
    if due and due > today + timedelta(days=730):
        due = None
    conn.execute("UPDATE aufgabe SET status = 'offen', titel = %s, grund = %s, faellig = %s, empfehlung = %s, modell = %s "
                 "WHERE id = %s AND status = 'abgelegt'",
                 (rec["titel"], rec["begruendung"], due, json.dumps(rec, ensure_ascii=False), model[:120], task_id))
    conn.commit()
    return "karte"


QUALITY = """
SELECT modell,
       count(*) FILTER (WHERE status IN ('angenommen', 'erledigt')),
       count(*) FILTER (WHERE status IN ('angenommen', 'erledigt') AND jsonb_array_length(coalesce(verlauf, '[]'::jsonb)) > 0),
       count(*) FILTER (WHERE status = 'verworfen'),
       count(*) FILTER (WHERE status IN ('offen', 'spaeter')),
       count(*) FILTER (WHERE status = 'abgelegt' AND coalesce(empfehlung->>'vermutung', '') <> ''),
       count(*) FILTER (WHERE status = 'abgelegt' AND coalesce(empfehlung->>'vermutung', '') = '')
FROM aufgabe WHERE modell <> '' GROUP BY modell ORDER BY count(*) DESC
"""


def card_quality(conn: psycopg.Connection) -> list[dict]:
    """Je Lesemodell, was aus seinen Vorschlaegen wurde. Die Quote ist der Anteil der Karten, die
    du ausgefuehrt hast, an allen, die du entschieden hast."""
    out = []
    for model, done, changed, filed, waiting, unproven, noted in conn.execute(QUALITY).fetchall():
        decided = done + filed
        out.append({"modell": model, "ausgefuehrt": done, "davon_geaendert": changed, "nur_abgelegt": filed, "offen": waiting,
                    "ohne_beleg": unproven, "zur_kenntnis": noted, "quote": round(100 * done / decided) if decided else None})
    return out


def to_card(conn: psycopg.Connection, task_id: int) -> None:
    """Holt ein abgelegtes Schreiben doch als Karte in den Eingang ("bitte einordnen"). Die Karte
    behauptet nichts: Du entscheidest, ob daraus eine Aufgabe wird."""
    row = conn.execute("SELECT status, empfehlung FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
    if not row:
        raise LookupError(f"Eintrag {task_id} nicht gefunden")
    if row[0] not in ("abgelegt", "verworfen"):
        raise ValueError("Nur abgelegte Schreiben lassen sich als Karte zurückholen.")
    rec = empfehlung.normalize({**(row[1] or {}), "aktion": "todo", "begruendung": "Von dir aus der Ablage geholt."}, date.today())
    conn.execute("UPDATE aufgabe SET status = 'offen', entschieden = NULL, grund = %s, empfehlung = %s WHERE id = %s",
                 (rec["begruendung"], json.dumps(rec, ensure_ascii=False), task_id))
    conn.commit()


LIST_SQL = """
SELECT a.id, a.titel, a.grund, a.faellig, a.status, a.notiz, a.paperless_id, a.empfehlung,
       a.verlauf, coalesce(d.titel, e.titel), coalesce(d.absender, e.absender), d.kategorie,
       coalesce(d.kurzfassung, left(e.text, 600)), coalesce(d.datum, e.empfangen::date),
       a.eintrag_id,
       CASE WHEN a.paperless_id IS NULL AND a.eintrag_id IS NULL THEN 'eigen'
            ELSE coalesce(e.art, 'brief') END,
       coalesce(e.absender_adresse, ''), a.geplant, a.wiederholung, a.herkunft, a.schlagworte,
       (SELECT count(*) FROM eintrag_anhang x WHERE x.eintrag_id = a.eintrag_id)
FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id
     LEFT JOIN eintrag e ON e.id = a.eintrag_id
WHERE {where}
ORDER BY a.uebersprungen NULLS FIRST, a.faellig NULLS LAST, a.id
"""
LIST_COLUMNS = ["id", "titel", "grund", "faellig", "status", "notiz", "dokument_id",
                "empfehlung", "verlauf", "dokument_titel", "absender", "kategorie",
                "kurzfassung", "dokument_datum", "eintrag_id", "quelle", "absender_adresse",
                "geplant", "wiederholung", "herkunft", "schlagworte", "anhaenge"]


def _rows(conn: psycopg.Connection, where: str, params: tuple) -> list[dict]:
    tasks = [dict(zip(LIST_COLUMNS, row))
             for row in conn.execute(LIST_SQL.format(where=where), params).fetchall()]
    threads = vorgaenge.of_tasks(conn, [task["id"] for task in tasks])   # in welchen Vorgaengen es schon haengt
    for task in tasks:
        task["vorgaenge"] = threads.get(task["id"], [])
        task["schlagworte"] = list(task["schlagworte"] or [])
        for key in ("faellig", "dokument_datum", "geplant"):
            task[key] = task[key].isoformat() if task[key] else None
    return tasks


def list_tasks(conn: psycopg.Connection, status: str = "offen") -> list[dict]:
    if status not in STATES:
        raise ValueError(f"Unbekannter Status: {status}")
    if status == "offen":  # faellige Wiedervorlagen gehoeren wieder auf den Stapel
        return _rows(conn, "a.status = 'offen' OR (a.status = 'spaeter' "
                           "AND a.wiedervorlage <= current_date)", ())
    return _rows(conn, "a.status = %s", (status,))


def get_task(conn: psycopg.Connection, task_id: int) -> dict:
    rows = _rows(conn, "a.id = %s", (task_id,))
    if not rows:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    return rows[0]


def decide(conn: psycopg.Connection, task_id: int, action: str, *, titel: str | None = None,
           faellig: date | None = None, notiz: str | None = None, grund: str | None = None,
           tage: int = 7) -> dict:
    """Wendet eine Entscheidung an. `tage` gilt fuer 'spaeter' (Wiedervorlage).

    'zuruecksetzen' ist das Rueckgaengig der letzten Entscheidung: Eine Aufgabe, die schon
    angenommen war (sie stand in "Heute"), steht danach wieder dort; eine Karte aus dem Eingang
    liegt wieder im Eingang. Die Antwort nennt mit "zurueck_nach", wohin sie ging."""
    if action not in ACTIONS:
        raise ValueError(f"Unbekannte Aktion: {action}. Erlaubt: {sorted(ACTIONS)}")
    status = ACTIONS[action]
    before = conn.execute("SELECT status, vorher FROM aufgabe WHERE id = %s FOR UPDATE", (task_id,)).fetchone()
    if not before:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    back = None
    if action == "zuruecksetzen":
        was_planned = before[1] == "angenommen" and before[0] in ("erledigt", "spaeter", "verworfen")
        status = "angenommen" if was_planned else "offen"
        back = "heute" if was_planned else "eingang"
        if before[0] == "erledigt":
            _undo_repeat(conn, task_id)
    resubmit = date.today() + timedelta(days=max(1, tage)) if status == "spaeter" else None
    row = conn.execute(
        "UPDATE aufgabe SET status = %s, vorher = %s, entschieden = now(), wiedervorlage = %s, "
        "titel = coalesce(%s, titel), faellig = coalesce(%s, faellig), "
        "notiz = coalesce(%s, notiz), verwerf_grund = coalesce(%s, verwerf_grund) "
        "WHERE id = %s RETURNING id, titel, status, faellig",
        (status, "" if action == "zuruecksetzen" else before[0], resubmit, titel, faellig, notiz, grund, task_id)).fetchone()
    follow_up = _repeat(conn, task_id) if status == "erledigt" else None
    conn.execute("UPDATE aufgabe SET folge = %s WHERE id = %s", (follow_up["id"] if follow_up else None, task_id))
    conn.commit()
    out = {"id": row[0], "titel": row[1], "status": row[2],
           "faellig": row[3].isoformat() if row[3] else None, "naechste": follow_up}
    if back:
        out["zurueck_nach"] = back
    return out


def _undo_repeat(conn: psycopg.Connection, task_id: int) -> None:
    """Rueckgaengig nach dem Erledigen einer wiederkehrenden Aufgabe: Die dabei angelegte naechste
    verschwindet wieder, und diese hier wiederholt sich wieder. Nur solange du die naechste noch
    nicht angefasst hast; sonst bleibt sie stehen."""
    row = conn.execute("SELECT f.id, f.wiederholung FROM aufgabe a JOIN aufgabe f ON f.id = a.folge "
                       "WHERE a.id = %s AND f.status = 'angenommen' AND f.vorher = ''", (task_id,)).fetchone()
    if not row or row[1] not in REPEATS:
        return
    conn.execute("UPDATE aufgabe SET wiederholung = %s WHERE id = %s", (row[1], task_id))
    conn.execute("DELETE FROM aufgabe WHERE id = %s", (row[0],))


def _repeat(conn: psycopg.Connection, task_id: int) -> dict | None:
    """Legt nach dem Erledigen einer wiederkehrenden Aufgabe die naechste an. Sie uebernimmt
    Titel, Notiz, Wiederholung und die Vorgaenge; die erledigte wiederholt sich nicht mehr."""
    row = conn.execute("SELECT titel, notiz, faellig, geplant, wiederholung, empfehlung "
                       "FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
    if not row or row[4] not in REPEATS:
        return None
    title, note, due, planned, repeat, rec = row
    base = planned or due or date.today()
    following = next_occurrence(base, repeat)
    while following <= date.today():   # lange liegen geblieben: nicht in der Vergangenheit anlegen
        following = next_occurrence(following, repeat)
    new_id = conn.execute(
        "INSERT INTO aufgabe (titel, grund, faellig, geplant, status, notiz, empfehlung, "
        "wiederholung, entschieden) VALUES (%s, 'Wiederkehrende Aufgabe.', %s, %s, 'angenommen', "
        "%s, %s, %s, now()) RETURNING id",
        (title, following if due else None, following if (planned or not due) else None, note,
         json.dumps(rec, ensure_ascii=False), repeat)).fetchone()[0]
    conn.execute("INSERT INTO vorgang_eintrag (vorgang_id, art, aufgabe_id) "
                 "SELECT vorgang_id, 'aufgabe', %s FROM vorgang_eintrag WHERE aufgabe_id = %s",
                 (new_id, task_id))
    conn.execute("UPDATE aufgabe SET wiederholung = '' WHERE id = %s", (task_id,))
    return {"id": new_id, "am": following.isoformat()}


def set_repeat(conn: psycopg.Connection, task_id: int, repeat: str) -> None:
    if repeat and repeat not in REPEATS:
        raise ValueError(f"Unbekannte Wiederholung: {repeat}")
    if not conn.execute("UPDATE aufgabe SET wiederholung = %s WHERE id = %s",
                        (repeat, task_id)).rowcount:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    conn.commit()


def create_own(conn: psycopg.Connection, title: str, due: date | None = None, note: str = "",
               planned: date | None = None) -> int:
    """Eine Aufgabe, die du selbst anlegst. Sie ist sofort angenommen und steht im Plan."""
    title = title.strip()[:200]
    if not title:
        raise ValueError("Der Titel fehlt")
    rec = empfehlung.normalize({"aktion": "todo", "titel": title, "begruendung": "Selbst angelegt.",
                                "faellig": due.isoformat() if due else ""}, date.today())
    task_id = conn.execute(
        "INSERT INTO aufgabe (titel, grund, faellig, geplant, status, notiz, empfehlung, "
        "entschieden) VALUES (%s, 'Selbst angelegt.', %s, %s, 'angenommen', %s, %s, now()) "
        "RETURNING id", (title, due, planned, note.strip()[:2000],
                         json.dumps(rec, ensure_ascii=False))).fetchone()[0]
    conn.commit()
    return task_id


def skip(conn: psycopg.Connection, task_id: int) -> None:
    """Legt eine Karte ans Ende des Stapels. Sie bleibt offen und kommt nach allen anderen
    wieder dran; wer mehrfach ueberspringt, dreht den Stapel im Kreis."""
    if not conn.execute("UPDATE aufgabe SET uebersprungen = now() WHERE id = %s",
                        (task_id,)).rowcount:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    conn.commit()


MAX_EXTERNAL_OPEN = 30   # so viele unentschiedene Vorschlaege von aussen duerfen im Stapel liegen


def propose_external(conn: psycopg.Connection, title: str, due: date | None = None,
                     note: str = "", thread: str = "", origin: str = "claude") -> int:
    """Eine Aufgabe, die eine Online-KI vorschlaegt. Sie landet als Karte im Stapel und gilt erst,
    wenn du sie annimmst. Titel und Notiz sind fremder Text und bleiben reine Daten."""
    title = " ".join(title.split())[:200]
    if not title:
        raise ValueError("Der Titel fehlt")
    waiting = conn.execute("SELECT count(*) FROM aufgabe WHERE herkunft = %s AND status = 'offen'",
                           (origin,)).fetchone()[0]
    if waiting >= MAX_EXTERNAL_OPEN:
        raise OverflowError(f"Es liegen schon {waiting} unentschiedene Vorschläge im Stapel")
    reason = "Vorschlag von Claude (über MCP)."
    rec = empfehlung.normalize({"aktion": "todo", "titel": title, "begruendung": reason,
                                "faellig": due.isoformat() if due else "",
                                "vorgang": thread.strip()[:80]}, date.today())
    task_id = conn.execute(
        "INSERT INTO aufgabe (titel, grund, faellig, status, notiz, empfehlung, herkunft) "
        "VALUES (%s, %s, %s, 'offen', %s, %s, %s) RETURNING id",
        (title, reason, due, note.strip()[:2000], json.dumps(rec, ensure_ascii=False),
         origin)).fetchone()[0]
    conn.commit()
    return task_id


def edit(conn: psycopg.Connection, task_id: int, *, title: str, due: date | None,
         planned: date | None, note: str) -> None:
    """Aendert eine Aufgabe von Hand. Leere Tage loeschen den Tag. Der Titel und die Faelligkeit
    stehen auch in der Empfehlung der Karte und werden dort mitgezogen."""
    title = title.strip()[:200]
    if not title:
        raise ValueError("Der Titel fehlt")
    row = conn.execute("SELECT empfehlung FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
    if not row:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    rec = row[0] if isinstance(row[0], dict) else {}
    if rec:
        rec = {**rec, "titel": title, "faellig": due.isoformat() if due else ""}
    conn.execute("UPDATE aufgabe SET titel = %s, faellig = %s, geplant = %s, notiz = %s, "
                 "empfehlung = %s WHERE id = %s",
                 (title, due, planned, note.strip()[:2000],
                  json.dumps(rec, ensure_ascii=False) if rec else None, task_id))
    conn.commit()


RESTACK_DEFAULT = ("Der Nutzer hat diese Aufgabe angenommen, kommt aber nicht voran. Ueberlege, wie "
                   "sie sich konkret erledigen laesst: als E-Mail-Entwurf, als Termin oder als "
                   "To-do mit klaren Schritten.")


def restack(conn: psycopg.Connection, task_id: int, hint: str = "") -> dict:
    """Legt eine angenommene Aufgabe zurueck auf den Stapel. Die Karte ist sofort wieder im
    Eingang; rework() laesst die KI danach eine neue Bearbeitung ausarbeiten."""
    task = get_task(conn, task_id)
    conn.execute("UPDATE aufgabe SET status = 'offen', entschieden = NULL, wiedervorlage = NULL, "
                 "uebersprungen = NULL WHERE id = %s", (task_id,))
    add_to_history(conn, task_id, "du", "Zurück in den Stapel" + (f": {hint.strip()[:500]}"
                                                                  if hint.strip() else ""))
    conn.commit()
    return task


def rework(conn: psycopg.Connection, extract: Callable[..., dict], task_id: int,
           hint: str = "", today: date | None = None, embed: Callable | None = None) -> dict:
    """Die KI ueberlegt sich fuer eine Karte auf dem Stapel eine neue Bearbeitung."""
    task = get_task(conn, task_id)
    own = task["quelle"] == "eigen" or not (task.get("dokument_id") or task.get("eintrag_id"))
    if own:
        brief, text = "", OWN_TASK.format(titel=task["titel"], notiz=task["notiz"] or "-")
    else:
        brief, text = task_context(conn, task)
    text = with_archive(text, card_archive(conn, hint, task, embed, today=today, always=own))
    brief = with_knowledge(conn, brief, text)
    conn.commit()   # waehrend die KI rechnet, bleibt nichts gesperrt
    wish = RESTACK_DEFAULT + (" Hinweis des Nutzers: " + hint.strip()[:500] if hint.strip() else "")
    rec = empfehlung.recommend(extract, text, brief, today=today or date.today(),
                               previous=task["empfehlung"], feedback=wish)
    save_recommendation(conn, task_id, rec)
    add_to_history(conn, task_id, "ki", "Neuer Vorschlag: " + rec["begruendung"])
    return rec


def revise(conn: psycopg.Connection, extract: Callable[..., dict], task_id: int, wish: str, *,
           advice: bool = False, today: date | None = None, shown: str | None = None, embed: Callable | None = None) -> dict:
    """Schreibt den Vorschlag einer Karte nach deinem Hinweis neu (advice: nach dem Rat einer zweiten
    KI). Die Karte selbst bleibt, wo sie ist; entschieden wird weiterhin von dir. shown: was im
    Verlauf als dein Hinweis steht, falls das Modell mehr mitbekommt als du getippt hast."""
    task = get_task(conn, task_id)
    own = task["quelle"] == "eigen" or not (task.get("dokument_id") or task.get("eintrag_id"))
    if own:
        brief, text = "", OWN_TASK.format(titel=task["titel"], notiz=task["notiz"] or "-")
    else:
        brief, text = task_context(conn, task)
    text = with_archive(text, card_archive(conn, wish, task, embed, today=today, always=own))
    conn.commit()   # waehrend die KI rechnet, bleibt nichts gesperrt
    rec = empfehlung.recommend(extract, text, brief, today=today or date.today(), previous=task["empfehlung"],
                               **({"advice": wish} if advice else {"feedback": wish}))
    save_recommendation(conn, task_id, rec)
    add_to_history(conn, task_id, "du", "Antwort der KI in die Karte übernehmen" if advice else (shown or wish))
    add_to_history(conn, task_id, "ki", "Vorschlag angepasst: " + rec["begruendung"])
    return get_task(conn, task_id)


def plan(conn: psycopg.Connection, task_id: int, day: date | None) -> None:
    """Legt fest, an welchem Tag du die Aufgabe angehen willst (None: kein Tag)."""
    if not conn.execute("UPDATE aufgabe SET geplant = %s WHERE id = %s",
                        (day, task_id)).rowcount:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    conn.commit()


def save_recommendation(conn: psycopg.Connection, task_id: int, rec: dict[str, Any]) -> None:
    due = date.fromisoformat(rec["faellig"]) if rec.get("faellig") else None
    conn.execute("UPDATE aufgabe SET empfehlung = %s, titel = %s, grund = %s, "
                 "faellig = coalesce(%s, faellig) WHERE id = %s",
                 (json.dumps(rec, ensure_ascii=False), rec["titel"], rec["begruendung"], due,
                  task_id))
    conn.commit()


def add_to_history(conn: psycopg.Connection, task_id: int, role: str, text: str) -> None:
    conn.execute("UPDATE aufgabe SET verlauf = verlauf || %s::jsonb WHERE id = %s",
                 (json.dumps([{"rolle": role, "text": text}], ensure_ascii=False), task_id))
    conn.commit()


def execute(conn: psycopg.Connection, task_id: int, rec: dict[str, Any], *, sent: str = "",
            in_calendar: bool = True) -> dict:
    """Uebernimmt die (ggf. von dir angepasste) Empfehlung mit allen zusaetzlichen Schritten. Was
    nach aussen wirkt (Kalender, Versand, Schlagwort in Paperless), erledigt der Aufrufer; hier wird
    nur der Stand festgehalten. sent: Vermerk, wenn die E-Mail schon gesendet wurde. in_calendar:
    False, wenn der Termin nicht eingetragen werden konnte und du ihn als Datei bekommst."""
    action = rec["aktion"]
    status, lines, due = "angenommen", [], None
    for kind in empfehlung.actions_of(rec):
        if kind == "email":
            lines.append(sent or f"E-Mail-Entwurf: {rec['email']['betreff']}")
        elif kind == "termin":
            if action == "termin":
                due = date.fromisoformat(rec["termin"]["datum"])
            lines.append(("Im Kalender eingetragen: " if in_calendar else "Termin als Datei übergeben: ")
                         + rec["termin"]["titel"])
        elif kind == "todo":
            lines.extend(f"- {step}" for step in rec["todo"]["schritte"])
        elif kind == "vormerken_steuer":
            status = "erledigt"
            lines.append(f"Vorgemerkt fuer Steuererklaerung {rec['vormerken']['steuerjahr']}")
        else:
            status = "abgelegt"
    note = "\n".join(lines)
    if empfehlung.also_tax(rec):
        note = (note + "\n" if note else "") + \
            f"Vorgemerkt fuer Steuererklaerung {rec['vormerken']['steuerjahr']}"
    row = conn.execute(
        "UPDATE aufgabe SET status = %s, vorher = status, entschieden = now(), empfehlung = %s, titel = %s, "   # vorher: der Stand davor, fuer "Rueckgaengig"
        "notiz = %s, faellig = coalesce(%s, faellig) WHERE id = %s RETURNING id, status",
        (status, json.dumps(rec, ensure_ascii=False), rec["titel"], note, due,
         task_id)).fetchone()
    if not row:
        raise LookupError(f"Aufgabe {task_id} nicht gefunden")
    if action == "vormerken_steuer" or empfehlung.also_tax(rec):
        # auch als Schlagwort: So findet die Suche und der Filter alles fuer ein Steuerjahr, Briefe wie Mails
        tag = f"Steuer {rec['vormerken']['steuerjahr']}"
        conn.execute("UPDATE aufgabe SET schlagworte = array_append(schlagworte, %s) "
                     "WHERE id = %s AND NOT (%s = ANY(schlagworte))", (tag, task_id, tag))
    conn.commit()
    return {"id": row[0], "status": row[1], "aktion": action, "aktionen": empfehlung.actions_of(rec)}


def load_pseudonyms(conn: psycopg.Connection, task_id: int) -> dict[str, str]:
    row = conn.execute("SELECT pseudonyme FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
    return dict(row[0]) if row and row[0] else {}


def save_pseudonyms(conn: psycopg.Connection, task_id: int, mapping: dict[str, str]) -> None:
    conn.execute("UPDATE aufgabe SET pseudonyme = %s WHERE id = %s",
                 (json.dumps(mapping, ensure_ascii=False), task_id))
    conn.commit()
