"""Google Kalender ueber die Calendar-API mit OAuth 2.0.

Google nimmt fuer Kalender kein Passwort an, sondern verlangt eine Anmeldung im Browser:
1. Du legst in der Google Cloud Console einmal einen eigenen OAuth-Zugang an (Client-ID und
   Client-Secret) und traegst beides in die .env ein.
2. Du oeffnest auf dem Rechner, auf dem BrainManager laeuft, /api/google/verbinden?konto=<Name>
   und bestaetigst bei Google den Zugriff. Das wiederholst du je Google-Konto.
3. BrainManager speichert dafuer nur ein Erneuerungs-Token, lokal im Geheimnis-Ordner. Dein
   Google-Passwort sieht BrainManager nie.

Angefragt werden nur zwei Rechte: Termine lesen und schreiben sowie die Liste deiner Kalender
lesen. Vorhandene Termine aendert oder loescht BrainManager nicht.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from ...core import konten
from ...core.zeit import to_local

ACCOUNT_TYPE = "kalender.google"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
# Welche Rechte ein Dienst braucht. Bei der Anmeldung waehlst du, welche Dienste ein Konto
# bekommt; angefragt werden nur deren Rechte. Mail ist ein reines Leserecht.
SERVICE_SCOPES = {
    "kalender": ("https://www.googleapis.com/auth/calendar.events",
                 "https://www.googleapis.com/auth/calendar.calendarlist.readonly"),
    "mail": ("https://www.googleapis.com/auth/gmail.readonly",),
    "senden": ("https://www.googleapis.com/auth/gmail.send",),
}
SERVICE_NAMES = {"kalender": "Kalender", "mail": "Mail lesen", "senden": "Mail senden"}
SCOPES = " ".join(SERVICE_SCOPES["kalender"])
STATE_TTL = 600


class GoogleError(RuntimeError):
    """Google hat die Anfrage abgelehnt oder ist nicht erreichbar."""


class GoogleConflict(GoogleError):
    """Der Termin wurde bei Google geaendert, seit BrainManager ihn zuletzt gelesen hat."""


@dataclass(frozen=True)
class GoogleConfig:
    client_id: str
    client_secret: str
    redirect: str

    @classmethod
    def from_env(cls) -> "GoogleConfig":
        """Der OAuth-Zugang: aus der Kontenverwaltung, sonst aus der .env."""
        env = os.environ.get
        stored = next(iter(konten.accounts(ACCOUNT_TYPE)), {}).get("werte", {})
        return cls(client_id=(stored.get("client_id") or env("BM_GOOGLE_CLIENT_ID", "")).strip(),
                   client_secret=(stored.get("client_secret")
                                  or env("BM_GOOGLE_CLIENT_SECRET", "")).strip(),
                   redirect=env("BM_GOOGLE_REDIRECT", "").strip()
                   or "http://localhost:8020/api/google/callback")

    @property
    def ready(self) -> bool:
        return bool(self.client_id and self.client_secret)


def timezone_name() -> str:
    return os.environ.get("BM_TIMEZONE", "").strip() or "Europe/Berlin"


def _local(value: str) -> str:
    """Beginn eines Termins als Ortszeit. Google liefert die Zeit mit Abstand zu UTC, je nach Kalender
    in einer anderen Zeitzone."""
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:16]
    return to_local(stamp) if stamp.tzinfo else value[:16]


# ---- Ablage der Erneuerungs-Token (lokal, nie im Repository, nie in der Dropbox) ---------

def token_dir() -> Path:
    return Path(os.environ.get("BM_GOOGLE_TOKEN_DIR", "/secrets/google"))


def slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40] or "konto"


def accounts() -> list[str]:
    """Namen der verbundenen Google-Konten."""
    names = []
    for path in sorted(token_dir().glob("*.json")):
        try:
            names.append(json.loads(path.read_text(encoding="utf-8"))["name"])
        except (OSError, ValueError, KeyError):
            continue
    return names


def _load(label: str) -> dict:
    try:
        return json.loads((token_dir() / f"{slug(label)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GoogleError(f"Google-Konto „{label}“ ist nicht verbunden") from exc


def store_token(label: str, refresh_token: str, scope: str = SCOPES) -> None:
    folder = token_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug(label)}.json"
    path.write_text(json.dumps({"name": label, "refresh_token": refresh_token, "scope": scope}),
                    encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def services(label: str) -> list[str]:
    """Dienste, fuer die dieses Konto freigegeben ist (nach dem, was Google bestaetigt hat)."""
    try:
        granted = set(str(_load(label).get("scope") or SCOPES).split())
    except GoogleError:
        return []
    return [name for name, needed in SERVICE_SCOPES.items() if set(needed) <= granted]


def accounts_for(service: str) -> list[str]:
    return [label for label in accounts() if service in services(label)]


def forget(label: str) -> bool:
    """Entfernt das gespeicherte Token. Den Zugriff bei Google selbst widerrufst du unter
    myaccount.google.com > Sicherheit > Drittanbieterzugriff."""
    path = token_dir() / f"{slug(label)}.json"
    if not path.exists():
        return False
    path.unlink()
    return True


# ---- Anmeldung -------------------------------------------------------------------------

_states: dict[str, tuple[str, float]] = {}   # Zufallswert -> (Kontoname, gueltig bis)


def scopes_for(wanted: list[str] | None) -> str:
    chosen = [name for name in SERVICE_SCOPES if name in (wanted or [])] or ["kalender"]
    return " ".join(scope for name in chosen for scope in SERVICE_SCOPES[name])


def start_login(config: GoogleConfig, label: str, now: float | None = None,
                wanted: list[str] | None = None) -> str:
    """Adresse der Google-Anmeldung fuer die gewaehlten Dienste. Der Zufallswert schuetzt den
    Rueckweg vor Faelschung."""
    now = now or time.time()
    for key in [key for key, (_, until) in _states.items() if until < now]:
        del _states[key]
    state = secrets.token_urlsafe(24)
    _states[state] = (label.replace(":", "-").strip()[:60] or "Google", now + STATE_TTL)
    return AUTH_URL + "?" + urlencode({
        "client_id": config.client_id, "redirect_uri": config.redirect, "response_type": "code",
        "scope": scopes_for(wanted), "access_type": "offline", "prompt": "consent",
        "state": state})


def finish_login(config: GoogleConfig, code: str, state: str,
                 transport: httpx.BaseTransport | None = None, now: float | None = None) -> str:
    """Tauscht den Code von Google gegen das Erneuerungs-Token und speichert es. Gibt den
    Kontonamen zurueck."""
    label, until = _states.pop(state, ("", 0.0))
    if not label or until < (now or time.time()):
        raise GoogleError("Die Anmeldung ist abgelaufen oder gehoert nicht zu dieser Sitzung. "
                          "Bitte neu starten.")
    try:
        reply = httpx.Client(transport=transport, timeout=20).post(TOKEN_URL, data={
            "code": code, "client_id": config.client_id, "client_secret": config.client_secret,
            "redirect_uri": config.redirect, "grant_type": "authorization_code"})
    except httpx.HTTPError as exc:
        raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
    data = reply.json() if reply.status_code == 200 else {}
    if not data.get("refresh_token"):
        raise GoogleError(f"Google hat kein Erneuerungs-Token geliefert (HTTP {reply.status_code})")
    # Gespeichert wird, was Google tatsaechlich bestaetigt hat: Du kannst auf der Google-Seite
    # einzelne Rechte abwaehlen, dann bleibt der zugehoerige Dienst hier ausgeschaltet.
    store_token(label, data["refresh_token"], str(data.get("scope") or SCOPES))
    return label


# ---- Kalenderzugriff -------------------------------------------------------------------

def event_id(uid: str) -> str:
    """Google erlaubt in Termin-Kennungen nur a-v und 0-9."""
    return (re.sub(r"[^a-v0-9]", "", uid.lower()) or "brainmanager").ljust(5, "0")[:200]


def event_body(event: dict[str, str]) -> dict:
    """Unser Termin (titel, datum, uhrzeit, notiz) im Format der Calendar-API."""
    day = date.fromisoformat(event["datum"])
    body: dict = {"summary": event.get("titel") or "Termin",
                  "reminders": {"useDefault": False,
                                "overrides": [{"method": "popup", "minutes": 1440}]}}
    if event.get("notiz"):
        body["description"] = event["notiz"]
    if event.get("uhrzeit"):
        hour, minute = (int(part) for part in event["uhrzeit"].split(":"))
        start = datetime(day.year, day.month, day.day, hour, minute)
        zone = timezone_name()
        body["start"] = {"dateTime": start.isoformat(), "timeZone": zone}
        body["end"] = {"dateTime": (start + timedelta(hours=1)).isoformat(), "timeZone": zone}
    else:
        body["start"] = {"date": day.isoformat()}
        body["end"] = {"date": (day + timedelta(days=1)).isoformat()}
    return body


class GoogleCalendar:
    """Ein verbundenes Google-Konto."""

    def __init__(self, config: GoogleConfig, label: str,
                 transport: httpx.BaseTransport | None = None):
        self.config, self.label = config, label
        self._http = httpx.Client(transport=transport, timeout=20)
        self._access, self._until = "", 0.0

    def _token(self) -> str:
        if self._access and self._until > time.time() + 30:
            return self._access
        refresh = _load(self.label).get("refresh_token", "")
        try:
            reply = self._http.post(TOKEN_URL, data={
                "client_id": self.config.client_id, "client_secret": self.config.client_secret,
                "refresh_token": refresh, "grant_type": "refresh_token"})
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
        if reply.status_code != 200:
            raise GoogleError(f"Anmeldung für „{self.label}“ ist abgelaufen oder widerrufen; "
                              "Konto bitte neu verbinden")
        data = reply.json()
        self._access = data["access_token"]
        self._until = time.time() + int(data.get("expires_in", 3600))
        return self._access

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Aufruf mit Zugangstoken. `path` ist ein Pfad der Kalender-API oder eine volle Adresse."""
        url = path if path.startswith("https://") else API + path
        try:
            return self._http.request(method, url, **kwargs,
                                      headers={"Authorization": f"Bearer {self._token()}"})
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc

    def calendars(self) -> list[dict]:
        reply = self._call("GET", "/users/me/calendarList", params={"maxResults": 100})
        if reply.status_code != 200:
            raise GoogleError(f"Kalenderliste nicht lesbar (HTTP {reply.status_code})")
        return [{"id": item["id"], "name": item.get("summaryOverride") or item.get("summary", ""),
                 "schreibbar": item.get("accessRole") in ("owner", "writer"),
                 "haupt": bool(item.get("primary")), "sichtbar": item.get("selected", True)}
                for item in reply.json().get("items", [])]

    def add_event(self, calendar_id: str, event: dict[str, str], uid: str) -> bool:
        """Legt einen Termin an. Gibt es die Kennung schon, bleibt der vorhandene unveraendert
        und das Ergebnis ist False."""
        reply = self._call("POST", f"/calendars/{quote(calendar_id, safe='')}/events",
                           json={**event_body(event), "id": event_id(uid)})
        if reply.status_code == 409:
            return False
        if reply.status_code not in (200, 201):
            raise GoogleError(f"Google hat den Termin abgelehnt (HTTP {reply.status_code})")
        return True

    def put_event(self, calendar_id: str, event: dict[str, str], uid: str) -> str:
        """Traegt den Termin ein oder ersetzt den vorhandenen mit derselben Kennung ("neu" oder
        "geaendert"). Ein zuvor entfernter Termin wird dabei wieder sichtbar."""
        if self.add_event(calendar_id, event, uid):
            return "neu"
        reply = self._call("PUT", f"/calendars/{quote(calendar_id, safe='')}/events/{event_id(uid)}",
                           json={**event_body(event), "status": "confirmed"})
        if reply.status_code != 200:
            raise GoogleError(f"Google hat die Änderung abgelehnt (HTTP {reply.status_code})")
        return "geaendert"

    def remove_event(self, calendar_id: str, uid: str) -> bool:
        """Nimmt den Termin mit dieser Kennung heraus. False: Es gab ihn nicht (mehr)."""
        reply = self._call("DELETE", f"/calendars/{quote(calendar_id, safe='')}/events/{event_id(uid)}")
        if reply.status_code in (404, 410):
            return False
        if reply.status_code not in (200, 204):
            raise GoogleError(f"Google hat das Entfernen abgelehnt (HTTP {reply.status_code})")
        return True

    def events(self, calendar_id: str, start: datetime, end: datetime) -> list[dict]:
        """Alle Termine des Zeitraums mit Ende, Beschreibung, Stand (etag) und dem Vermerk, ob es ein Serientermin ist."""
        found: list[dict] = []
        params = {"timeMin": f"{start:%Y-%m-%dT%H:%M:%SZ}", "timeMax": f"{end:%Y-%m-%dT%H:%M:%SZ}", "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": 250}
        for _ in range(12):   # hoechstens 3000 Termine je Kalender
            reply = self._call("GET", f"/calendars/{quote(calendar_id, safe='')}/events", params=params)
            if reply.status_code != 200:
                raise GoogleError(f"Termine nicht lesbar (HTTP {reply.status_code})")
            data = reply.json()
            for item in data.get("items", []):
                begin, stop = item.get("start") or {}, item.get("end") or {}
                if item.get("status") == "cancelled" or not (begin.get("date") or begin.get("dateTime")):
                    continue
                whole = "date" in begin
                if whole:   # Google nennt bei ganztaegigen Terminen den Tag nach dem letzten
                    last = (date.fromisoformat(stop["date"]) - timedelta(days=1)).isoformat() if stop.get("date") else begin["date"]
                    ending = max(last, begin["date"])
                else:
                    ending = _local(stop["dateTime"]) if stop.get("dateTime") else ""
                found.append({"titel": item.get("summary", ""), "beginn": begin.get("date") or _local(begin["dateTime"]), "ende": ending,
                              "ganztaegig": whole, "ort": item.get("location", ""), "beschreibung": item.get("description", ""),
                              "uid": item.get("id", ""), "etag": item.get("etag", ""), "href": "", "serie": bool(item.get("recurringEventId"))})
            if not data.get("nextPageToken"):
                break
            params = {**params, "pageToken": data["nextPageToken"]}
        return found

    @staticmethod
    def _times(changes: dict) -> dict:
        if changes["ganztaegig"]:
            last = date.fromisoformat(changes["ende"]) + timedelta(days=1)
            return {"start": {"date": changes["beginn"], "dateTime": None, "timeZone": None}, "end": {"date": last.isoformat(), "dateTime": None, "timeZone": None}}
        zone = timezone_name()
        return {"start": {"dateTime": changes["beginn"] + ":00", "timeZone": zone, "date": None}, "end": {"dateTime": changes["ende"] + ":00", "timeZone": zone, "date": None}}

    def create_event(self, calendar_id: str, changes: dict) -> tuple[str, str]:
        """Legt einen neuen Termin an und gibt (Kennung, etag) zurueck."""
        from .caldav import repeat_rule
        body = {"summary": changes["titel"], "location": changes.get("ort", ""), "description": changes.get("beschreibung", ""), **self._times(changes)}
        if repeat_rule(changes):
            body["recurrence"] = [f"RRULE:{repeat_rule(changes)}"]
        reply = self._call("POST", f"/calendars/{quote(calendar_id, safe='')}/events", json=body)
        if reply.status_code not in (200, 201):
            raise GoogleError(f"Google hat den Termin abgelehnt (HTTP {reply.status_code})")
        data = reply.json()
        return str(data.get("id", "")), str(data.get("etag", ""))

    def delete_event(self, calendar_id: str, uid: str, etag: str) -> None:
        """Loescht einen Termin, aber nur, wenn er sich bei Google seit dem letzten Abgleich nicht geaendert hat."""
        url = f"{API}/calendars/{quote(calendar_id, safe='')}/events/{quote(uid, safe='')}"
        try:
            reply = self._http.request("DELETE", url, headers={"Authorization": f"Bearer {self._token()}", **({"If-Match": etag} if etag else {})})
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
        if reply.status_code == 412:
            raise GoogleConflict("Der Termin wurde inzwischen im Kalender geändert.")
        if reply.status_code in (404, 410):
            return
        if reply.status_code not in (200, 204):
            raise GoogleError(f"Google hat das Löschen abgelehnt (HTTP {reply.status_code})")

    def change_event(self, calendar_id: str, uid: str, etag: str, changes: dict) -> str:
        """Schreibt Titel, Zeit, Ort und Beschreibung eines Termins in den Kalender zurueck, aber nur, wenn er sich dort
        seit dem letzten Abgleich nicht geaendert hat. Gibt den neuen Stand (etag) zurueck."""
        body = {"summary": changes["titel"], "location": changes.get("ort", ""), "description": changes.get("beschreibung", ""), **self._times(changes)}
        url = f"{API}/calendars/{quote(calendar_id, safe='')}/events/{quote(uid, safe='')}"
        try:
            reply = self._http.request("PATCH", url, json=body, headers={"Authorization": f"Bearer {self._token()}", **({"If-Match": etag} if etag else {})})
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
        if reply.status_code == 412:
            raise GoogleConflict("Der Termin wurde inzwischen im Kalender geändert.")
        if reply.status_code in (404, 410):
            raise GoogleConflict("Diesen Termin gibt es im Kalender nicht mehr.")
        if reply.status_code != 200:
            raise GoogleError(f"Google hat die Änderung abgelehnt (HTTP {reply.status_code})")
        return str(reply.json().get("etag", ""))

    def upcoming(self, calendar_id: str, start: datetime, end: datetime) -> list[dict]:
        reply = self._call("GET", f"/calendars/{quote(calendar_id, safe='')}/events", params={
            "timeMin": f"{start:%Y-%m-%dT%H:%M:%SZ}", "timeMax": f"{end:%Y-%m-%dT%H:%M:%SZ}",
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 50})
        if reply.status_code != 200:
            raise GoogleError(f"Termine nicht lesbar (HTTP {reply.status_code})")
        events = []
        for item in reply.json().get("items", []):
            begin = item.get("start") or {}
            if not (begin.get("date") or begin.get("dateTime")):
                continue
            events.append({"titel": item.get("summary", ""),
                           "beginn": begin.get("date") or _local(begin["dateTime"]),
                           "ganztaegig": "date" in begin, "ort": item.get("location", ""), "uid": item.get("id", "")})
        return events


GoogleAccount = GoogleCalendar   # dasselbe verbundene Konto, von anderen Modulen genutzt (Mail)
