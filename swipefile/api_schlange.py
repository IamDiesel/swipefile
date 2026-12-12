"""Warteschlange der KI: Auftraege an Karten und Fragen im Chat laufen einzeln und in ihrer Reihenfolge; die offene Seite holt sich die Ergebnisse ab.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_schlange.<name>.
"""

from __future__ import annotations

from datetime import date
import threading

from fastapi import Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from . import api as kern
from . import api_chat
from .ai import fortschritt
from .ai.base import ProviderUnavailable
from .core import kischlange, aufgaben, empfehlung
from .core.db import connect


class QueueBody(kern.Message):
    empfehlung: dict | None = None   # der Stand der Karte im Browser, mit dem, was du schon geaendert hast


_ki_state = {"laeuft": False, "aufgeraeumt": False}
_ki_lock = threading.Lock()


def _ki_chat(job: dict) -> dict:
    """Eine Nachricht aus dem Gespraech "Frag die KI". Standen beim Abschicken noch fruehere Nachrichten
    desselben Gespraechs in der Schlange, gehoeren deren Antworten jetzt zum Verlauf."""
    order = job["auftrag"]
    history = [turn for turn in (order.get("verlauf") or []) if isinstance(turn, dict)]
    with connect() as conn:
        for earlier in kischlange.answered(conn, [int(ref) for ref in (order.get("offen") or [])[:12]]):
            result = earlier["ergebnis"]
            history += [{"rolle": "du", "text": earlier["frage"]},
                        {"rolle": "ki", "text": result.get("antwort", ""), "vorschlag": result.get("notiz", ""), "bezug": result.get("bezug") or []}]
    body = api_chat.ChatBody(text=order.get("text") or "", bilder=order.get("bilder") or [], verlauf=history,
                    modell=order.get("modell") or "", aufwand=order.get("aufwand") or "", bereich=order.get("bereich") or "",
                    gespraech=order.get("gespraech"), geoeffnet=order.get("geoeffnet") or "",
                    bezug=order.get("bezug") or [], kurz=order.get("kurz") or "", zitate=order.get("zitate") or [],
                    verdichten=order.get("verdichten") or "")
    return jsonable_encoder(api_chat.chat(body, "warteschlange"))


def _ki_run(job: dict) -> None:
    """Arbeitet einen Auftrag ab: Die KI antwortet oder schreibt den Vorschlag einer Karte neu. Mehr
    nicht; ausgefuehrt und gesendet wird erst, wenn du danach selbst entscheidest."""
    task_id, order, kind = job["aufgabe_id"], job["auftrag"], job["art"]
    message = kern.Message(text=order.get("text") or "", modell=order.get("modell") or "",
                      aufwand=order.get("aufwand") or "", bilder=order.get("bilder") or [], verdichten=order.get("verdichten") or "")
    wish = message.text
    if order.get("aktion") in empfehlung.ACTION_NAMES:   # du hattest die Karte schon umgestellt, ihr Inhalt fehlte aber noch
        wish = f"{wish} Gewuenschte Aktion: {empfehlung.ACTION_NAMES[order['aktion']]}.".strip()
    problem, result = "", None
    try:
        with fortschritt.track(job["kennung"]):
            fortschritt.report("start")
            if kind == "chat":
                result = _ki_chat(job)
            elif kind == "frage":
                result = kern.tasks_question(task_id, message, "warteschlange")
            else:
                extract = kern._card_extract(f"aufgaben/{task_id}/{'stapel' if kind == 'stapel' else 'ueberarbeiten'}", message)
                with connect() as conn:
                    if kind == "stapel":
                        aufgaben.rework(conn, extract, task_id, message.text, embed=kern._search_ollama.embed)
                    else:
                        aufgaben.revise(conn, extract, task_id, wish, shown=message.text, embed=kern._search_ollama.embed)
            hint = (fortschritt.read(job["kennung"]) or {}).get("hinweis") or ""
            if result is not None and hint:
                result["hinweis"] = hint   # z. B. "Das Modell hat laenger nachgedacht ..."
    except HTTPException as exc:
        problem = str(exc.detail)
    except LookupError:
        problem = "Die Karte gibt es nicht mehr."
    except ProviderUnavailable as exc:
        problem = f"Das Modell hat nicht geantwortet: {exc}"
    except Exception as exc:   # der Arbeiter darf an einem Auftrag nie haengen bleiben
        problem = f"{type(exc).__name__}: {exc}"
    with connect() as conn:
        if kischlange.finish(conn, job["id"], "fehler" if problem else "fertig", problem, result) and problem and task_id is not None:
            try:   # die Anweisung geht nicht verloren: Sie steht mit dem Fehler im Gespraech der Karte
                aufgaben.add_to_history(conn, task_id, "du", message.text or "Neue Bearbeitung ausarbeiten")
                aufgaben.add_to_history(conn, task_id, "ki", "Das hat nicht geklappt: " + problem[:300])
            except Exception:
                conn.rollback()


def _ki_worker() -> None:
    try:
        if not _ki_state["aufgeraeumt"]:   # der erste Lauf nach einem Start: Was mittendrin unterbrochen wurde, wartet wieder
            with connect() as conn:
                kischlange.recover(conn)
            _ki_state["aufgeraeumt"] = True
        last_model: str | None = None
        while True:
            with connect() as conn:
                job = kischlange.take(conn, last_model)   # gleiche Modelle hintereinander: weniger Umladen
            if job is None:
                return
            last_model = str((job["auftrag"] or {}).get("modell") or "")
            _ki_run(job)
    finally:
        with _ki_lock:
            _ki_state["laeuft"] = False


def _ki_kick() -> None:
    """Startet den Arbeiter, falls keiner laeuft. Es gibt immer nur einen: Die Grafikkarte schafft
    ein Modell auf einmal, und so bleibt die Reihenfolge deiner Anweisungen erhalten."""
    with _ki_lock:
        if _ki_state["laeuft"]:
            return
        _ki_state["laeuft"] = True
    threading.Thread(target=_ki_worker, daemon=True).start()


def _ki_enqueue(conn, task_id: int | None, kind: str, message: BaseModel, action: str = "", user: str = "") -> dict:
    try:
        order = message.model_dump(include={"text", "modell", "aufwand", "bilder", "verlauf", "bereich", "offen", "gespraech", "geoeffnet",
                                            "bezug", "kurz", "zitate", "verdichten"})
        job = kischlange.add(conn, task_id, kind, {**order, "aktion": action, "nutzer": user})
    except kischlange.Busy as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    _ki_kick()
    return job


@kern.app.post("/api/aufgaben/{task_id}/ki-auftrag")
def tasks_queue(task_id: int, body: QueueBody, user: str = Depends(kern.login)) -> dict:
    """Gibt die Karte mit deiner Anweisung an die KI und nimmt sie so lange vom Stapel. Die Auftraege
    laufen nacheinander; die fertige Karte kommt mit dem neuen Vorschlag zurueck."""
    if not body.bilder:
        kern._card_extract(f"aufgaben/{task_id}/ueberarbeiten", body)   # ein Modell, das hier nicht geht, faellt sofort auf
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        kern._task_or_404(conn, task_id)
        if task_id in kischlange.active_tasks(conn):
            raise HTTPException(409, "Zu dieser Karte arbeitet die KI schon.")
        switched = ""
        if body.empfehlung:   # was du auf der Karte schon umgestellt oder getippt hast, ist die Grundlage
            rec = empfehlung.normalize(body.empfehlung, date.today())
            # auf E-Mail oder Termin umgestellt, aber noch ohne Text oder Datum: Das faellt beim Speichern
            # auf To-do zurueck. Die KI soll trotzdem wissen, was du wolltest.
            wanted = body.empfehlung.get("aktion")
            switched = wanted if wanted in empfehlung.ACTION_NAMES and wanted != rec["aktion"] else ""
            aufgaben.save_recommendation(conn, task_id, rec)
        if not body.text.strip() and not switched:
            raise HTTPException(400, "Schreib dazu, was die KI mit der Karte tun soll.")
        job = _ki_enqueue(conn, task_id, "aendern", body, switched)
    return {"auftrag": job["id"], "davor": job["davor"]}


@kern.app.post("/api/aufgaben/{task_id}/frage-auftrag")
def tasks_question_queue(task_id: int, message: kern.Message, user: str = Depends(kern.login)) -> dict:
    """Stellt eine Rueckfrage zur Karte in die Schlange. Die Karte bleibt liegen; die Antwort steht
    danach in ihrem Gespraech."""
    if not message.text.strip():
        raise HTTPException(400, "Leere Frage")
    if not message.bilder:
        kern._card_extract(f"aufgaben/{task_id}/frage", message)   # ein Modell, das hier nicht geht, faellt sofort auf
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        kern._task_or_404(conn, task_id)
        job = _ki_enqueue(conn, task_id, "frage", message)
    return {"auftrag": job["id"], "davor": job["davor"]}


@kern.app.get("/api/ki/auftraege")
def queue_list(nach: int | None = None, user: str = Depends(kern.login)) -> dict:
    """Die Schlange: was laeuft (mit dem Stand des Modells) und was wartet. nach: die Nummer aus
    "letzter" der vorigen Abfrage; was seither fertig wurde, kommt mit Karte oder Antwort zurueck,
    damit die offene Seite es dort zeigt, wo du gefragt hast. Die erste Abfrage einer Seite (ohne
    nach) bekommt unter "gespraech" die Nachrichten, deren Antwort noch nicht abgeholt ist."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        kischlange.expire(conn)
        stale = kischlange.stale(conn, user)
        done = kischlange.finished_after(conn, nach) if nach is not None else []
        last = done[-1]["id"] if done else nach if nach is not None else kischlange.last_finished(conn)
        jobs = kischlange.waiting(conn)
        chats = kischlange.open_chats(conn, user) if nach is None else []
        done = [job for job in done if job["art"] != "chat" or job["nutzer"] == user]   # Antworten nur an den, der gefragt hat
        for job in done:
            job["aufgabe"] = None
            if job["art"] not in kischlange.HOLDING:
                continue
            try:
                task = aufgaben.get_task(conn, job["aufgabe_id"])
            except LookupError:
                continue
            task["ki_auftrag"] = {key: job[key] for key in ("id", "art", "status", "text", "meldung", "beendet")}
            back = task["status"] == "offen" and not any(j["aufgabe_id"] == task["id"] and j["art"] in kischlange.HOLDING for j in jobs)
            job["aufgabe"] = task if back else None
    for job in jobs:
        state = fortschritt.read(job["kennung"]) if job["status"] == "laeuft" else None
        job["stand"] = {key: state[key] for key in ("phase", "sekunden", "modell", "hinweis", "denken")} if state else None
        if job["art"] == "chat" and job["nutzer"] != user:   # in der Schlange sichtbar, der Inhalt nicht
            job.update(titel="Gespräch eines anderen Nutzers", text="")
            if job["stand"]:
                job["stand"]["denken"] = ""
        del job["kennung"], job["ergebnis"], job["nutzer"]
    for job in done:
        del job["kennung"], job["nutzer"]
    if jobs and not _ki_state["laeuft"]:   # z. B. nach einem Neustart
        _ki_kick()
    return {"auftraege": jobs, "fertig": done, "letzter": last, "gespraech": chats, "veraltet": stale}


@kern.app.post("/api/ki/auftraege/{job_id}/nachholen")
def queue_resume(job_id: int, user: str = Depends(kern.login)) -> dict:
    """Ein liegen gebliebener Auftrag wird doch beantwortet: Er stellt sich hinten in die Schlange."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        if not kischlange.resume(conn, job_id):
            raise HTTPException(404, "Diesen Auftrag gibt es nicht mehr, oder er läuft schon.")
    _ki_kick()
    return {"id": job_id, "status": "wartet"}


@kern.app.post("/api/ki/auftraege/{job_id}/abbrechen")
def queue_cancel(job_id: int, user: str = Depends(kern.login)) -> dict:
    """Nimmt einen Auftrag aus der Schlange; eine Karte liegt danach unveraendert wieder auf dem Stapel."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            out = kischlange.cancel(conn, job_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if out["kennung"]:
            fortschritt.cancel(out["kennung"])   # das Modell hoert auf zu rechnen
        task = aufgaben.get_task(conn, out["aufgabe_id"]) if out["aufgabe_id"] is not None else None
    return {"aufgabe": task if task and task["status"] == "offen" else None}


@kern.app.post("/api/ki/auftraege/{job_id}/abgeholt")
def queue_collected(job_id: int, user: str = Depends(kern.login)) -> dict:
    """Die Seite hat die Antwort eines Gespraechs angezeigt; Frage, Verlauf und Antwort werden geleert."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return {"geleert": kischlange.collect(conn, job_id)}
