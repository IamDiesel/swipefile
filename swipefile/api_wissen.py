"""Wissensspeicher: merken, suchen, aendern, vergessen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_wissen.<name>.
"""

from __future__ import annotations

from datetime import date

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from . import api as kern
from . import api_cloud
from .core import policy
from .core import wissen
from .core.db import connect
from .core.policy import redact


class KnowledgeBody(BaseModel):
    thema: str = ""
    text: str
    ort: str = "lokal"
    wichtig: bool = False
    gueltig_bis: date | None = None


def _knowledge_errors(run):
    try:
        return run()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except wissen.KnowledgeError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OverflowError as exc:
        raise HTTPException(429, str(exc)) from exc


@kern.app.get("/api/wissen")
def knowledge_list(q: str = "", status: str = "", user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        wissen.ensure_schema(conn)
        return {"eintraege": wissen.list_entries(conn, q, status), "zahlen": wissen.counts(conn),
                "modus": policy.knowledge_mode(), "claude_liest": policy.claude_reads_knowledge()}


class ModeBody(BaseModel):
    modus: str


@kern.app.post("/api/wissen/modus")
def knowledge_mode(body: ModeBody, user: str = Depends(kern.login)) -> dict:
    """Stufe waehlen: lokal (nur lokaler Speicher), online (Online-Speicher fuer Claude als
    Teilmenge) oder alles (Claude liest auch den lokalen Speicher)."""
    try:
        policy.set_knowledge_mode(body.modus)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"modus": policy.knowledge_mode()}


@kern.app.post("/api/wissen")
def knowledge_add(body: KnowledgeBody, user: str = Depends(kern.login)) -> dict:
    """Du traegst selbst etwas ein; es gilt sofort."""
    with connect() as conn:
        wissen.ensure_schema(conn)
        return {"id": _knowledge_errors(lambda: wissen.add(
            conn, body.thema, body.text, place=body.ort, important=body.wichtig,
            valid_until=body.gueltig_bis, embed=kern._embed_or_none()))}


@kern.app.post("/api/wissen/{entry_id}")
def knowledge_update(entry_id: int, body: dict, user: str = Depends(kern.login)) -> dict:
    """Aendern, bestaetigen ({"status": "aktiv"}), ablegen ({"status": "veraltet"}) oder den Ort
    wechseln. Eine leere Aenderung heisst "geprueft, stimmt noch"."""
    allowed = {key: body[key] for key in ("thema", "text", "ort", "wichtig", "gueltig_bis", "status")
               if key in body}
    with connect() as conn:
        wissen.ensure_schema(conn)
        _knowledge_errors(lambda: wissen.update(conn, entry_id, allowed, kern._embed_or_none()))
    return {"id": entry_id}


@kern.app.delete("/api/wissen/{entry_id}")
def knowledge_delete(entry_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        wissen.ensure_schema(conn)
        wissen.remove(conn, entry_id)
    return {"id": entry_id}


@kern.app.get("/cloud/wissen")
def cloud_knowledge(q: str = "", user: str = Depends(kern.login)) -> list[dict]:
    """Wissen, das Claude lesen darf, geschwaerzt: je nach Stufe der Online-Speicher oder
    zusaetzlich der lokale."""
    reads = policy.claude_reads_knowledge()
    if not reads:
        raise HTTPException(403, "In den Einstellungen nicht für Claude freigegeben")
    with connect() as conn:
        wissen.ensure_schema(conn)
        if q.strip():
            found = wissen.relevant(conn, q, online=reads == "online", embed=kern._embed_or_none(), limit=12)
        else:
            found = [e for e in wissen.list_entries(conn, status="aktiv")
                     if reads == "alles" or e["ort"] == "online"][:40]
    return [{"thema": redact(e["thema"]), "text": redact(e["text"])} for e in found]


class CloudKnowledge(BaseModel):
    thema: str = ""
    text: str


@kern.app.post("/cloud/wissen")
def cloud_propose_knowledge(body: CloudKnowledge, user: str = Depends(kern.login)) -> dict:
    """Claude schlaegt einen Wissenseintrag vor. Er gilt erst nach deiner Bestaetigung. Gibt es
    einen Online-Speicher, landet er dort (Claude kennt den Inhalt bereits), sonst nur lokal."""
    api_cloud._cloud_allowed(policy.PROPOSE, False)
    with connect() as conn:
        wissen.ensure_schema(conn)
        entry_id = _knowledge_errors(lambda: wissen.add(
            conn, body.thema, body.text, status="vorschlag", source="claude",
            place="lokal" if policy.knowledge_mode() == "lokal" else "online",
            embed=kern._embed_or_none()))
    return {"id": entry_id, "status": "Vorschlag wartet in der Ansicht Wissen auf Bestätigung"}
