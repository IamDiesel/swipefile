"""Mail und Kalender: Postfaecher abrufen und zeigen, Termine lesen, eintragen und loeschen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_mail_kalender.<name>.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import threading
import time

from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from . import api as kern
from .core import adressen, aufgaben, einstellungen
from .core import termine
from .core import zeit
from .core.db import connect
from .modules.kalender import google, kalender


@kern.app.post("/api/mail/abrufen")
def mail_fetch(user: str = Depends(kern.login)) -> dict:
    """Holt jetzt neue Mails (nur lesend). Die Karten dazu entstehen im Hintergrund."""
    plugin = kern.modules.get("mail")
    if plugin is None or plugin.status().get("zustand") != "bereit":
        raise HTTPException(409, "Mail ist nicht eingerichtet (BM_MAIL_* in .env)")
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        new = kern._sync_mail(conn)
    if kern._mail_state["fehler"]:
        raise HTTPException(502, kern._mail_state["fehler"])
    if not kern._prepare_state["laeuft"]:
        threading.Thread(target=kern._prepare_all, daemon=True).start()
    return {"neu": new}


@kern.app.get("/api/kalender/kalender")
def calendar_list(neu: bool = False, user: str = Depends(kern.login)) -> dict:
    """Alle eingerichteten Kalender (CalDAV und Google) und der voreingestellte Zielkalender."""
    found, errors = kalender.calendars(fresh=neu)
    return {"kalender": found, "ziel": kalender.default_target(found), "fehler": errors,
            "google": {"eingerichtet": google.GoogleConfig.from_env().ready,
                       "konten": google.accounts()}}


_calendar_sync = {"laeuft": False, "versucht": 0.0, "fehler": ""}
_calendar_lock = threading.Lock()


def _calendar_sync_now() -> dict:
    """Ein Abgleich der lokalen Termine mit den Kalendern. Nie zwei gleichzeitig; Fehler stehen danach im Stand."""
    with _calendar_lock:
        _calendar_sync.update(laeuft=True, versucht=time.time(), fehler="")
        try:
            with connect() as conn:
                aufgaben.ensure_schema(conn)
                return kalender.sync(conn)
        except Exception as exc:   # ein Kalender, der nicht will, darf die App nicht aufhalten
            _calendar_sync["fehler"] = str(exc)
            return {"termine": 0, "entfallen": 0, "kalender": 0, "fehler": [str(exc)]}
        finally:
            _calendar_sync["laeuft"] = False


def _calendar_state(conn, refresh: bool = True) -> dict:
    """Wie aktuell die lokalen Termine sind. Beim allerersten Mal wird auf den Abgleich gewartet; danach laeuft er im
    Hintergrund, sobald der letzte aelter als zehn Minuten ist, und die Ansicht zeigt solange den gespeicherten Stand."""
    found, _ = kalender.calendars()
    ids = [cal["id"] for cal in found]
    stand = termine.state(conn, ids)
    rested = time.time() - _calendar_sync["versucht"] > 60   # nach einem Fehlschlag nicht bei jedem Aufruf neu versuchen
    if refresh and found and not _calendar_sync["laeuft"] and rested:
        if stand["nie"]:
            _calendar_sync_now()
            conn.commit()   # den Stand nach dem Abgleich lesen, nicht den davor
            stand = termine.state(conn, ids)
        elif stand["veraltet"]:
            _calendar_sync["laeuft"] = True
            threading.Thread(target=_calendar_sync_now, daemon=True).start()
    extra = [_calendar_sync["fehler"]] if _calendar_sync["fehler"] and not stand["fehler"] else []
    return {**stand, "fehler": stand["fehler"] + extra, "laeuft": _calendar_sync["laeuft"], "verbunden": bool(found),
            "aendern_erlaubt": einstellungen.get(termine.CHANGE_SETTING, False),
            "kalender": [{"id": cal["id"], "name": cal["name"], "schreibbar": cal.get("schreibbar", True)} for cal in found]}


def _event_rows(conn, events: list[dict]) -> list[dict]:
    """Termine fuer die Oberflaeche: dazu, wie viele Kommentare und Eintraege daran haengen und zu welchem Vorgang und
    Vertrag sie gehoeren."""
    rows = [termine.public(event) for event in events]
    addresses = [row["adresse"] for row in rows]
    notes, hanging = adressen.comment_counts(conn, addresses), adressen.link_counts(conn, addresses)
    targets = adressen.links_of_many(conn, addresses)
    for row in rows:
        row["kommentare"] = notes.get(row["adresse"], 0)
        row["eintraege"] = hanging.get(row["adresse"], 0)   # Briefe, Mails, Aufgaben, die du an den Termin gehaengt hast
        row["vorgaenge"] = [target["titel"] for target in targets.get(row["adresse"], []) if target["art"] == "vorgang"]
        row["vertraege"] = [target["titel"] for target in targets.get(row["adresse"], []) if target["art"] == "vertrag"]
    return rows


@kern.app.get("/api/kalender/termine")
def calendar_upcoming(tage: int = 14, user: str = Depends(kern.login)) -> dict:
    """Kommende Termine aus allen eingerichteten Kalendern, gelesen aus der lokalen Kopie."""
    found, _ = kalender.calendars()
    if not found:
        raise HTTPException(409, "Kein Kalender eingerichtet (siehe docs/mail-kalender-einrichten.md)")
    today, now = date.today(), zeit.to_local(datetime.now(timezone.utc))
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        stand = _calendar_state(conn)
        events = termine.between(conn, today.isoformat(), (today + timedelta(days=max(1, min(tage, 400)))).isoformat())
        events = [event for event in events if event["ganztaegig"] or (event["ende"] or event["beginn"]) >= now]   # was heute schon vorbei ist, steht nicht mehr an
        return {"termine": _event_rows(conn, events), "fehler": stand["fehler"], "stand": stand}


@kern.app.get("/api/kalender")
def calendar_range(von: str, bis: str, user: str = Depends(kern.login)) -> dict:
    """Die Termine eines Zeitraums fuer die Kalenderansicht (von einschliesslich, bis ausschliesslich, JJJJ-MM-TT),
    aus der lokalen Kopie. stand sagt, wann zuletzt mit den Kalendern abgeglichen wurde und ob gerade ein Abgleich laeuft."""
    try:
        first, last = date.fromisoformat(von), date.fromisoformat(bis)
    except ValueError as exc:
        raise HTTPException(400, "von und bis müssen Tage in der Form JJJJ-MM-TT sein.") from exc
    if last <= first or (last - first).days > 400:
        raise HTTPException(400, "Der Zeitraum muss zwischen einem Tag und 400 Tagen lang sein.")
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        stand = _calendar_state(conn)
        lo, hi = termine.window()
        return {"termine": _event_rows(conn, termine.between(conn, first.isoformat(), last.isoformat())),
                "fristen": termine.deadlines(conn, first.isoformat(), last.isoformat()), "stand": stand,
                "abgeglichen_von": lo.isoformat(), "abgeglichen_bis": hi.isoformat()}


@kern.app.post("/api/kalender/abgleich")
def calendar_sync(user: str = Depends(kern.login)) -> dict:
    """Gleicht jetzt mit den Kalendern ab und wartet auf das Ergebnis. Geschrieben wird nur lokal."""
    found, _ = kalender.calendars(fresh=True)
    if not found:
        raise HTTPException(409, "Kein Kalender eingerichtet.")
    out = _calendar_sync_now()
    with connect() as conn:
        return {**out, "stand": _calendar_state(conn, refresh=False)}


class DeadlineBody(BaseModel):
    adresse: str
    tag: str
    zurueck: bool = False


@kern.app.post("/api/fristen/erledigt")
def deadline_settle(body: DeadlineBody, user: str = Depends(kern.login)) -> dict:
    """Hakt die Frist eines abgelegten Briefs ab; zurueck=true holt sie wieder."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            termine.settle_deadline(conn, body.adresse, body.tag, undo=body.zurueck)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


class EventChange(BaseModel):
    titel: str
    beginn: str
    ende: str = ""
    ganztaegig: bool = False
    ort: str = ""
    beschreibung: str = ""


@kern.app.post("/api/kalender/termine/{event_id}")
def calendar_change(event_id: int, body: EventChange, user: str = Depends(kern.login)) -> dict:
    """Aendert einen Termin: Die Aenderung geht zuerst an den Kalender und steht erst danach lokal. Hat sich der
    Termin im Kalender inzwischen geaendert, wird nichts ueberschrieben; die lokale Kopie wird neu geholt."""
    from .modules.kalender.caldav import CalendarConflict, CalendarError
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            event = termine.get(conn, event_id)
            changes = termine.clean_change(body.model_dump())
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        _calendar_writes_allowed()
        if not event["kalender_id"] or event["stand"] != "aktiv":
            raise HTTPException(409, "Dieser Termin ist nicht mit einem Kalender verbunden. Gleiche zuerst mit dem Kalender ab.")
        try:
            etag = kalender.change_event(event, changes)
        except CalendarConflict as exc:
            _calendar_sync_now()   # die lokale Kopie auf den Stand des Kalenders bringen
            raise HTTPException(409, f"{exc} Nichts wurde überschrieben; der Termin ist neu geladen.") from exc
        except CalendarError as exc:
            raise HTTPException(502, str(exc)) from exc
        saved = termine.apply_change(conn, event_id, changes, etag)
        if not etag:   # der Kalender hat keinen neuen Stand genannt: beim naechsten Abgleich holen
            _calendar_sync["versucht"] = 0.0
            conn.execute("UPDATE kalender_abgleich SET zeit = NULL WHERE kalender_id = %s", (event["kalender_id"],))
            conn.commit()
        return _event_rows(conn, [saved])[0]


class EventNew(EventChange):
    kalender: str
    wiederholung: str = ""
    bis: str = ""


def _calendar_writes_allowed() -> None:
    if not einstellungen.get(termine.CHANGE_SETTING, False):
        raise HTTPException(403, "Termine im Kalender anzulegen, zu ändern und zu löschen ist ausgeschaltet. Unter Einstellungen, Abschnitt Kalender, lässt es sich einschalten.")


@kern.app.post("/api/kalender/termine")
def calendar_create(body: EventNew, user: str = Depends(kern.login)) -> dict:
    """Legt einen Termin im gewaehlten Kalender an. Erst wenn der Kalender ihn angenommen hat, steht er lokal.
    Ein wiederkehrender Termin wird danach aus dem Kalender abgeglichen, damit alle Wiederholungen da sind."""
    from .modules.kalender.caldav import CalendarError
    _calendar_writes_allowed()
    try:
        changes = termine.clean_new(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    found, _ = kalender.calendars()
    calendar = next((cal for cal in found if cal["id"] == body.kalender), None)
    if calendar is None:
        raise HTTPException(404, "Diesen Kalender gibt es nicht (mehr).")
    try:
        made = kalender.create_event(body.kalender, changes)
    except CalendarError as exc:
        raise HTTPException(502, str(exc)) from exc
    if changes["wiederholung"]:
        _calendar_sync_now()
        with connect() as conn:
            rows = [row for row in termine.between(conn, changes["beginn"][:10], (date.fromisoformat(changes["beginn"][:10]) + timedelta(days=1)).isoformat())
                    if row["uid"] == made["uid"]]
            return {**(_event_rows(conn, rows)[0] if rows else {}), "wiederholung": changes["wiederholung"]}
    event = {**{key: changes[key] for key in ("titel", "beginn", "ende", "ganztaegig", "ort", "beschreibung")}, **made, "serie": False,
             "kalender": calendar["name"], "kalender_id": calendar["id"]}
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        adressen.register_events(conn, [event], synced=datetime.now(timezone.utc))
        return _event_rows(conn, [termine.get(conn, int(event["adresse"].split(":")[1]))])[0]


@kern.app.delete("/api/kalender/termine/{event_id}")
def calendar_delete(event_id: int, user: str = Depends(kern.login)) -> dict:
    """Loescht einen Termin in seinem Kalender und danach lokal. Haengen Kommentare oder Zuordnungen daran, bleibt er
    lokal als "entfallen" stehen, damit nichts davon verloren geht."""
    from .modules.kalender.caldav import CalendarConflict, CalendarError
    _calendar_writes_allowed()
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            event = termine.get(conn, event_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not event["kalender_id"] or event["stand"] != "aktiv":
            raise HTTPException(409, "Dieser Termin ist nicht mit einem Kalender verbunden.")
        try:
            kalender.delete_event(event)
        except CalendarConflict as exc:
            _calendar_sync_now()
            raise HTTPException(409, f"{exc} Nichts wurde gelöscht; der Termin ist neu geladen.") from exc
        except CalendarError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"ok": True, "lokal": termine.forget(conn, event_id)}


@kern.app.get("/api/termine")
def events_known(frage: str = "", user: str = Depends(kern.login)) -> dict:
    """Termine zum Aussuchen, wenn etwas an einen Termin gehaengt wird: aus der lokalen Kopie, ab vor 30 Tagen."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        stand = _calendar_state(conn)
        rows = adressen.events(conn, words=tuple(word for word in frage.strip()[:120].split() if len(word) >= 2)[:5],
                               since=(date.today() - timedelta(days=30)).isoformat())
    return {"termine": rows, "fehler": stand["fehler"], "kalender": stand["verbunden"]}


def _page(title: str, text: str) -> HTMLResponse:
    from html import escape
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>BrainManager</title>"
                        f"<body style='font:16px system-ui;max-width:520px;margin:15vh auto;"
                        f"padding:0 20px'><h1 style='font-size:22px'>{escape(title)}</h1>"
                        f"<p>{escape(text)}</p><p><a href='/'>Zurück zu BrainManager</a></p>")


@kern.app.get("/api/google/verbinden")
def google_connect(konto: str = "Google", dienste: str = "kalender",
                   user: str = Depends(kern.login)) -> Response:
    """Startet die Anmeldung bei Google fuer ein Konto. Auf dem Rechner aufrufen, auf dem
    BrainManager laeuft (http://localhost:8020/...), weil Google nur dorthin zurueckleitet."""
    config = google.GoogleConfig.from_env()
    if not config.ready:
        raise HTTPException(409, "BM_GOOGLE_CLIENT_ID und BM_GOOGLE_CLIENT_SECRET fehlen in .env")
    wanted = [part.strip() for part in dienste.split(",") if part.strip()]
    return RedirectResponse(google.start_login(config, konto, wanted=wanted), status_code=302)


@kern.app.get("/api/google/callback")
def google_callback(state: str = "", code: str = "", error: str = "",
                    user: str = Depends(kern.login)) -> HTMLResponse:
    """Rueckweg von Google: Code gegen Token tauschen und lokal speichern."""
    if error or not code:
        return _page("Nicht verbunden", f"Google hat die Anmeldung nicht abgeschlossen ({error or 'kein Code'}).")
    try:
        label = google.finish_login(google.GoogleConfig.from_env(), code, state)
    except google.GoogleError as exc:
        return _page("Nicht verbunden", str(exc))
    kern.api_einstellungen._accounts_changed()
    granted = ", ".join(google.SERVICE_NAMES[s] for s in google.services(label))
    return _page("Google-Konto verbunden",
                 f"„{label}“ ist jetzt verbunden. Freigegeben: {granted or 'nichts'}.")


@kern.app.post("/api/google/trennen")
def google_disconnect(konto: str, user: str = Depends(kern.login)) -> dict:
    """Loescht das lokal gespeicherte Token eines Kontos."""
    removed = google.forget(konto)
    kalender.reset_cache()
    if not removed:
        raise HTTPException(404, f"Kein verbundenes Konto „{konto}“")
    return {"getrennt": konto}
