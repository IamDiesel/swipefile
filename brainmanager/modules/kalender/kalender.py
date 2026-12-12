"""Alle eingerichteten Kalender unter einem Dach: CalDAV (Nextcloud, GMX ...) und Google.

Jeder Kalender hat eine Kennung:
  caldav:1                      erster CalDAV-Kalender (BM_CALDAV_...), caldav:2 der zweite usw.
  google:<Konto>:<Kalender-ID>  ein Kalender eines verbundenen Google-Kontos
In welchen Kalender ein Termin kommt, waehlst du an der Karte; ohne Auswahl gilt BM_KALENDER_ZIEL
oder der erste beschreibbare Kalender.
"""

from __future__ import annotations

import os
import time
from datetime import datetime

from ...core import empfehlung, konten
from . import google
from .caldav import CalDav, CalendarConfig, CalendarError

ACCOUNT_TYPE = "kalender.caldav"
PREFIXES = ("BM_CALDAV", *(f"BM_CALDAV_{n}" for n in range(2, 10)))
CACHE_SECONDS = 300
_cache: dict = {"until": 0.0, "value": None}


def caldav_configs() -> list[tuple[str, CalendarConfig]]:
    """(Kennung, Zugang) aller CalDAV-Kalender: aus der Oberflaeche (caldav:k<ID>) und aus der
    .env (caldav:1 ...)."""
    found = []
    for entry in konten.accounts(ACCOUNT_TYPE):
        config = from_values(entry.get("werte", {}))
        if config.ready:
            found.append((f"caldav:k{entry['id']}", config))
    for number, prefix in enumerate(PREFIXES, start=1):
        config = CalendarConfig.from_env(prefix)
        if config.ready:
            found.append((f"caldav:{number}", config))
    return found


def from_values(values: dict) -> CalendarConfig:
    url = str(values.get("url", "")).strip()
    return CalendarConfig(url=url, user=str(values.get("user", "")).strip(),
                          password=str(values.get("password", "")),
                          name=str(values.get("name") or "").strip()
                          or url.rstrip("/").rsplit("/", 1)[-1] or "Kalender")


def check(config: CalendarConfig, transport=None) -> str:
    """Liest die Termine der naechsten 30 Tage. Es wird nichts geschrieben."""
    from datetime import timedelta, timezone
    start = datetime.now(timezone.utc)
    events = CalDav(config, transport).upcoming(start, start + timedelta(days=30))
    return f"Verbindung in Ordnung. {len(events)} Termine in den nächsten 30 Tagen."


def _google(label: str, transport=None) -> google.GoogleCalendar:
    return google.GoogleCalendar(google.GoogleConfig.from_env(), label, transport)


def calendars(*, fresh: bool = False, transport=None) -> tuple[list[dict], list[str]]:
    """(Kalender, Fehlermeldungen). Die Google-Liste wird fuenf Minuten zwischengespeichert."""
    if not fresh and _cache["value"] is not None and _cache["until"] > time.time():
        return _cache["value"]
    found = [{"id": key, "name": config.name, "art": "CalDAV", "schreibbar": True}
             for key, config in caldav_configs()]
    errors: list[str] = []
    if google.GoogleConfig.from_env().ready:
        for label in google.accounts_for("kalender"):
            try:
                for cal in _google(label, transport).calendars():
                    if cal["sichtbar"]:
                        found.append({"id": f"google:{label}:{cal['id']}",
                                      "name": f"{cal['name']} ({label})", "art": "Google",
                                      "schreibbar": cal["schreibbar"]})
            except google.GoogleError as exc:
                errors.append(str(exc))
    _cache.update(until=time.time() + CACHE_SECONDS, value=(found, errors))
    return found, errors


def reset_cache() -> None:
    _cache.update(until=0.0, value=None)


def default_target(found: list[dict]) -> str | None:
    writable = [cal["id"] for cal in found if cal["schreibbar"]]
    wanted = os.environ.get("BM_KALENDER_ZIEL", "").strip()
    return wanted if wanted in writable else (writable[0] if writable else None)


def add_event(calendar_id: str, event: dict[str, str], uid: str, transport=None) -> bool:
    """Traegt den Termin in genau diesen Kalender ein. False: Er stand schon drin."""
    kind, _, rest = calendar_id.partition(":")
    if kind == "caldav":
        config = dict(caldav_configs()).get(calendar_id)
        if config is None:
            raise CalendarError(f"Kalender {calendar_id} ist nicht eingerichtet")
        return CalDav(config, transport).add_event(empfehlung.to_ics(event, uid), uid)
    if kind == "google":
        label, _, google_id = rest.partition(":")
        try:
            return _google(label, transport).add_event(google_id, event, uid)
        except google.GoogleError as exc:
            raise CalendarError(str(exc)) from exc
    raise CalendarError(f"Unbekannter Kalender: {calendar_id}")


def _backend(calendar_id: str, transport=None):
    """(Art, Zugang, Kennung des Kalenders beim Anbieter) zu einer Kalender-Kennung der App."""
    kind, _, rest = calendar_id.partition(":")
    if kind == "caldav":
        config = dict(caldav_configs()).get(calendar_id)
        if config is None:
            raise CalendarError(f"Kalender {calendar_id} ist nicht eingerichtet")
        return kind, CalDav(config, transport), ""
    if kind == "google":
        label, _, google_id = rest.partition(":")
        return kind, _google(label, transport), google_id
    raise CalendarError(f"Unbekannter Kalender: {calendar_id}")


def put_event(calendar_id: str, event: dict[str, str], uid: str, transport=None) -> str:
    """Traegt den Termin ein oder aendert den, den BrainManager unter dieser Kennung schon
    eingetragen hat. Gibt "neu" oder "geaendert" zurueck."""
    kind, client, google_id = _backend(calendar_id, transport)
    try:
        if kind == "caldav":
            return client.put_event(empfehlung.to_ics(event, uid), uid)
        return client.put_event(google_id, event, uid)
    except google.GoogleError as exc:
        raise CalendarError(str(exc)) from exc


def remove_event(calendar_id: str, uid: str, transport=None) -> bool:
    """Nimmt den von BrainManager eingetragenen Termin wieder heraus. False: Es gab ihn nicht."""
    kind, client, google_id = _backend(calendar_id, transport)
    try:
        return client.remove_event(uid) if kind == "caldav" else client.remove_event(google_id, uid)
    except google.GoogleError as exc:
        raise CalendarError(str(exc)) from exc


def upcoming(start: datetime, end: datetime, transport=None) -> tuple[list[dict], list[str]]:
    """Kommende Termine aus allen Kalendern, nach Beginn sortiert, plus Fehlermeldungen."""
    found, errors = calendars(transport=transport)
    events: list[dict] = []
    clients: dict[str, google.GoogleCalendar] = {}
    for cal in found:
        kind, _, rest = cal["id"].partition(":")
        try:
            if kind == "caldav":
                rows = CalDav(dict(caldav_configs())[cal["id"]], transport).upcoming(start, end)
            else:
                label, _, google_id = rest.partition(":")
                client = clients.setdefault(label, _google(label, transport))
                rows = client.upcoming(google_id, start, end)
        except (CalendarError, google.GoogleError) as exc:
            errors.append(f"{cal['name']}: {exc}")
            continue
        events.extend({**row, "kalender": cal["name"]} for row in rows)
    return sorted(events, key=lambda event: event["beginn"]), errors


# ---- Abgleich: Termine lokal halten ------------------------------------------------------------

def fetch(start: datetime, end: datetime, transport=None) -> tuple[list[dict], list[dict], dict[str, str]]:
    """Holt alle Termine des Zeitraums aus allen eingerichteten Kalendern, mit allem, was fuer Ansicht und
    Zurueckschreiben noetig ist. Gibt (Termine, Kalender, Fehler je Kalender-Kennung) zurueck; ein Kalender, der
    nicht antwortet, haelt die anderen nicht auf."""
    found, _ = calendars(transport=transport)
    events: list[dict] = []
    errors: dict[str, str] = {}
    clients: dict[str, google.GoogleCalendar] = {}
    for cal in found:
        kind, _, rest = cal["id"].partition(":")
        try:
            if kind == "caldav":
                rows = CalDav(dict(caldav_configs())[cal["id"]], transport).events(start, end)
            else:
                label, _, google_id = rest.partition(":")
                client = clients.setdefault(label, _google(label, transport))
                rows = client.events(google_id, start, end)
        except (CalendarError, google.GoogleError) as exc:
            errors[cal["id"]] = str(exc)
            continue
        events.extend({**row, "kalender": cal["name"], "kalender_id": cal["id"]} for row in rows)
    return sorted(events, key=lambda event: event["beginn"]), found, errors


def sync(conn, today=None, transport=None) -> dict:
    """Gleicht die lokalen Termine mit den Kalendern ab: holt den Zeitraum, legt alles lokal ab und nimmt heraus, was es
    im Kalender nicht mehr gibt. Geschrieben wird nur lokal."""
    from datetime import time as clock, timezone
    from ...core import adressen, termine
    first, last = termine.window(today)
    started = datetime.now(timezone.utc)
    events, found, errors = fetch(datetime.combine(first, clock.min, timezone.utc), datetime.combine(last, clock.min, timezone.utc), transport)
    adressen.register_events(conn, events, synced=started)
    reached = [cal["id"] for cal in found if cal["id"] not in errors]
    gone = termine.reconcile(conn, reached, first.isoformat(), last.isoformat(), started, complete=bool(found) and not errors)
    for cal in found:
        termine.note_sync(conn, cal["id"], cal["name"], started, errors.get(cal["id"], ""))
    termine.forget_calendars(conn, [cal["id"] for cal in found])
    return {"termine": len(events), "entfallen": gone, "kalender": len(found), "fehler": [f"{cal['name']}: {errors[cal['id']]}" for cal in found if cal["id"] in errors]}


def change_event(event: dict, changes: dict, transport=None) -> str:
    """Schreibt eine Aenderung an einem vorhandenen Termin in seinen Kalender zurueck und gibt den neuen Stand (etag)
    zurueck. event: der lokal gespeicherte Termin. Serientermine und nur lesbare Kalender werden abgelehnt."""
    from .caldav import CalendarConflict
    if event.get("serie"):
        raise CalendarError("Serientermine lassen sich hier nicht ändern. Bitte im Kalender selbst ändern.")
    kind, client, google_id = _backend(event.get("kalender_id") or "", transport)
    try:
        if kind == "caldav":
            return client.change_event(event.get("href") or "", event.get("etag") or "", changes)
        found, _ = calendars(transport=transport)
        if not next((cal["schreibbar"] for cal in found if cal["id"] == event["kalender_id"]), False):
            raise CalendarError("Dieser Kalender ist nur lesbar.")
        return client.change_event(google_id, event.get("uid") or "", event.get("etag") or "", changes)
    except google.GoogleConflict as exc:
        raise CalendarConflict(str(exc)) from exc
    except google.GoogleError as exc:
        raise CalendarError(str(exc)) from exc


def _writable(calendar_id: str, transport=None) -> None:
    found, _ = calendars(transport=transport)
    cal = next((cal for cal in found if cal["id"] == calendar_id), None)
    if cal is None:
        raise CalendarError("Diesen Kalender gibt es nicht (mehr).")
    if not cal["schreibbar"]:
        raise CalendarError("Dieser Kalender ist nur lesbar.")


def create_event(calendar_id: str, changes: dict, transport=None) -> dict:
    """Legt einen neuen Termin im gewaehlten Kalender an und gibt zurueck, was zum Ablegen und spaeteren Aendern noetig ist
    (uid, href, etag). changes wie bei change_event, dazu optional wiederholung und bis."""
    import uuid
    _writable(calendar_id, transport)
    kind, client, google_id = _backend(calendar_id, transport)
    try:
        if kind == "caldav":
            uid = f"{uuid.uuid4()}@brainmanager"
            href, etag = client.create_event(uid, changes)
            return {"uid": uid, "href": href, "etag": etag}
        uid, etag = client.create_event(google_id, changes)
        return {"uid": uid, "href": "", "etag": etag}
    except google.GoogleError as exc:
        raise CalendarError(str(exc)) from exc


def delete_event(event: dict, transport=None) -> None:
    """Loescht einen vorhandenen Termin in seinem Kalender. Serientermine und nur lesbare Kalender werden abgelehnt,
    ebenso Termine, die sich im Kalender seit dem letzten Abgleich geaendert haben."""
    from .caldav import CalendarConflict
    if event.get("serie"):
        raise CalendarError("Serientermine lassen sich hier nicht löschen. Bitte im Kalender selbst löschen.")
    _writable(event.get("kalender_id") or "", transport)
    kind, client, google_id = _backend(event.get("kalender_id") or "", transport)
    try:
        if kind == "caldav":
            client.delete_event(event.get("href") or "", event.get("etag") or "")
        else:
            client.delete_event(google_id, event.get("uid") or "", event.get("etag") or "")
    except google.GoogleConflict as exc:
        raise CalendarConflict(str(exc)) from exc
    except google.GoogleError as exc:
        raise CalendarError(str(exc)) from exc
