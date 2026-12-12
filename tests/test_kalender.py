from datetime import datetime

import httpx
import pytest

from brainmanager.core.empfehlung import to_ics
from brainmanager.modules.kalender.caldav import (CalDav, CalendarConfig, CalendarError,
                                                  parse_events)

CONFIG = CalendarConfig(url="https://dav.example.org/cal/privat", user="ich", password="x")

ICS = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Zahnarzt\\, Kontrolle\r\n"
       "DTSTART;TZID=Europe/Berlin:20261203T093000\r\nLOCATION:Praxis\r\nEND:VEVENT\r\n"
       "BEGIN:VEVENT\r\nSUMMARY:Frist Steuer\r\n erklaerung\r\nDTSTART;VALUE=DATE:20261215\r\n"
       "END:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:ohne Beginn\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def client(handler) -> CalDav:
    return CalDav(CONFIG, transport=httpx.MockTransport(handler))


def test_parse_events_reads_timed_and_all_day():
    events = parse_events(ICS)
    events = [{key: value for key, value in event.items() if key != "uid"} for event in events]   # die Kennung prueft ein eigener Test
    assert events == [
        {"titel": "Zahnarzt, Kontrolle", "beginn": "2026-12-03T09:30", "ganztaegig": False,
         "ort": "Praxis"},
        {"titel": "Frist Steuererklaerung", "beginn": "2026-12-15", "ganztaegig": True, "ort": ""}]


def test_add_event_never_overwrites():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(method=request.method, url=str(request.url), headers=request.headers,
                    body=request.content.decode())
        return httpx.Response(201)

    ics = to_ics({"titel": "Frist", "datum": "2026-12-15", "uhrzeit": "", "notiz": ""}, "aufgabe-7")
    assert client(handler).add_event(ics, "brainmanager-aufgabe-7") is True
    assert seen["method"] == "PUT"
    assert seen["url"] == "https://dav.example.org/cal/privat/brainmanager-aufgabe-7.ics"
    assert seen["headers"]["if-none-match"] == "*" and "SUMMARY:Frist" in seen["body"]
    assert seen["headers"]["authorization"].startswith("Basic ")


def test_existing_event_is_left_alone_and_errors_are_reported():
    assert client(lambda request: httpx.Response(412)).add_event("x", "a/b c") is False
    with pytest.raises(CalendarError):
        client(lambda request: httpx.Response(403)).add_event("x", "a")

    def down(request):
        raise httpx.ConnectError("weg")
    with pytest.raises(CalendarError):
        client(down).add_event("x", "a")


def test_upcoming_parses_multistatus_sorted():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "REPORT" and b"20261201T000000Z" in request.content
        body = ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" '
                'xmlns:c="urn:ietf:params:xml:ns:caldav"><d:response><d:propstat><d:prop>'
                f'<c:calendar-data>{ICS}</c:calendar-data></d:prop></d:propstat></d:response>'
                '</d:multistatus>')
        return httpx.Response(207, content=body.encode())

    events = client(handler).upcoming(datetime(2026, 12, 1), datetime(2026, 12, 31))
    assert [event["titel"] for event in events] == ["Zahnarzt, Kontrolle", "Frist Steuererklaerung"]
    with pytest.raises(CalendarError):
        client(lambda request: httpx.Response(401)).upcoming(datetime(2026, 12, 1),
                                                             datetime(2026, 12, 2))


def test_put_event_creates_or_replaces_and_remove_takes_it_out():
    store, calls = {}, []

    def handler(request):
        calls.append((request.method, request.url.path, request.headers.get("If-None-Match")))
        if request.method == "PUT":
            if request.headers.get("If-None-Match") == "*" and request.url.path in store:
                return httpx.Response(412)
            store[request.url.path] = request.content.decode()
            return httpx.Response(201)
        if request.method == "DELETE":
            return httpx.Response(204) if store.pop(request.url.path, None) else httpx.Response(404)
        return httpx.Response(405)

    dav = client(handler)
    first = to_ics({"titel": "Augenarzt", "datum": "2026-12-10", "uhrzeit": "09:00", "notiz": ""}, "brainmanager-aufgabe-7")
    moved = to_ics({"titel": "Augenarzt", "datum": "2026-12-17", "uhrzeit": "09:00", "notiz": ""}, "brainmanager-aufgabe-7")
    assert dav.put_event(first, "brainmanager-aufgabe-7") == "neu"
    assert dav.put_event(moved, "brainmanager-aufgabe-7") == "geaendert"          # neuer Tag: der alte Eintrag wird ersetzt
    assert "20261217" in store["/cal/privat/brainmanager-aufgabe-7.ics"] and len(store) == 1
    assert dav.add_event(first, "brainmanager-aufgabe-7") is False               # das einfache Eintragen ueberschreibt weiter nichts
    assert dav.remove_event("brainmanager-aufgabe-7") is True and store == {}
    assert dav.remove_event("brainmanager-aufgabe-7") is False                   # gibt es nicht mehr: kein Fehler
    assert dav.put_event(moved, "brainmanager-aufgabe-7") == "neu"                # nach "Rueckgaengig" wieder eintragen
    with pytest.raises(CalendarError):
        client(lambda request: httpx.Response(403)).remove_event("a")


def test_parse_events_keeps_the_calendar_uid():
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:abc-123@example.org\nSUMMARY:Notartermin\nDTSTART:20261210T093000\nEND:VEVENT\nEND:VCALENDAR"
    assert [event["uid"] for event in parse_events(ics)] == ["abc-123@example.org"]


def _begin(line: str) -> str:
    return parse_events(f"BEGIN:VEVENT\r\nSUMMARY:x\r\n{line}\r\nEND:VEVENT\r\n")[0]["beginn"]


def test_times_in_utc_are_shown_in_local_time(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    assert _begin("DTSTART:20261203T083000Z") == "2026-12-03T09:30"       # Winterzeit: eine Stunde
    assert _begin("DTSTART:20260703T083000Z") == "2026-07-03T10:30"       # Sommerzeit: zwei Stunden
    assert _begin("DTSTART:20261203T233000Z") == "2026-12-04T00:30"       # ueber Mitternacht


def test_times_of_another_zone_are_converted_and_plain_times_stay(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    assert _begin("DTSTART;TZID=Europe/London:20261203T083000") == "2026-12-03T09:30"
    assert _begin('DTSTART;TZID="Europe/Berlin":20261203T093000') == "2026-12-03T09:30"
    assert _begin("DTSTART:20261203T093000") == "2026-12-03T09:30"         # ohne Zone: wie sie dasteht
    assert _begin("DTSTART;TZID=W. Europe Standard Time:20261203T093000") == "2026-12-03T09:30"


def test_timezone_setting_decides_the_shown_time(monkeypatch):
    monkeypatch.setenv("BM_TIMEZONE", "Europe/Lisbon")
    assert _begin("DTSTART:20261203T083000Z") == "2026-12-03T08:30"
    monkeypatch.setenv("BM_TIMEZONE", "Nirgendwo/Ort")                     # unbekannt: Europe/Berlin
    assert _begin("DTSTART:20261203T083000Z") == "2026-12-03T09:30"


# ---- vollstaendig lesen und zurueckschreiben ------------------------------------------------------

from brainmanager.modules.kalender.caldav import CalendarConflict, parse_details, rewrite_event   # noqa: E402

FULL = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Example//DE\r\nBEGIN:VEVENT\r\nUID:abc-1\r\nDTSTAMP:20261101T080000Z\r\nSEQUENCE:2\r\n"
        "SUMMARY:Zahnarzt\\, Kontrolle\r\nDTSTART;TZID=Europe/Berlin:20261203T093000\r\nDTEND;TZID=Europe/Berlin:20261203T101500\r\n"
        "LOCATION:Praxis Dr. Weiß\r\nDESCRIPTION:Versichertenkarte\\nund Bonusheft\r\nATTENDEE;CN=Anna:mailto:anna@example.org\r\n"
        "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:Erinnerung\r\nTRIGGER:-PT30M\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
CHANGE = {"titel": "Zahnarzt; Kontrolle", "ganztaegig": False, "beginn": "2026-12-04T14:00", "ende": "2026-12-04T15:30", "ort": "Praxis Neu", "beschreibung": "Zeile 1\nZeile 2"}


def test_details_carry_end_description_and_series_flag(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    event = parse_details(FULL)[0]
    assert event["ende"] == "2026-12-03T10:15" and event["beschreibung"] == "Versichertenkarte\nund Bonusheft" and event["serie"] is False   # nicht die Beschreibung der Erinnerung
    one = lambda body: parse_details(f"BEGIN:VEVENT\r\nUID:x\r\nSUMMARY:x\r\n{body}\r\nEND:VEVENT\r\n")[0]
    assert one("DTSTART:20261203T083000Z\r\nDTEND:20261203T100000Z")["ende"] == "2026-12-03T11:00"
    assert one("DTSTART:20261203T083000Z\r\nDURATION:PT90M")["ende"] == "2026-12-03T11:00"
    assert one("DTSTART:20261203T083000Z")["ende"] == ""
    assert one("DTSTART;VALUE=DATE:20261215\r\nDTEND;VALUE=DATE:20261218") | {} == one("DTSTART;VALUE=DATE:20261215\r\nDTEND;VALUE=DATE:20261218")
    whole = one("DTSTART;VALUE=DATE:20261215\r\nDTEND;VALUE=DATE:20261218")
    assert whole["ganztaegig"] and whole["beginn"] == "2026-12-15" and whole["ende"] == "2026-12-17"      # der letzte Tag, nicht der danach
    assert one("DTSTART;VALUE=DATE:20261215")["ende"] == "2026-12-15" and one("DTSTART;VALUE=DATE:20261215\r\nDURATION:P2D")["ende"] == "2026-12-16"
    assert one("DTSTART:20261203T083000Z\r\nRRULE:FREQ=WEEKLY")["serie"] and one("DTSTART:20261203T083000Z\r\nRECURRENCE-ID:20261203T083000Z")["serie"]


def test_rewrite_changes_only_what_was_asked(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    out = rewrite_event(FULL, CHANGE, now=datetime(2026, 12, 2, 20, 0))
    assert "SUMMARY:Zahnarzt\\; Kontrolle\r\n" in out and "LOCATION:Praxis Neu\r\n" in out and "DESCRIPTION:Zeile 1\\nZeile 2\r\n" in out
    assert "DTSTART;TZID=Europe/Berlin:20261204T140000\r\n" in out and "DTEND;TZID=Europe/Berlin:20261204T153000\r\n" in out   # die Zeitzone des Termins bleibt
    assert "SEQUENCE:3\r\n" in out and "DTSTAMP:20261202T200000Z\r\n" in out and "LAST-MODIFIED:20261202T200000Z\r\n" in out
    assert "UID:abc-1\r\n" in out and "ATTENDEE;CN=Anna:mailto:anna@example.org\r\n" in out and "TRIGGER:-PT30M\r\n" in out and "DESCRIPTION:Erinnerung\r\n" in out
    assert out.count("SUMMARY:") == 1 and out.count("DTSTART") == 1 and out.count("BEGIN:VEVENT") == 1 and out.endswith("END:VCALENDAR\r\n")
    back = parse_details(out)[0]
    assert (back["titel"], back["beginn"], back["ende"], back["ort"], back["beschreibung"]) == ("Zahnarzt; Kontrolle", "2026-12-04T14:00", "2026-12-04T15:30", "Praxis Neu", "Zeile 1\nZeile 2")


def test_rewrite_keeps_the_kind_of_time_and_handles_all_day(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    utc = FULL.replace("DTSTART;TZID=Europe/Berlin:20261203T093000", "DTSTART:20261203T083000Z").replace("DTEND;TZID=Europe/Berlin:20261203T101500", "DTEND:20261203T091500Z")
    assert "DTSTART:20261204T130000Z\r\n" in rewrite_event(utc, CHANGE) and "DTEND:20261204T143000Z\r\n" in rewrite_event(utc, CHANGE)
    plain = FULL.replace("DTSTART;TZID=Europe/Berlin:", "DTSTART:").replace("DTEND;TZID=Europe/Berlin:", "DTEND:")
    assert "DTSTART:20261204T140000\r\n" in rewrite_event(plain, CHANGE)
    london = FULL.replace("TZID=Europe/Berlin", "TZID=Europe/London")
    assert "DTSTART;TZID=Europe/London:20261204T130000\r\n" in rewrite_event(london, CHANGE)
    days = rewrite_event(FULL, {**CHANGE, "ganztaegig": True, "beginn": "2026-12-04", "ende": "2026-12-05", "ort": "", "beschreibung": ""})
    assert "DTSTART;VALUE=DATE:20261204\r\n" in days and "DTEND;VALUE=DATE:20261206\r\n" in days and "LOCATION" not in days and "DESCRIPTION:Erinnerung" in days
    assert parse_details(days)[0]["ende"] == "2026-12-05"
    long = rewrite_event(FULL, {**CHANGE, "beschreibung": "Wort " * 60})
    assert all(len(line) <= 75 for line in long.split("\r\n")) and parse_details(long)[0]["beschreibung"] == "Wort " * 60


def test_rewrite_refuses_series():
    for extra in ("RRULE:FREQ=WEEKLY", "RECURRENCE-ID:20261203T083000Z"):
        with pytest.raises(CalendarError, match="Serientermine"):
            rewrite_event(FULL.replace("SEQUENCE:2", "SEQUENCE:2\r\n" + extra), CHANGE)
    with pytest.raises(CalendarError, match="mehrere Termine"):
        rewrite_event(FULL.replace("END:VCALENDAR", "BEGIN:VEVENT\r\nUID:abc-1\r\nDTSTART:20261210T083000Z\r\nEND:VEVENT\r\nEND:VCALENDAR"), CHANGE)


REPORT = ('<?xml version="1.0"?><D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><D:response><D:href>/cal/privat/abc-1.ics</D:href>'
          '<D:propstat><D:prop><D:getetag>"v7"</D:getetag><C:calendar-data>' + FULL.replace("&", "&amp;") + '</C:calendar-data></D:prop></D:propstat></D:response></D:multistatus>')


def test_events_carry_where_and_in_which_state_they_are_stored(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    def handler(request):
        assert request.method == "REPORT" and b"<D:getetag/>" in request.content
        return httpx.Response(207, text=REPORT)
    events = client(handler).events(datetime(2026, 12, 1), datetime(2026, 12, 31))
    assert len(events) == 1 and events[0]["href"] == "/cal/privat/abc-1.ics" and events[0]["etag"] == '"v7"' and events[0]["ende"] == "2026-12-03T10:15"


def test_change_is_written_only_if_the_calendar_did_not_change(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    seen = []
    def handler(request):
        seen.append((request.method, str(request.url), request.headers.get("If-Match"), request.content.decode()))
        if request.method == "GET":
            return httpx.Response(200, text=FULL, headers={"ETag": '"v7"'})
        return httpx.Response(204, headers={"ETag": '"v8"'})
    assert client(handler).change_event("/cal/privat/abc-1.ics", '"v7"', CHANGE) == '"v8"'
    assert [s[:3] for s in seen] == [("GET", "https://dav.example.org/cal/privat/abc-1.ics", None), ("PUT", "https://dav.example.org/cal/privat/abc-1.ics", '"v7"')]
    assert "SUMMARY:Zahnarzt\\; Kontrolle" in seen[1][3] and "ATTENDEE;CN=Anna" in seen[1][3]
    seen.clear()
    with pytest.raises(CalendarConflict, match="inzwischen im Kalender geändert"):
        client(handler).change_event("/cal/privat/abc-1.ics", '"v6"', CHANGE)      # der Kalender ist weiter als die lokale Kopie
    assert [s[0] for s in seen] == ["GET"]                                          # nichts geschrieben


def test_change_reports_conflicts_missing_events_and_foreign_addresses():
    late = lambda request: httpx.Response(200, text=FULL, headers={"ETag": '"v7"'}) if request.method == "GET" else httpx.Response(412)
    with pytest.raises(CalendarConflict):
        client(late).change_event("/cal/privat/abc-1.ics", '"v7"', CHANGE)
    with pytest.raises(CalendarConflict, match="nicht mehr"):
        client(lambda request: httpx.Response(404)).change_event("/cal/privat/abc-1.ics", '"v7"', CHANGE)
    with pytest.raises(CalendarError, match="gehört nicht zu diesem Kalender"):
        client(lambda request: httpx.Response(200)).change_event("https://anderswo.example.com/x.ics", "", CHANGE)
    with pytest.raises(CalendarError, match="abgelehnt"):
        client(lambda request: httpx.Response(200, text=FULL) if request.method == "GET" else httpx.Response(403)).change_event("/cal/privat/abc-1.ics", "", CHANGE)


# ---- anlegen und loeschen ------------------------------------------------------------------------

from brainmanager.modules.kalender.caldav import new_event_ics, repeat_rule   # noqa: E402


def test_new_event_is_written_in_utc_without_overwriting(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    seen = []
    def handler(request):
        seen.append((request.method, str(request.url), request.headers.get("If-None-Match"), request.content.decode()))
        return httpx.Response(201, headers={"ETag": '"n1"'})
    href, etag = client(handler).create_event("neu-1@brainmanager", {**CHANGE, "wiederholung": "", "bis": ""})
    assert href == "/cal/privat/neu-1-brainmanager.ics" and etag == '"n1"' and seen[0][0] == "PUT" and seen[0][2] == "*"
    body = seen[0][3]
    assert "UID:neu-1@brainmanager\r\n" in body and "DTSTART:20261204T130000Z\r\n" in body and "DTEND:20261204T143000Z\r\n" in body and "RRULE" not in body
    back = parse_details(body)[0]
    assert (back["titel"], back["beginn"], back["ende"], back["ort"]) == ("Zahnarzt; Kontrolle", "2026-12-04T14:00", "2026-12-04T15:30", "Praxis Neu")
    with pytest.raises(CalendarError, match="abgelehnt"):
        client(lambda request: httpx.Response(412)).create_event("x", {**CHANGE, "wiederholung": ""})


def test_repeat_rules(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    assert repeat_rule({"wiederholung": "", "ganztaegig": False}) == ""
    assert repeat_rule({"wiederholung": "woechentlich", "bis": "", "ganztaegig": False}) == "FREQ=WEEKLY"
    assert repeat_rule({"wiederholung": "monatlich", "bis": "2027-03-01", "ganztaegig": False}) == "FREQ=MONTHLY;UNTIL=20270301T225959Z"
    assert repeat_rule({"wiederholung": "jaehrlich", "bis": "2030-01-01", "ganztaegig": True}) == "FREQ=YEARLY;UNTIL=20300101"
    days = new_event_ics({"titel": "Urlaub", "ganztaegig": True, "beginn": "2026-12-15", "ende": "2026-12-17", "wiederholung": "jaehrlich", "bis": ""}, "u1")
    assert "DTSTART;VALUE=DATE:20261215\r\n" in days and "DTEND;VALUE=DATE:20261218\r\n" in days and "RRULE:FREQ=YEARLY\r\n" in days
    assert parse_details(days)[0]["serie"] is True


def test_delete_only_if_unchanged():
    seen = []
    def handler(request):
        seen.append((request.method, request.headers.get("If-Match")))
        return httpx.Response(204)
    client(handler).delete_event("/cal/privat/abc-1.ics", '"v7"')
    assert seen == [("DELETE", '"v7"')]
    client(lambda request: httpx.Response(404)).delete_event("/cal/privat/abc-1.ics", '"v7"')   # schon weg: in Ordnung
    with pytest.raises(CalendarConflict):
        client(lambda request: httpx.Response(412)).delete_event("/cal/privat/abc-1.ics", '"v7"')
    with pytest.raises(CalendarError, match="gehört nicht zu diesem Kalender"):
        client(lambda request: httpx.Response(204)).delete_event("https://anderswo.example.com/x.ics", "")
