"""Sicherung der App-Daten: erstellen, taeglich von selbst, herunterladen und wiederherstellen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_sicherung.<name>.
"""

from __future__ import annotations

import time

from fastapi import Depends, HTTPException
from pydantic import BaseModel
import psycopg

from . import api as kern
from . import api_zahlungen
from .core import aufgaben, einstellungen
from .core import sicherung, splitwisekarten
from .core.db import connect
from .modules.kalender import kalender


_backup_state = {"fehler": "", "laeuft": False, "versucht": 0.0}


def _backup_due() -> bool:
    """Ob die taegliche Sicherung ansteht. Nach einem Fehlschlag frühestens nach einer Stunde wieder."""
    try:
        return (einstellungen.get(sicherung.AUTO_SETTING, True) and time.time() - _backup_state["versucht"] > 3600
                and sicherung.auto_due())
    except OSError:
        return False


class BackupBody(BaseModel):
    zugaenge: bool = False
    anhaenge: bool = True


class RestoreBody(BaseModel):
    name: str
    zugaenge: bool = False
    bestaetigt: bool = False


class BackupAuto(BaseModel):
    wert: bool


@kern.app.get("/api/sicherung")
def backup_list(user: str = Depends(kern.login)) -> dict:
    """Die Sicherungen im Sicherungsordner und ob taeglich gesichert wird."""
    return {"ordner": sicherung.host_folder(), "sicherungen": sicherung.listing(), "taeglich": einstellungen.get(sicherung.AUTO_SETTING, True),
            "behalten": sicherung.KEEP_AUTO, "fehler": _backup_state["fehler"], "laeuft": _backup_state["laeuft"]}


@kern.app.post("/api/sicherung")
def backup_create(body: BackupBody, user: str = Depends(kern.login)) -> dict:
    """Legt jetzt eine Sicherung an. Zugaenge (Passwoerter, Google-Token) nur auf ausdruecklichen Wunsch."""
    if _backup_state["laeuft"]:
        raise HTTPException(409, "Es läuft schon eine Sicherung oder Wiederherstellung.")
    _backup_state.update(laeuft=True, fehler="")
    try:
        with connect() as conn:
            aufgaben.ensure_schema(conn)
            return sicherung.create(conn, accounts=body.zugaenge, attachments=body.anhaenge)
    except OSError as exc:
        _backup_state["fehler"] = f"Sicherung fehlgeschlagen: {exc}"[:300]
        raise HTTPException(500, _backup_state["fehler"]) from exc
    finally:
        _backup_state["laeuft"] = False


@kern.app.post("/api/sicherung/taeglich")
def backup_auto(body: BackupAuto, user: str = Depends(kern.login)) -> dict:
    einstellungen.put(sicherung.AUTO_SETTING, body.wert)
    return {"taeglich": body.wert}


@kern.app.get("/api/sicherung/{name}")
def backup_download(name: str, user: str = Depends(kern.login)):
    """Eine Sicherung herunterladen, z. B. um sie auf einem anderen Geraet aufzubewahren."""
    from fastapi.responses import FileResponse
    try:
        path = sicherung._path(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="application/zip", filename=name)




@kern.app.post("/api/sicherung/wiederherstellen")
def backup_restore(body: RestoreBody, user: str = Depends(kern.login)) -> dict:
    """Ersetzt den ganzen Stand durch eine Sicherung. Vorher wird der jetzige Stand gesichert."""
    if not body.bestaetigt:
        raise HTTPException(400, "Bitte bestätigen, dass der jetzige Stand ersetzt wird.")
    if _backup_state["laeuft"]:
        raise HTTPException(409, "Es läuft schon eine Sicherung oder Wiederherstellung.")
    if not kern._prepare_lock.acquire(timeout=120):   # waehrend der Wiederherstellung arbeitet der Hintergrundlauf nicht
        raise HTTPException(409, "Der Hintergrundlauf ist gerade beschäftigt. Bitte gleich noch einmal versuchen.")
    _backup_state.update(laeuft=True, fehler="")
    try:
        with connect() as conn:
            kern._all_schemas(conn)
            out = sicherung.restore(conn, body.name, accounts=body.zugaenge)
            if out["tabellen"].get("zahlung") and "splitwise_karte" not in out["tabellen"]:
                out["splitwise_karten"] = splitwisekarten.from_old_payments(conn)   # Sicherung von vor den Karten
        kalender.reset_cache()
        api_zahlungen._amazon_mails.update(gesucht_ab=None, gesucht_bis=None, neu=0, gefunden=0, fehler="")   # gilt fuer den alten Stand
        api_zahlungen._reconcile_state.update(zeit=0.0, fehler="", ergebnis=None)
        return out
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (OSError, psycopg.Error) as exc:
        _backup_state["fehler"] = f"Wiederherstellung fehlgeschlagen: {exc}"[:300]
        raise HTTPException(500, _backup_state["fehler"] + " Der Stand davor ist unverändert.") from exc
    finally:
        _backup_state["laeuft"] = False
        kern._prepare_lock.release()
