"""Kalender per CalDAV: Termine eintragen und kommende Termine lesen.

Geschrieben wird nur auf deine Veranlassung: wenn du eine Termin-Empfehlung ausfuehrst (ein neuer Termin wird mit
"If-None-Match: *" angelegt, sodass nichts ueberschrieben werden kann) oder wenn du einen vorhandenen Termin in der
Kalenderansicht aenderst (change_event; nur mit eingeschaltetem Schalter, nur wenn der Kalender noch denselben
Stand hat, nie bei Serienterminen). Geloescht wird nie ein Termin, den BrainManager nicht selbst angelegt hat.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx

from ...core.zeit import local_zone, to_local

NS_CALDAV = "urn:ietf:params:xml:ns:caldav"

QUERY = """<?xml version="1.0" encoding="utf-8"?>
<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">
<D:prop><D:getetag/><C:calendar-data><C:expand start="{start}" end="{end}"/></C:calendar-data></D:prop>
<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT">
<C:time-range start="{start}" end="{end}"/>
</C:comp-filter></C:comp-filter></C:filter>
</C:calendar-query>"""


class CalendarError(RuntimeError):
    """Der Kalender hat die Anfrage abgelehnt oder ist nicht erreichbar."""


class CalendarConflict(CalendarError):
    """Der Termin wurde im Kalender geaendert, seit BrainManager ihn zuletzt gelesen hat."""


@dataclass(frozen=True)
class CalendarConfig:
    url: str
    user: str
    password: str
    name: str = "Kalender"

    @classmethod
    def from_env(cls, prefix: str = "BM_CALDAV") -> "CalendarConfig":
        """Ein CalDAV-Kalender. Der erste heisst BM_CALDAV_..., weitere BM_CALDAV_2_... bis 9."""
        def env(key: str) -> str:
            return os.environ.get(f"{prefix}_{key}", "")
        url = env("URL").strip()
        return cls(url=url, user=env("USER").strip(), password=env("PASSWORD"),
                   name=env("NAME").strip() or url.rstrip("/").rsplit("/", 1)[-1] or "Kalender")

    @property
    def ready(self) -> bool:
        return bool(self.url and self.user and self.password)


def _unfold(ics: str) -> list[str]:
    """Fortsetzungszeilen (beginnen mit Leerzeichen oder Tab) wieder zusammenfuegen."""
    lines: list[str] = []
    for line in ics.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        elif line:
            lines.append(line)
    return lines


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m[1] in "nN" else m[1], value)


def _named_zone(params: str) -> tzinfo | None:
    match = re.search(r"TZID=\"?([^\";:]+)", params, re.IGNORECASE)
    if not match:
        return None
    try:
        return ZoneInfo(match.group(1).strip())
    except Exception:   # z. B. Windows-Namen: dann gilt die Uhrzeit, wie sie dasteht
        return None


def _start(params: str, value: str) -> tuple[str, bool]:
    """(Beginn als ISO-Text in Ortszeit, ganztaegig?) aus einer DTSTART-Zeile. Zeiten in UTC (so liefert
    der Kalender aufgeloeste Serientermine) und in einer anderen Zeitzone werden umgerechnet."""
    value = value.strip()
    if "VALUE=DATE" in params.upper() and "DATE-TIME" not in params.upper() or len(value) == 8:
        return f"{value[:4]}-{value[4:6]}-{value[6:8]}", True
    stamp = datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    zone = timezone.utc if value.endswith("Z") else _named_zone(params)
    if zone is not None:
        return to_local(stamp.replace(tzinfo=zone)), False
    return stamp.isoformat(timespec="minutes"), False


DURATION = re.compile(r"^P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def _end(event: dict, end_line: tuple[str, str] | None, duration: str) -> str:
    """Ende eines Termins in der Form des Beginns. Ganztaegig: der letzte Tag (die Kalenderdatei nennt den Tag danach)."""
    begin, all_day = event["beginn"], event["ganztaegig"]
    try:
        if end_line:
            value, whole = _start(*end_line)
            if all_day and whole:
                return max(date.fromisoformat(value) - timedelta(days=1), date.fromisoformat(begin)).isoformat()
            return value if not all_day and not whole else ""
        match = DURATION.match(duration.strip().upper()) if duration else None
        if match and any(match.groups()):
            weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
            span = timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)
            if all_day:
                return (date.fromisoformat(begin) + max(span - timedelta(days=1), timedelta(0))).isoformat()
            return (datetime.fromisoformat(begin) + span).isoformat(timespec="minutes")
    except ValueError:
        pass
    return begin if all_day else ""


def parse_details(ics: str) -> list[dict]:
    """Alle Termine einer Kalenderdatei mit Beginn, Ende, Ort, Beschreibung und dem Vermerk, ob es ein Serientermin ist."""
    events, current, depth = [], None, 0
    for line in _unfold(ics):
        if line == "BEGIN:VEVENT":
            current, depth = {"titel": "", "beginn": "", "ganztaegig": False, "ort": "", "uid": "", "ende": "", "beschreibung": "", "serie": False}, 0
            end_line, duration = None, ""
        elif line == "END:VEVENT":
            if current and current["beginn"]:
                current["ende"] = _end(current, end_line, duration)
                events.append(current)
            current = None
        elif current is not None and line.startswith("BEGIN:"):
            depth += 1   # eine Erinnerung im Termin: Ihre Beschreibung ist nicht die des Termins
        elif current is not None and line.startswith("END:"):
            depth -= 1
        elif current is not None and depth == 0 and ":" in line:
            head, _, value = line.partition(":")
            name, _, params = head.partition(";")
            name = name.upper()
            if name == "SUMMARY":
                current["titel"] = _unescape(value)
            elif name == "LOCATION":
                current["ort"] = _unescape(value)
            elif name == "DESCRIPTION":
                current["beschreibung"] = _unescape(value)
            elif name == "UID":   # daran erkennt BrainManager den Termin wieder (Adresse, Kommentare, Vorgang)
                current["uid"] = value.strip()
            elif name in ("RRULE", "RDATE", "RECURRENCE-ID"):
                current["serie"] = True
            elif name == "DTEND":
                end_line = (params, value)
            elif name == "DURATION":
                duration = value
            elif name == "DTSTART":
                try:
                    current["beginn"], current["ganztaegig"] = _start(params, value)
                except ValueError:
                    pass
    return events


def parse_events(ics: str) -> list[dict]:
    """Die Termine in der knappen Form: Titel, Beginn, ganztaegig, Ort, Kennung."""
    return [{key: event[key] for key in ("titel", "beginn", "ganztaegig", "ort", "uid")} for event in parse_details(ics)]


def _fold(line: str) -> str:
    """Lange Zeilen umbrechen, wie Kalenderdateien es verlangen (Fortsetzung beginnt mit einem Leerzeichen)."""
    parts = [line[:70]] + [line[index:index + 69] for index in range(70, len(line), 69)]
    return "\r\n ".join(parts)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _time_lines(changes: dict, start_head: str, start_value: str) -> list[str]:
    """DTSTART und DTEND fuer die geaenderte Zeit. Die Zeitzone bleibt, wie sie im Termin stand: mit Namen, in UTC
    oder ohne Angabe. Ein Termin, der bisher ganztaegig war und jetzt eine Uhrzeit bekommt, steht in UTC."""
    if changes["ganztaegig"]:
        first, last = date.fromisoformat(changes["beginn"]), date.fromisoformat(changes["ende"])
        return [f"DTSTART;VALUE=DATE:{first:%Y%m%d}", f"DTEND;VALUE=DATE:{last + timedelta(days=1):%Y%m%d}"]
    local = local_zone()
    start = datetime.fromisoformat(changes["beginn"]).replace(tzinfo=local)
    stop = datetime.fromisoformat(changes["ende"]).replace(tzinfo=local)
    params = start_head.partition(";")[2]
    named = re.search(r"TZID=\"?([^\";:]+)", params, re.IGNORECASE)
    zone = _named_zone(params)
    if named and zone is not None:
        tzid = f";TZID={named.group(1).strip()}"
        return [f"DTSTART{tzid}:{start.astimezone(zone):%Y%m%dT%H%M%S}", f"DTEND{tzid}:{stop.astimezone(zone):%Y%m%dT%H%M%S}"]
    plain = len(start_value.strip()) > 8 and not start_value.strip().endswith("Z") and not named
    if plain:   # ohne Zeitzone: Die Uhrzeit gilt, wie sie dasteht
        return [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{stop:%Y%m%dT%H%M%S}"]
    return [f"DTSTART:{start.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}", f"DTEND:{stop.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"]


REPEATS = {"taeglich": "DAILY", "woechentlich": "WEEKLY", "monatlich": "MONTHLY", "jaehrlich": "YEARLY"}


def repeat_rule(changes: dict) -> str:
    """Die Wiederholungsregel (RRULE ohne Praefix) fuer einen neuen Termin, leer ohne Wiederholung. Ende einschliesslich
    des Tages changes["bis"]; bei Terminen mit Uhrzeit in UTC, wie der Kalender es verlangt."""
    freq = REPEATS.get(str(changes.get("wiederholung") or ""))
    if not freq:
        return ""
    until = str(changes.get("bis") or "")
    if not until:
        return f"FREQ={freq}"
    last = date.fromisoformat(until)
    if changes["ganztaegig"]:
        return f"FREQ={freq};UNTIL={last:%Y%m%d}"
    stop = datetime.combine(last, datetime.max.time().replace(microsecond=0)).replace(tzinfo=local_zone()).astimezone(timezone.utc)
    return f"FREQ={freq};UNTIL={stop:%Y%m%dT%H%M%SZ}"


def new_event_ics(changes: dict, uid: str, now: datetime | None = None) -> str:
    """Kalenderdatei fuer einen neuen Termin, den du in BrainManager anlegst. Zeiten in UTC, ganztaegig als Tage;
    ohne Erinnerung (die setzt du, wenn gewuenscht, im Kalender selbst)."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BrainManager//DE", "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"CREATED:{stamp}",
             f"LAST-MODIFIED:{stamp}", "SEQUENCE:0", f"SUMMARY:{_escape(changes['titel'])}", *_time_lines(changes, "DTSTART", "")]
    if repeat_rule(changes):
        lines.append(f"RRULE:{repeat_rule(changes)}")
    if changes.get("ort"):
        lines.append(f"LOCATION:{_escape(changes['ort'])}")
    if changes.get("beschreibung"):
        lines.append(f"DESCRIPTION:{_escape(changes['beschreibung'])}")
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def rewrite_event(ics: str, changes: dict, now: datetime | None = None) -> str:
    """Aendert in einer Kalenderdatei mit genau einem Termin Titel, Zeit, Ort und Beschreibung. Alles andere bleibt,
    wie es ist: Erinnerungen, Teilnehmer, Kennung. Serientermine werden abgelehnt."""
    lines = _unfold(ics)
    if sum(1 for line in lines if line == "BEGIN:VEVENT") != 1:
        raise CalendarError("Diese Kalenderdatei enthält mehrere Termine (eine Serie mit Ausnahmen). Bitte im Kalender selbst ändern.")
    first, last = lines.index("BEGIN:VEVENT"), lines.index("END:VEVENT")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    out, depth, sequence, start_head, start_value = [], 0, 0, "DTSTART", ""
    for line in lines[first + 1:last]:
        name = line.partition(":")[0].partition(";")[0].upper()
        if line.startswith("BEGIN:"):
            depth += 1
        elif line.startswith("END:"):
            depth -= 1
        elif depth == 0:
            if name in ("RRULE", "RDATE", "RECURRENCE-ID", "EXDATE"):
                raise CalendarError("Serientermine lassen sich hier nicht ändern. Bitte im Kalender selbst ändern.")
            if name == "DTSTART":
                start_head, _, start_value = line.partition(":")
            if name == "SEQUENCE":
                sequence = int(line.partition(":")[2]) if line.partition(":")[2].strip().isdigit() else 0
            if name in ("SUMMARY", "LOCATION", "DESCRIPTION", "DTSTART", "DTEND", "DURATION", "DTSTAMP", "LAST-MODIFIED", "SEQUENCE"):
                continue   # wird unten neu geschrieben
        out.append(line)
    fresh = [f"DTSTAMP:{stamp}", f"LAST-MODIFIED:{stamp}", f"SEQUENCE:{sequence + 1}", f"SUMMARY:{_escape(changes['titel'])}",
             *_time_lines(changes, start_head, start_value)]
    if changes.get("ort"):
        fresh.append(f"LOCATION:{_escape(changes['ort'])}")
    if changes.get("beschreibung"):
        fresh.append(f"DESCRIPTION:{_escape(changes['beschreibung'])}")
    body = lines[:first + 1] + fresh + out + lines[last:]
    return "\r\n".join(_fold(line) for line in body) + "\r\n"


class CalDav:
    def __init__(self, config: CalendarConfig, transport: httpx.BaseTransport | None = None):
        self._base = config.url.rstrip("/") + "/"
        self._http = httpx.Client(auth=(config.user, config.password), timeout=20,
                                  transport=transport, follow_redirects=False)

    def add_event(self, ics: str, uid: str) -> bool:
        """Legt einen neuen Termin an. Gibt es die Kennung schon, bleibt der vorhandene Termin
        unveraendert und das Ergebnis ist False."""
        name = re.sub(r"[^A-Za-z0-9._-]", "-", uid) + ".ics"
        try:
            reply = self._http.put(self._base + name, content=ics.encode("utf-8"),
                                   headers={"Content-Type": "text/calendar; charset=utf-8",
                                            "If-None-Match": "*"})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code == 412:   # gibt es schon: nichts ueberschreiben
            return False
        if reply.status_code not in (200, 201, 204):
            raise CalendarError(f"Kalender hat den Termin abgelehnt (HTTP {reply.status_code})")
        return True

    def put_event(self, ics: str, uid: str) -> str:
        """Traegt den Termin ein oder ersetzt den vorhandenen mit derselben Kennung. Gibt "neu"
        oder "geaendert" zurueck. Fuer Termine, die BrainManager selbst angelegt hat."""
        if self.add_event(ics, uid):
            return "neu"
        name = re.sub(r"[^A-Za-z0-9._-]", "-", uid) + ".ics"
        try:
            reply = self._http.put(self._base + name, content=ics.encode("utf-8"),
                                   headers={"Content-Type": "text/calendar; charset=utf-8"})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code not in (200, 201, 204):
            raise CalendarError(f"Kalender hat die Änderung abgelehnt (HTTP {reply.status_code})")
        return "geaendert"

    def remove_event(self, uid: str) -> bool:
        """Nimmt den Termin mit dieser Kennung heraus. False: Es gab ihn nicht (mehr)."""
        name = re.sub(r"[^A-Za-z0-9._-]", "-", uid) + ".ics"
        try:
            reply = self._http.delete(self._base + name)
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code in (404, 410):
            return False
        if reply.status_code not in (200, 202, 204):
            raise CalendarError(f"Kalender hat das Entfernen abgelehnt (HTTP {reply.status_code})")
        return True

    def upcoming(self, start: datetime, end: datetime) -> list[dict]:
        body = QUERY.format(start=f"{start:%Y%m%dT%H%M%SZ}", end=f"{end:%Y%m%dT%H%M%SZ}")
        try:
            reply = self._http.request("REPORT", self._base, content=body.encode("utf-8"),
                                       headers={"Content-Type": "application/xml; charset=utf-8",
                                                "Depth": "1"})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code != 207:
            raise CalendarError(f"Kalender hat die Abfrage abgelehnt (HTTP {reply.status_code})")
        try:
            root = ET.fromstring(reply.content)
        except ET.ParseError as exc:
            raise CalendarError("Antwort des Kalenders nicht lesbar") from exc
        events: list[dict] = []
        for node in root.iter(f"{{{NS_CALDAV}}}calendar-data"):
            events.extend(parse_events(node.text or ""))
        return sorted(events, key=lambda event: event["beginn"])

    def events(self, start: datetime, end: datetime) -> list[dict]:
        """Alle Termine des Zeitraums mit Ende, Beschreibung und dem, was zum Zurueckschreiben noetig ist: der Adresse
        der Kalenderdatei (href) und ihrem Stand (etag). Serientermine kommen als einzelne Termine."""
        body = QUERY.format(start=f"{start:%Y%m%dT%H%M%SZ}", end=f"{end:%Y%m%dT%H%M%SZ}")
        try:
            reply = self._http.request("REPORT", self._base, content=body.encode("utf-8"),
                                       headers={"Content-Type": "application/xml; charset=utf-8", "Depth": "1"})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code != 207:
            raise CalendarError(f"Kalender hat die Abfrage abgelehnt (HTTP {reply.status_code})")
        try:
            root = ET.fromstring(reply.content)
        except ET.ParseError as exc:
            raise CalendarError("Antwort des Kalenders nicht lesbar") from exc
        found: list[dict] = []
        for response in root.iter("{DAV:}response"):
            href = (response.findtext("{DAV:}href") or "").strip()
            etag = next((node.text or "" for node in response.iter("{DAV:}getetag")), "").strip()
            for node in response.iter(f"{{{NS_CALDAV}}}calendar-data"):
                found.extend({**event, "href": href, "etag": etag} for event in parse_details(node.text or ""))
        return sorted(found, key=lambda event: event["beginn"])

    def _address(self, href: str) -> str:
        """Die volle Adresse einer Kalenderdatei. Sie muss auf demselben Server liegen wie der Kalender."""
        url = urljoin(self._base, href)
        if urlsplit(url).netloc != urlsplit(self._base).netloc or not href:
            raise CalendarError("Die Adresse dieses Termins gehört nicht zu diesem Kalender.")
        return url

    def create_event(self, uid: str, changes: dict) -> tuple[str, str]:
        """Legt einen neuen Termin an, ohne etwas zu ueberschreiben (If-None-Match). Gibt (href, etag) zurueck."""
        name = re.sub(r"[^A-Za-z0-9._-]", "-", uid) + ".ics"
        try:
            reply = self._http.put(self._base + name, content=new_event_ics(changes, uid).encode("utf-8"),
                                   headers={"Content-Type": "text/calendar; charset=utf-8", "If-None-Match": "*"})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code not in (200, 201, 204):
            raise CalendarError(f"Kalender hat den Termin abgelehnt (HTTP {reply.status_code})")
        return urlsplit(self._base + name).path, reply.headers.get("ETag", "").strip()

    def delete_event(self, href: str, etag: str) -> None:
        """Loescht einen Termin, aber nur, wenn er sich im Kalender seit dem letzten Abgleich nicht geaendert hat."""
        url = self._address(href)
        try:
            reply = self._http.delete(url, headers={"If-Match": etag} if etag else {})
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code == 412:
            raise CalendarConflict("Der Termin wurde inzwischen im Kalender geändert.")
        if reply.status_code in (404, 410):
            return   # schon weg: Das Ziel ist erreicht
        if reply.status_code not in (200, 202, 204):
            raise CalendarError(f"Kalender hat das Löschen abgelehnt (HTTP {reply.status_code})")

    def change_event(self, href: str, etag: str, changes: dict) -> str:
        """Schreibt eine Aenderung in den Kalender zurueck: holt den Termin, wie er jetzt im Kalender steht, aendert
        Titel, Zeit, Ort und Beschreibung und speichert ihn nur, wenn er sich seit dem letzten Abgleich nicht
        geaendert hat. Gibt den neuen Stand (etag) zurueck."""
        url = self._address(href)
        try:
            current = self._http.get(url)
            if current.status_code == 404:
                raise CalendarConflict("Diesen Termin gibt es im Kalender nicht mehr.")
            if current.status_code != 200:
                raise CalendarError(f"Kalender hat den Termin nicht herausgegeben (HTTP {current.status_code})")
            now = current.headers.get("ETag", "").strip()
            if etag and now and now != etag:
                raise CalendarConflict("Der Termin wurde inzwischen im Kalender geändert.")
            headers = {"Content-Type": "text/calendar; charset=utf-8"}
            if now or etag:
                headers["If-Match"] = now or etag   # nur speichern, wenn der Kalender noch denselben Stand hat
            reply = self._http.put(url, content=rewrite_event(current.text, changes).encode("utf-8"), headers=headers)
        except httpx.HTTPError as exc:
            raise CalendarError(f"Kalender nicht erreichbar: {exc}") from exc
        if reply.status_code == 412:
            raise CalendarConflict("Der Termin wurde inzwischen im Kalender geändert.")
        if reply.status_code not in (200, 201, 204):
            raise CalendarError(f"Kalender hat die Änderung abgelehnt (HTTP {reply.status_code})")
        return reply.headers.get("ETag", "").strip()
