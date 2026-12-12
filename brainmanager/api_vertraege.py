"""Abos, Mitgliedschaften und Vertraege; dazu die Anhaenge von Mails, die an Paperless gehen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_vertraege.<name>.
"""

from __future__ import annotations

import threading
import urllib.parse

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from fastapi.responses import Response

from . import api as kern
from .core import adressen, anhaenge, aufgaben, einstellungen, vertraege, vorgaenge
from .core import zeit
from .core.db import connect


def _contracts(conn):
    aufgaben.ensure_schema(conn)
    vertraege.ensure_schema(conn)


def _contracts_pending() -> int:
    """Wie viele Schreiben noch auf Vertraege geprueft werden (z. B. nach "Neu erkennen")."""
    try:
        with connect() as conn:
            return len(vertraege.unchecked(conn))
    except Exception:
        return 0


@kern.app.get("/api/vertraege")
def contracts_list(user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        _contracts(conn)
        rows = vertraege.list_contracts(conn)
        threads = vorgaenge.of_contracts(conn)
    for row in rows:
        row["vorgaenge"] = threads.get(row["id"], [])
    return {"vertraege": rows, "summe": vertraege.summary(rows), "in_pruefung": pending if (pending := _contracts_pending()) else 0}


@kern.app.post("/api/vertraege")
def contracts_create(body: dict, user: str = Depends(kern.login)) -> dict:
    """Vertrag selbst eintragen; er zaehlt sofort als aktiv."""
    contract = vertraege.normalize({**body, "ist_vertrag": True})
    if contract is None:
        raise HTTPException(400, "Name oder Anbieter fehlt")
    with connect() as conn:
        _contracts(conn)
        return {"id": vertraege.save(conn, contract, status="aktiv", source="eigene Eingabe")}


@kern.app.post("/api/vertraege/neu-erkennen")
def contracts_redetect(lesen: bool = False, user: str = Depends(kern.login)) -> dict:
    """Baut die Vorschlaege neu auf. Ohne lesen: rechnet aus den gespeicherten Antworten der KI neu
    (Sekunden). Mit lesen=true liest die KI alle Schreiben erneut (dauert). Bestaetigte, selbst
    eingetragene und verworfene Vertraege bleiben in beiden Faellen."""
    with connect() as conn:
        _contracts(conn)
        if not lesen:
            def context_of(kind: str, ref: int) -> tuple[str, str]:
                return aufgaben.document_context(conn, ref) if kind == "dokument" else aufgaben.entry_context(conn, ref)
            return vertraege.rejudge(conn, context_of)
        out = vertraege.reset_detection(conn)
    if not kern._prepare_state["laeuft"]:
        threading.Thread(target=kern._prepare_all, daemon=True).start()
    return out


@kern.app.post("/api/vertraege/{contract_id}")
def contracts_update(contract_id: int, body: dict, user: str = Depends(kern.login)) -> dict:
    """Felder aendern oder Status setzen (aktiv, gekuendigt, beendet)."""
    with connect() as conn:
        _contracts(conn)
        try:
            vertraege.update(conn, contract_id, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"id": contract_id}


@kern.app.post("/api/vertraege/{contract_id}/betrag")
def contracts_amount(contract_id: int, body: dict, user: str = Depends(kern.login)) -> dict:
    """Antwort auf die Frage "ein neueres Schreiben nennt einen anderen Beitrag":
    body = {"uebernehmen": true} nimmt den Wert des Schreibens, false behaelt deinen."""
    if not isinstance(body.get("uebernehmen"), bool):
        raise HTTPException(400, "uebernehmen muss true oder false sein.")
    with connect() as conn:
        _contracts(conn)
        try:
            return vertraege.answer_amount(conn, contract_id, body["uebernehmen"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@kern.app.post("/api/vertraege/{contract_id}/zusammenfuehren")
def contracts_merge(contract_id: int, body: dict, user: str = Depends(kern.login)) -> dict:
    """Fuehrt den Vertrag body["mit"] in diesen hinein: Schreiben und Verlauf gehen ueber, der andere verschwindet."""
    with connect() as conn:
        _contracts(conn)
        try:
            return vertraege.merge(conn, contract_id, int(body.get("mit") or 0))
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@kern.app.post("/api/vertraege/schreiben/verschieben")
def contracts_move_letter(body: dict, user: str = Depends(kern.login)) -> dict:
    """Loest ein Schreiben aus seinem Vertrag: body = {art, ref, ziel}; ziel ist die Nummer eines
    anderen Vertrags, "neu" (eigener Vertrag) oder "kein" (gehoert zu keinem Vertrag)."""
    target = body.get("ziel")
    if target not in ("neu", "kein") and not (isinstance(target, int) and not isinstance(target, bool)):
        raise HTTPException(400, "ziel muss die Nummer eines Vertrags, \"neu\" oder \"kein\" sein.")
    if body.get("art") not in ("dokument", "eintrag") or not isinstance(body.get("ref"), int):
        raise HTTPException(400, "art und ref des Schreibens fehlen.")
    with connect() as conn:
        _contracts(conn)
        try:
            return vertraege.move(conn, body["art"], body["ref"], target)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@kern.app.get("/api/eintrag/{entry_id}")
def entry_view(entry_id: int, user: str = Depends(kern.login)) -> dict:
    """Der Inhalt eines Eintrags (z. B. einer E-Mail), wie er lokal gespeichert ist: zum Nachlesen."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        row = conn.execute("SELECT id, art, titel, absender, absender_adresse, empfangen, text, link, meta->>'konto', meta "
                           "FROM eintrag WHERE id = %s", (entry_id,)).fetchone()
        files = anhaenge.of_entry(conn, entry_id) if row else []
    if not row:
        raise HTTPException(404, f"Eintrag {entry_id} nicht gefunden")
    meta = row[9] or {}
    return {"id": row[0], "art": row[1], "titel": row[2], "absender": row[3], "adresse": row[4],
            "empfangen": zeit.to_local(row[5]) if row[5] else None, "text": row[6], "link": row[7], "konto": row[8],
            "anhaenge": files, "anhaenge_namen": meta.get("anhaenge", ""), "anhaenge_stand": meta.get("anhaenge_stand", ""),
            "anhaenge_holbar": anhaenge.can_fetch(meta, len(files))}


@kern.app.post("/api/eintrag/{entry_id}/anhaenge")
def entry_fetch_files(entry_id: int, user: str = Depends(kern.login)) -> dict:
    """Holt die Anhaenge einer schon gespeicherten Mail aus dem Postfach nach (nur lesend)."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        row = conn.execute("SELECT extern_id, meta FROM eintrag WHERE id = %s AND art = 'mail'", (entry_id,)).fetchone()
        if not row:
            raise HTTPException(404, f"E-Mail {entry_id} nicht gefunden")
        result = kern._fetch_attachments(conn, [(entry_id, row[0])])[entry_id]
        kern._deliver_attachments(conn)
        files = anhaenge.of_entry(conn, entry_id)
    if isinstance(result, str) and not files:
        raise HTTPException(409, result or "Die Anhänge ließen sich nicht holen.")
    return {"anhaenge": files, "neu": result if isinstance(result, int) else 0}


@kern.app.get("/api/anhang/{anhang_id}")
def attachment_file(anhang_id: int, laden: bool = False, user: str = Depends(kern.login)) -> Response:
    """Ein abgelegter Mail-Anhang. Im Browser angezeigt werden nur PDFs und Bilder, bestimmt am
    Inhalt der Datei; alles andere wird heruntergeladen."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        item = anhaenge.get(conn, anhang_id)
    if not item:
        raise HTTPException(404, "Diesen Anhang gibt es nicht.")
    try:
        data = anhaenge.read(item["digest"])
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Die Datei zu diesem Anhang liegt nicht mehr in der Ablage.") from exc
    shown = anhaenge.shown_type(data)
    name = urllib.parse.quote(item["name"], safe="")
    inline = bool(shown) and not laden
    return Response(data, media_type=shown if inline else "application/octet-stream", headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{name}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@kern.app.get("/api/mail/anhaenge")
def attachments_state(user: str = Depends(kern.login)) -> dict:
    """Wie viele aeltere Mails Anhaenge haben, die noch nicht geholt sind, und ob das Nachholen laeuft."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        missing = anhaenge.missing_count(conn)
        stored = conn.execute("SELECT count(*), count(*) FILTER (WHERE uebergabe = 'offen') FROM eintrag_anhang").fetchone()
    return {"offen": missing, "abgelegt": stored[0], "wartet_auf_paperless": stored[1],
            "an_paperless": einstellungen.get(anhaenge.TO_PAPERLESS, True),
            **{key: kern._attach_state[key] for key in ("laeuft", "geholt", "anhaenge", "meldung")}}


@kern.app.post("/api/mail/anhaenge/nachholen")
def attachments_backfill(user: str = Depends(kern.login)) -> dict:
    if not kern._attach_state["laeuft"]:
        kern._attach_state.update(laeuft=True, geholt=0, anhaenge=0, meldung="", stopp=False)
        threading.Thread(target=kern._backfill_attachments, daemon=True).start()
    return {"laeuft": True}


@kern.app.post("/api/mail/anhaenge/anhalten")
def attachments_stop(user: str = Depends(kern.login)) -> dict:
    kern._attach_state["stopp"] = kern._attach_state["laeuft"]
    return {"laeuft": kern._attach_state["laeuft"]}


@kern.app.get("/api/vertraege/{contract_id}/verlauf")
def contracts_history(contract_id: int, user: str = Depends(kern.login)) -> dict:
    """Der Verlauf eines Vertrags: Aenderungen in zeitlicher Folge und alle zugehoerigen Schreiben."""
    with connect() as conn:
        _contracts(conn)
        try:
            out = vertraege.history(conn, contract_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        out["verknuepft"] = adressen.linked_to(conn, f"vertrag:{contract_id}")   # Termine und Aufgaben, die du an den Vertrag gehaengt hast
        return out


@kern.app.delete("/api/vertraege/{contract_id}")
def contracts_delete(contract_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        _contracts(conn)
        try:
            vertraege.remove(conn, contract_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"id": contract_id}



def _card_contract(conn, task: dict) -> dict:
    """Fuer eine Karte zu einer Beitragserhoehung: zu welchem Vertrag das Schreiben gehoert, was dort steht und
    welchen Beitrag das Schreiben nennt (aus der Vertragserkennung, sonst aus dem Schreiben selbst)."""
    kind, ref = ("dokument", task["dokument_id"]) if task.get("dokument_id") else ("eintrag", task.get("eintrag_id"))
    seen = conn.execute("SELECT vertrag_id, betrag_eur, turnus FROM vertrag_beobachtung WHERE art = %s AND ref = %s",
                        (kind, ref)).fetchone() if ref else None
    running = [{"id": c["id"], "name": c["name"], "betrag_eur": c["betrag_eur"], "turnus": c["turnus"]}
               for c in vertraege.list_contracts(conn) if c["status"] == "aktiv"]
    running.sort(key=lambda c: c["name"].lower())
    rec = task.get("empfehlung") or {}
    proposed = float(seen[1]) if seen and seen[1] is not None else rec.get("beitrag_neu")
    return {"vertrag_id": seen[0] if seen else None, "betrag_neu": proposed,
            "turnus": (seen[2] if seen and seen[2] else ""), "vertraege": running}


@kern.app.get("/api/aufgaben/{task_id}/vertragsbetrag")
def card_contract_get(task_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        return _card_contract(conn, kern._task_or_404(conn, task_id))


class CardAmountBody(BaseModel):
    vertrag_id: int
    betrag_eur: float = Field(gt=0, lt=1_000_000)


@kern.app.post("/api/aufgaben/{task_id}/vertragsbetrag")
def card_contract_set(task_id: int, body: CardAmountBody, user: str = Depends(kern.login)) -> dict:
    """Uebernimmt den neuen Beitrag aus der Karte in den Vertrag. Gehoert das Schreiben noch zu keinem oder einem
    anderen Vertrag, wird es dort angehaengt; der Beitrag gilt dann als von dir gesetzt."""
    with connect() as conn:
        task = kern._task_or_404(conn, task_id)
        kind, ref = ("dokument", task["dokument_id"]) if task.get("dokument_id") else ("eintrag", task.get("eintrag_id"))
        try:
            if ref:
                vertraege.attach(conn, kind, ref, body.vertrag_id)
            vertraege.update(conn, body.vertrag_id, {"betrag_eur": round(body.betrag_eur, 2)})
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return _card_contract(conn, task)
