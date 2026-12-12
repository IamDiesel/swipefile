"""Steuerunterlagen je Jahr: Belege vormerken, pruefen und als Mappe ausgeben.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_steuer.<name>.
"""

from __future__ import annotations

from datetime import date

from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import api as kern
from . import api_import
from .core import steuer, aufgaben
from .core.db import connect


class ReceiptBody(BaseModel):
    art: str | None = None
    erledigt: bool | None = None
    betrag_eur: float | None = None
    betrag_loeschen: bool = False
    notiz: str | None = None


def _tax_year(year: int) -> int:
    if not 2000 <= year <= 2100:
        raise HTTPException(400, "Bitte ein Jahr zwischen 2000 und 2100 angeben.")
    return year


@kern.app.get("/api/steuer")
def tax_years(user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        found = steuer.years(conn, date.today().year)
    return {"jahre": found, "arten": steuer.KIND_NAMES}


@kern.app.get("/api/steuer/{year}")
def tax_view(year: int, user: str = Depends(kern.login)) -> dict:
    """Alles, was fuer ein Steuerjahr vorgemerkt ist, mit Summen je Belegart."""
    _tax_year(year)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        items = steuer.receipts(conn, year)
    return {"jahr": year, "belege": items, **steuer.summary(items), "arten_alle": steuer.KIND_NAMES,
            "export": {"bereit": steuer.export_ready(), "ordner": steuer.shown_folder(year)}}


@kern.app.post("/api/steuer/beleg/{task_id}")
def tax_receipt_update(task_id: int, body: ReceiptBody, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        try:
            steuer.update(conn, task_id, kind=body.art, done=body.erledigt, amount=body.betrag_eur,
                          clear_amount=body.betrag_loeschen, note=body.notiz)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


@kern.app.delete("/api/steuer/{year}/beleg/{task_id}")
def tax_receipt_remove(year: int, task_id: int, user: str = Depends(kern.login)) -> dict:
    """Nimmt ein Schreiben aus dem Steuerjahr; im Archiv bleibt es."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.remove(conn, task_id, _tax_year(year))
    return {"ok": True}


@kern.app.post("/api/steuer/{year}/beleg/{task_id}")
def tax_receipt_add(year: int, task_id: int, user: str = Depends(kern.login)) -> dict:
    """Nimmt ein Schreiben (wieder) in das Steuerjahr auf."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.add(conn, task_id, _tax_year(year))
    return {"ok": True}


@kern.app.get("/api/steuer/{year}/export")
def tax_export_plan(year: int, user: str = Depends(kern.login)) -> dict:
    """Welche Dateien der Export schreibt. Die Oberflaeche nutzt das, wenn der Browser selbst in
    einen Ordner deiner Wahl schreiben kann."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        files = steuer.plan(conn, _tax_year(year))
    return {"ordner": steuer.tag(year), "liste": f"Belege {year}.csv",
            "dateien": [{"nr": number, "ordner": file["ordner"], "name": file["name"]} for number, file in enumerate(files)]}


@kern.app.get("/api/steuer/{year}/export/liste")
def tax_export_listing(year: int, user: str = Depends(kern.login)) -> Response:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        data = steuer.listing(steuer.receipts(conn, _tax_year(year)), steuer.plan(conn, year))
    return Response(data, media_type="text/csv; charset=utf-8", headers={"X-Content-Type-Options": "nosniff"})


@kern.app.get("/api/steuer/{year}/export/{number}")
def tax_export_file(year: int, number: int, user: str = Depends(kern.login)) -> Response:
    """Der Inhalt einer Datei aus dem Export-Plan."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        files = steuer.plan(conn, _tax_year(year))
        if not 0 <= number < len(files):
            raise HTTPException(404, "Diese Datei gehört nicht zum Export.")
        try:
            data = steuer.content(conn, files[number], lambda doc_id: api_import._paperless().download(doc_id))
        except HTTPException:
            raise
        except (LookupError, OSError, RuntimeError) as exc:
            raise HTTPException(502, f"„{files[number]['name']}“ ließ sich nicht holen: {exc}"[:240]) from exc
    return Response(data, media_type="application/octet-stream", headers={"X-Content-Type-Options": "nosniff"})


@kern.app.post("/api/steuer/{year}/export")
def tax_export(year: int, user: str = Depends(kern.login)) -> dict:
    """Schreibt das Steuerjahr in deinen Export-Ordner: je Belegart ein Unterordner, dazu die Liste."""
    _tax_year(year)
    if not steuer.export_ready():
        raise HTTPException(409, "Der Export-Ordner ist noch nicht eingebunden. Trage in der .env BM_EXPORT_DIR ein "
                                 "(den Ordner deiner Wahl) und starte BrainManager mit „docker compose up -d“ neu.")
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        steuer.ensure_schema(conn)
        try:   # ohne Zugang zu Paperless kommen Mails und Anhaenge trotzdem; die Briefe werden dann genannt
            return steuer.write_export(conn, year, lambda doc_id: api_import._paperless().download(doc_id))
        except OSError as exc:
            raise HTTPException(500, f"Der Export-Ordner ließ sich nicht beschreiben: {exc}"[:240]) from exc
