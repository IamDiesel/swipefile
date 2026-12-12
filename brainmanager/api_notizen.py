"""Notizen an Vorgaengen und Gespraeche mit der KI, die bleiben.

Eine Notiz ist ein von Hand geschriebener Eintrag in der Zeitleiste eines Vorgangs. Sie hat eine Adresse (notiz:12),
laesst sich bearbeiten und verweist in beide Richtungen: Nennt ihr Text eine Adresse (brief:412, aufgabe:7), steht die
Notiz danach auch an diesem Eintrag; ueber "Zuordnen" haengt sie an einem Termin, einer Aufgabe, einem Schreiben.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_notizen.<name>.
"""

from __future__ import annotations

from datetime import date

import psycopg
from fastapi import Depends
from pydantic import BaseModel

from . import api as kern
from .core import adressen, gespraeche, policy, vorgaenge
from .core.db import connect
from .core.policy import cloud_view, local_only_categories, redact
from .core.search import query_terms

MENTIONS = 40          # so viele Adressen im Text einer Notiz werden zu Verweisen
THREAD_ENTRIES = 30    # so viele Eintraege der Zeitleiste sieht das Modell im Gespraech zum Vorgang
THREAD_NOTE_CHARS = 1500
THREAD_NOTES_TOTAL = 4500
OPENED_ENTRIES, OPENED_NOTE_CHARS, OPENED_NOTES_TOTAL = 12, 500, 1200   # ein Vorgang, der im normalen Gespraech nur offen ist


# ---- Notizen ------------------------------------------------------------------------------------

def mentions(conn: psycopg.Connection, entry_id: int) -> dict:
    """Macht die Adressen im Text einer Notiz zu Verweisen (und nimmt Verweise zurueck, deren Adresse nicht mehr im
    Text steht). Von Hand gesetzte Verknuepfungen bleiben unberuehrt."""
    entry = vorgaenge.get_entry(conn, entry_id)
    source, own_thread = adressen.make("notiz", entry_id), adressen.make("vorgang", entry["vorgang_id"])
    wanted, unknown = [], []
    for kind, ref in adressen.IN_TEXT.findall(f"{entry['titel']}\n{entry['text']}")[:MENTIONS]:
        address = adressen.make(kind.lower(), int(ref))
        if address in (source, own_thread):
            continue
        if adressen.describe(conn, address) is None:
            unknown.append(address)
            continue
        target = kern.api_artefakte._canonical(conn, kind.lower(), int(ref))   # eine Karte steht fuer ihr Schreiben
        if target not in wanted:
            wanted.append(target)
    have = {target: (link_id, by_hand) for link_id, target, by_hand in
            conn.execute("SELECT id, zu, von_hand FROM verknuepfung WHERE von = %s", (source,)).fetchall()}
    for target in wanted:
        if target not in have:
            adressen.link(conn, source, target, by_hand=False)
    for target, (link_id, by_hand) in have.items():
        if not by_hand and target not in wanted:
            conn.execute("DELETE FROM verknuepfung WHERE id = %s", (link_id,))
    conn.commit()
    return {"verweise": len(wanted), "unbekannt": list(dict.fromkeys(unknown))}


def _note_out(conn: psycopg.Connection, entry_id: int) -> dict:
    entry = vorgaenge.get_entry(conn, entry_id)
    address = adressen.make("notiz", entry_id)
    links = {target: (link_id, by_hand) for link_id, target, by_hand in
             conn.execute("SELECT id, zu, von_hand FROM verknuepfung WHERE von = %s ORDER BY id", (address,)).fetchall()}
    targets = []
    for target, (link_id, by_hand) in links.items():
        item = adressen.describe(conn, target)
        if item:
            targets.append({**item, "verknuepfung_id": link_id, "aus_text": not by_hand})
    return {**entry, "adresse": address, "verweise": targets, "dazu": adressen.linked_to(conn, address),
            "kommentare": len(adressen.comments(conn, address))}


class NoteBody(BaseModel):
    titel: str | None = None
    text: str | None = None
    datum: date | None = None
    art: str | None = None


@kern.app.get("/api/notizen/{entry_id}")
def note_get(entry_id: int, user: str = Depends(kern.login)) -> dict:
    """Eine Notiz mit vollem Text, ihren Verweisen und dem, was auf sie verweist."""
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        return kern._thread_errors(lambda: _note_out(conn, entry_id))


@kern.app.post("/api/notizen/{entry_id}")
def note_update(entry_id: int, body: NoteBody, user: str = Depends(kern.login)) -> dict:
    """Aendert eine Notiz. Adressen im Text (brief:412) werden zu Verweisen."""
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        kern._thread_errors(lambda: vorgaenge.update_entry(conn, entry_id, body.model_dump()))
        found = mentions(conn, entry_id)
        return {**_note_out(conn, entry_id), "unbekannt": found["unbekannt"]}


# ---- Gespraeche, die bleiben ------------------------------------------------------------------

class TalkBody(BaseModel):
    titel: str = ""


@kern.app.get("/api/vorgaenge/{thread_id}/gespraeche")
def talks_list(thread_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        return {"gespraeche": gespraeche.of_thread(conn, thread_id)}


@kern.app.post("/api/vorgaenge/{thread_id}/gespraeche")
def talks_create(thread_id: int, body: TalkBody, user: str = Depends(kern.login)) -> dict:
    """Beginnt ein Gespraech zu diesem Vorgang. Es bleibt, sobald die erste Antwort da ist."""
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        return kern._thread_errors(lambda: gespraeche.create(conn, thread_id, body.titel))


@kern.app.get("/api/gespraeche/{talk_id}")
def talks_get(talk_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        return kern._thread_errors(lambda: gespraeche.get(conn, talk_id))


@kern.app.post("/api/gespraeche/{talk_id}")
def talks_rename(talk_id: int, body: TalkBody, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        kern._thread_errors(lambda: gespraeche.rename(conn, talk_id, body.titel))
    return {"ok": True}


@kern.app.delete("/api/gespraeche/{talk_id}")
def talks_delete(talk_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        kern._thread_errors(lambda: gespraeche.delete(conn, talk_id))
    return {"ok": True}


def keep_turn(body, out: dict, model: dict) -> bool:
    """Haengt Frage und Antwort an das gespeicherte Gespraech, wenn es zum Vorgang des Bereichs gehoert."""
    thread_id = thread_scope(body.bereich)
    try:
        with connect() as conn:
            gespraeche.ensure_schema(conn)
            if thread_id is None or gespraeche.get(conn, body.gespraech)["vorgang_id"] != thread_id:
                return False
            question = body.text.strip() or "(Bild)"
            if body.bilder and body.text.strip():
                question += f" [mit {len(body.bilder)} Bild{'ern' if len(body.bilder) > 1 else ''}]"
            gespraeche.add_turn(conn, body.gespraech, question, out.get("antwort") or "", model["name"], model["ort"])
        return True
    except (LookupError, psycopg.Error):   # das Gespraech wurde inzwischen geloescht: die Antwort gibt es trotzdem
        return False


# ---- Was das Modell im Gespraech sieht ------------------------------------------------------

def thread_scope(scope: str) -> int | None:
    """Die Nummer des Vorgangs aus dem Bereich eines Gespraechs ("vorgang:7"), sonst None."""
    kind, _, value = (scope or "").partition(":")
    return int(value) if kind == "vorgang" and value.isdigit() and 0 < int(value) < 10**9 else None


def _notes_allowed(online: bool) -> bool:
    return not online or policy.cloud_may(policy.NOTES)


def cloud_note(conn: psycopg.Connection, entry_id: int) -> str:
    """Eine Notiz fuer ein Online-Modell: nur mit der Freigabe in den Einstellungen, geschwaerzt. Sonst ""."""
    if not policy.cloud_may(policy.NOTES):
        return ""
    try:
        entry = vorgaenge.get_entry(conn, entry_id)
    except LookupError:
        return ""
    return (f"- notiz:{entry_id} | Notiz | {redact(entry['titel'])} | {entry['datum']} | im Vorgang „{redact(entry['vorgang'])}“\n"
            f"  Text: {redact(' '.join(entry['text'].split())[:adressen.NOTE_CHARS]) or '-'}")


def chat_thread(conn: psycopg.Connection, thread_id: int, online: bool, opened: bool = False) -> str:
    """Der Vorgang fuer das Gespraech: was er ist, seine Zeitleiste, deine Notizen. Ein lokales Modell sieht alles.
    Ein Online-Modell bekommt wie ueberall nur Briefe freigegebener Kategorien, geschwaerzt, und Notizen nur mit Freigabe.
    opened: Der Nutzer hat den Vorgang nur offen, das Gespraech gehoert nicht zu ihm; dann knapper."""
    entries, note_chars, notes_total = (OPENED_ENTRIES, OPENED_NOTE_CHARS, OPENED_NOTES_TOTAL) if opened else (THREAD_ENTRIES, THREAD_NOTE_CHARS, THREAD_NOTES_TOTAL)
    try:
        data = vorgaenge.timeline(conn, thread_id)
    except LookupError:
        return ""
    clean = redact if online else (lambda text: text)
    one_line = lambda text, limit: " ".join(str(text or "").split())[:limit]
    lines = ([f"- vorgang:{thread_id} | Vorgang | {clean(data['name'])} | {data['kategorie']} | {data['status']}"] if opened else
             [f"Dieses Gespraech gehoert zum Vorgang „{clean(data['name'])}“ (vorgang:{thread_id}, {data['kategorie']}, {data['status']}).",
              "Antworte mit Blick auf diesen Vorgang. Nenne Eintraege mit ihrer Adresse."])
    if data["beschreibung"]:
        lines.append("Beschreibung: " + clean(one_line(data["beschreibung"], 400)))
    locked, hidden, shown = local_only_categories(), 0, []
    for entry in data["eintraege"]:
        if entry["quelle"] in vorgaenge.KINDS and entry["aufgabe_id"] is None and entry["art"] != "verweis":
            continue   # Notizen stehen unten in voller Laenge
        if online:
            row = (conn.execute(f"SELECT {', '.join(kern.DOC_COLUMNS)} FROM dokument WHERE paperless_id = %s", (entry["dokument_id"],)).fetchone()
                   if entry["quelle"] == "brief" and entry["dokument_id"] else None)
            view = cloud_view(dict(zip(kern.DOC_COLUMNS, row))) if row else None
            if not view or view.get("nur_lokal") or (view.get("kategorie") or "Sonstiges") in locked:
                hidden += 1
                continue
            shown.append(" | ".join(str(part) for part in (view["datum"], "Brief", view["titel"], view["absender"], entry["adresse"]) if part)
                         + (f" — {one_line(view['kurzfassung'], 200)}" if view.get("kurzfassung") else ""))
            continue
        state = ", ".join(part for part in (f"Stand {entry['status']}" if entry["status"] and entry["aufgabe_id"] else "",
                                            f"fällig {entry['faellig']}" if entry["faellig"] else "") if part)
        shown.append(" | ".join(str(part) for part in (entry["datum"], adressen.NAMES.get(entry["quelle"], entry["quelle"]), entry["titel"],
                                                       entry["absender"], state, entry["adresse"]) if part)
                     + (f" — {one_line(entry['text'], 200)}" if entry["text"] else ""))
    if shown:
        lines.append(f"Zeitleiste, neueste zuerst ({len(shown)} Einträge{', die ersten ' + str(entries) if len(shown) > entries else ''}):")
        lines += ["- " + line for line in shown[:entries]]
    if hidden:
        lines.append(f"{hidden} weitere Einträge sind fuer die Online-KI nicht freigegeben (nur lokal einsehbar).")
    notes = vorgaenge.notes(conn, thread_id)
    if notes and not _notes_allowed(online):
        lines.append(f"{len(notes)} Notizen des Nutzers sind fuer die Online-KI nicht freigegeben.")
    elif notes:
        lines.append("Notizen des Nutzers in diesem Vorgang:")
        room = notes_total
        for note in notes:
            text = one_line(note["text"], min(note_chars, max(room, 0)))
            cut = len(" ".join(note["text"].split())) > len(text)
            lines.append(f"- notiz:{note['id']} | {note['datum']} | {clean(note['titel']) or adressen.NAMES['notiz']}"
                         + (f"\n  {clean(text)}" if text else "") + (" … (gekürzt; den ganzen Text gibt es über die Adresse)" if cut else ""))
            room -= len(text)
    return "\n".join(lines)


def chat_notes(conn: psycopg.Connection, text: str, online: bool, skip_thread: int | None = None) -> str:
    """Notizen, die zur Frage passen, fuer jedes Gespraech: so hat auch "Frag die KI" Zugriff auf das, was du notiert hast."""
    if not _notes_allowed(online):
        return ""
    try:
        terms = [term for term in query_terms(text) if len(term) >= 4][:8]
        if not terms or not conn.execute("SELECT to_regclass('vorgang_eintrag')").fetchone()[0]:
            return ""
        rows = conn.execute(
            "SELECT x.id, x.titel, x.text, x.datum, v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
            "WHERE x.aufgabe_id IS NULL AND x.vertrag_id IS NULL AND x.vorgang_id IS DISTINCT FROM %s "
            "AND lower(x.titel || ' ' || x.text) LIKE ANY(%s) ORDER BY x.datum DESC LIMIT 40",
            (skip_thread, [f"%{term.lower()}%" for term in terms])).fetchall()
    except psycopg.Error:   # darf das Gespraech nie verhindern
        conn.rollback()
        return ""
    clean = redact if online else (lambda value: value)
    ranked = sorted(rows, key=lambda row: -sum(term.lower() in f"{row[1]} {row[2]}".lower() for term in terms))[:3]
    lines = [f"- notiz:{row[0]} | Notiz | {clean(row[1]) or '-'} | {row[3]} | im Vorgang „{clean(row[4])}“\n  Text: {clean(' '.join(row[2].split())[:600]) or '-'}"
             for row in ranked]
    return "\n".join(["Notizen des Nutzers, die zur Frage passen:"] + lines) if lines else ""
