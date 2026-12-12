import json
from datetime import datetime
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from brainmanager.modules.kalender import google, kalender
from brainmanager.modules.kalender.caldav import CalendarError

CONFIG = google.GoogleConfig(client_id="cid", client_secret="geheim",
                             redirect="http://localhost:8020/api/google/callback")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith(("BM_CALDAV", "BM_GOOGLE", "BM_KALENDER")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path / "google"))
    monkeypatch.setenv("BM_GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("BM_GOOGLE_CLIENT_SECRET", "geheim")
    google._states.clear()
    kalender.reset_cache()


def fake_google(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), request.content.decode(),
                      request.headers.get("authorization", "")))
        url = str(request.url)
        if url == google.TOKEN_URL:
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json={"access_token": "a", "refresh_token": "r-" + form["code"][0]})
            if form["refresh_token"] == ["widerrufen"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        if url.startswith(google.API + "/users/me/calendarList"):
            return httpx.Response(200, json={"items": [
                {"id": "ich@example.org", "summary": "Privat", "accessRole": "owner", "primary": True, "selected": True},
                {"id": "feiertage#holiday@group.v.calendar.google.com", "summary": "Feiertage", "accessRole": "reader", "selected": True},
                {"id": "alt@example.org", "summary": "Ausgeblendet", "accessRole": "owner", "selected": False}]})
        if request.method == "POST":
            body = json.loads(request.content)
            return httpx.Response(409 if body["id"].endswith("9") else 200, json={})
        return httpx.Response(200, json={"items": [
            {"summary": "Zahnarzt", "start": {"dateTime": "2026-12-03T09:30:00+01:00"}, "location": "Praxis"},
            {"summary": "Frist", "start": {"date": "2026-12-15"}}, {"summary": "kaputt"}]})
    return httpx.MockTransport(handler)


def test_login_url_and_token_exchange():
    url = google.start_login(CONFIG, "Privat: Haupt", now=1000.0)
    query = parse_qs(urlparse(url).query)
    assert url.startswith(google.AUTH_URL) and query["access_type"] == ["offline"]
    assert query["redirect_uri"] == [CONFIG.redirect] and query["prompt"] == ["consent"]
    assert "calendar.events" in query["scope"][0] and "calendarlist.readonly" in query["scope"][0]
    calls = []
    label = google.finish_login(CONFIG, "code1", query["state"][0], fake_google(calls), now=1100.0)
    assert label == "Privat- Haupt" and google.accounts() == ["Privat- Haupt"]   # kein Doppelpunkt im Namen
    assert google._load(label)["refresh_token"] == "r-code1"
    with pytest.raises(google.GoogleError):          # Zufallswert gilt nur einmal
        google.finish_login(CONFIG, "code1", query["state"][0], fake_google(calls), now=1100.0)


def test_expired_or_foreign_state_is_rejected():
    state = parse_qs(urlparse(google.start_login(CONFIG, "A", now=1000.0)).query)["state"][0]
    with pytest.raises(google.GoogleError):
        google.finish_login(CONFIG, "c", state, fake_google([]), now=1000.0 + google.STATE_TTL + 1)
    with pytest.raises(google.GoogleError):
        google.finish_login(CONFIG, "c", "erfunden", fake_google([]), now=1000.0)
    assert google.accounts() == []


def test_event_body_and_id():
    all_day = google.event_body({"titel": "Frist", "datum": "2026-12-31", "uhrzeit": "", "notiz": "n"})
    assert all_day["start"] == {"date": "2026-12-31"} and all_day["end"] == {"date": "2027-01-01"}
    assert all_day["description"] == "n"
    timed = google.event_body({"titel": "", "datum": "2026-12-03", "uhrzeit": "09:30", "notiz": ""})
    assert timed["summary"] == "Termin" and timed["start"] == {"dateTime": "2026-12-03T09:30:00", "timeZone": "Europe/Berlin"}
    assert timed["end"]["dateTime"] == "2026-12-03T10:30:00"
    assert google.event_id("brainmanager-aufgabe-7") == "brainmanageraufgabe7"
    assert google.event_id("XY-1") == "10000"       # nur a-v und 0-9, mindestens 5 Zeichen


def test_calendars_events_and_no_overwrite():
    google.store_token("Privat", "gut")
    calls = []
    account = google.GoogleCalendar(CONFIG, "Privat", fake_google(calls))
    cals = account.calendars()
    assert [(c["name"], c["schreibbar"]) for c in cals] == [("Privat", True), ("Feiertage", False), ("Ausgeblendet", True)]
    assert account.add_event("ich@example.org", {"titel": "Frist", "datum": "2026-12-15", "uhrzeit": "", "notiz": ""}, "aufgabe-7") is True
    assert account.add_event("ich@example.org", {"titel": "Frist", "datum": "2026-12-15", "uhrzeit": "", "notiz": ""}, "aufgabe-9") is False
    posts = [c for c in calls if c[0] == "POST" and "/events" in c[1]]
    assert "/calendars/ich%40example.org/events" in posts[0][1] and posts[0][3] == "Bearer zugang"
    events = account.upcoming("feiertage#holiday@group.v.calendar.google.com", datetime(2026, 12, 1), datetime(2026, 12, 31))
    events = [{key: value for key, value in event.items() if key != "uid"} for event in events]   # die Kennung prueft ein eigener Test
    assert events == [{"titel": "Zahnarzt", "beginn": "2026-12-03T09:30", "ganztaegig": False, "ort": "Praxis"},
                      {"titel": "Frist", "beginn": "2026-12-15", "ganztaegig": True, "ort": ""}]
    assert "feiertage%23holiday" in calls[-1][1]
    assert sum(1 for c in calls if c[1] == google.TOKEN_URL) == 1      # Zugangstoken wird wiederverwendet


def test_revoked_account_reports_clearly():
    google.store_token("Alt", "widerrufen")
    with pytest.raises(google.GoogleError, match="neu verbinden"):
        google.GoogleCalendar(CONFIG, "Alt", fake_google([])).calendars()
    with pytest.raises(google.GoogleError, match="nicht verbunden"):
        google.GoogleCalendar(CONFIG, "Unbekannt", fake_google([])).calendars()
    assert google.forget("Alt") is True and google.forget("Alt") is False


def test_registry_combines_caldav_and_google(monkeypatch):
    monkeypatch.setenv("BM_CALDAV_URL", "https://cloud.example.org/remote.php/dav/calendars/max/familie/")
    monkeypatch.setenv("BM_CALDAV_USER", "max")
    monkeypatch.setenv("BM_CALDAV_PASSWORD", "x")
    monkeypatch.setenv("BM_CALDAV_3_URL", "https://dav.example.org/cal/")
    monkeypatch.setenv("BM_CALDAV_3_USER", "ich")
    monkeypatch.setenv("BM_CALDAV_3_PASSWORD", "y")
    monkeypatch.setenv("BM_CALDAV_3_NAME", "GMX")
    google.store_token("Privat", "gut")
    google.store_token("Alt", "widerrufen")
    found, errors = kalender.calendars(fresh=True, transport=fake_google([]))
    assert [(c["id"], c["name"], c["schreibbar"]) for c in found] == [
        ("caldav:1", "familie", True), ("caldav:3", "GMX", True),
        ("google:Privat:ich@example.org", "Privat (Privat)", True),
        ("google:Privat:feiertage#holiday@group.v.calendar.google.com", "Feiertage (Privat)", False)]
    assert len(errors) == 1 and "Alt" in errors[0]
    assert kalender.default_target(found) == "caldav:1"
    monkeypatch.setenv("BM_KALENDER_ZIEL", "google:Privat:ich@example.org")
    assert kalender.default_target(found) == "google:Privat:ich@example.org"
    monkeypatch.setenv("BM_KALENDER_ZIEL", "google:Privat:feiertage#holiday@group.v.calendar.google.com")
    assert kalender.default_target(found) == "caldav:1"            # nur lesbar: kein Ziel
    assert kalender.default_target([]) is None


def test_registry_routes_events_to_the_chosen_calendar(monkeypatch):
    monkeypatch.setenv("BM_CALDAV_URL", "https://cloud.example.org/remote.php/dav/calendars/max/familie/")
    monkeypatch.setenv("BM_CALDAV_USER", "max")
    monkeypatch.setenv("BM_CALDAV_PASSWORD", "x")
    google.store_token("Privat", "gut")
    event = {"titel": "Frist", "datum": "2026-12-15", "uhrzeit": "", "notiz": ""}
    calls = []
    assert kalender.add_event("google:Privat:ich@example.org", event, "brainmanager-aufgabe-7", fake_google(calls)) is True
    assert any("/calendars/ich%40example.org/events" in c[1] for c in calls)
    seen = []
    nextcloud = httpx.MockTransport(lambda r: (seen.append((r.method, str(r.url), r.headers.get("if-none-match"))), httpx.Response(201))[1])
    assert kalender.add_event("caldav:1", event, "brainmanager-aufgabe-7", nextcloud) is True
    assert seen == [("PUT", "https://cloud.example.org/remote.php/dav/calendars/max/familie/brainmanager-aufgabe-7.ics", "*")]
    for bad in ("caldav:5", "google:Fremd:x", "outlook:1"):
        with pytest.raises(CalendarError):
            kalender.add_event(bad, event, "u", fake_google([]))


def test_put_event_updates_an_existing_one_and_remove_tolerates_missing():
    class Reply:
        def __init__(self, status): self.status_code = status

    account = google.GoogleCalendar(CONFIG, "Privat", fake_google([]))
    calls, answers = [], {"POST": 409, "PUT": 200, "DELETE": 204}
    account._call = lambda method, path, **kwargs: (calls.append((method, path, kwargs.get("json"))), Reply(answers[method]))[1]
    event = {"titel": "Augenarzt", "datum": "2026-12-17", "uhrzeit": "09:00", "notiz": ""}
    assert account.put_event("ich@example.org", event, "brainmanager-aufgabe-7") == "geaendert"
    assert calls[1][0] == "PUT" and calls[1][1].endswith("/events/brainmanageraufgabe7") and calls[1][2]["status"] == "confirmed"
    assert calls[1][2]["start"]["dateTime"].startswith("2026-12-17")
    answers["POST"] = 200
    assert account.put_event("ich@example.org", event, "brainmanager-aufgabe-8") == "neu"
    assert account.remove_event("ich@example.org", "brainmanager-aufgabe-7") is True
    answers["DELETE"] = 410
    assert account.remove_event("ich@example.org", "brainmanager-aufgabe-7") is False     # schon entfernt
    answers["DELETE"] = 403
    with pytest.raises(google.GoogleError):
        account.remove_event("ich@example.org", "brainmanager-aufgabe-7")
    answers["POST"], answers["PUT"] = 409, 403
    with pytest.raises(google.GoogleError):
        account.put_event("ich@example.org", event, "brainmanager-aufgabe-7")


def test_start_is_shown_in_local_time_whatever_the_calendar_uses(monkeypatch):
    monkeypatch.delenv("BM_TIMEZONE", raising=False)
    assert google._local("2026-12-03T09:30:00+01:00") == "2026-12-03T09:30"
    assert google._local("2026-12-03T08:30:00Z") == "2026-12-03T09:30"
    assert google._local("2026-12-03T03:30:00-05:00") == "2026-12-03T09:30"
    assert google._local("2026-12-03T09:30:00") == "2026-12-03T09:30"


def test_events_carry_end_description_state_and_series_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path)); monkeypatch.delenv("BM_TIMEZONE", raising=False)
    google.store_token("Privat", "r1")
    pages = [{"items": [{"id": "e1", "etag": '"1"', "summary": "Zahnarzt", "location": "Praxis", "description": "Karte mitnehmen",
                         "start": {"dateTime": "2026-12-03T09:30:00+01:00"}, "end": {"dateTime": "2026-12-03T10:15:00+01:00"}},
                        {"id": "e2", "etag": '"2"', "summary": "Urlaub", "start": {"date": "2026-12-15"}, "end": {"date": "2026-12-18"}},
                        {"id": "weg", "status": "cancelled", "start": {"date": "2026-12-16"}}], "nextPageToken": "seite2"},
             {"items": [{"id": "s1_20261207", "etag": '"3"', "summary": "Sport", "recurringEventId": "s1",
                         "start": {"dateTime": "2026-12-07T18:00:00Z"}, "end": {"dateTime": "2026-12-07T19:00:00Z"}}]}]
    asked = []

    def handler(request):
        if str(request.url) == google.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        asked.append(dict(request.url.params))
        return httpx.Response(200, json=pages[1] if request.url.params.get("pageToken") else pages[0])
    events = google.GoogleCalendar(CONFIG, "Privat", httpx.MockTransport(handler)).events("ich@example.org", datetime(2026, 12, 1), datetime(2026, 12, 31))
    assert [(e["uid"], e["beginn"], e["ende"], e["ganztaegig"], e["serie"], e["etag"]) for e in events] == [
        ("e1", "2026-12-03T09:30", "2026-12-03T10:15", False, False, '"1"'), ("e2", "2026-12-15", "2026-12-17", True, False, '"2"'),
        ("s1_20261207", "2026-12-07T19:00", "2026-12-07T20:00", False, True, '"3"')]
    assert events[0]["beschreibung"] == "Karte mitnehmen" and asked[1]["pageToken"] == "seite2" and asked[0]["singleEvents"] == "true"


def test_change_patches_the_event_only_if_unchanged(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path)); monkeypatch.delenv("BM_TIMEZONE", raising=False)
    google.store_token("Privat", "r1")
    seen, status = [], [200]

    def handler(request):
        if str(request.url) == google.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        seen.append((request.method, str(request.url), request.headers.get("If-Match"), json.loads(request.content)))
        return httpx.Response(status[0], json={"etag": '"9"'})
    cal = google.GoogleCalendar(CONFIG, "Privat", httpx.MockTransport(handler))
    change = {"titel": "Zahnarzt", "ganztaegig": False, "beginn": "2026-12-04T14:00", "ende": "2026-12-04T15:30", "ort": "Praxis Neu", "beschreibung": ""}
    assert cal.change_event("ich@example.org", "e1", '"1"', change) == '"9"'
    method, url, match, body = seen[0]
    assert method == "PATCH" and url.endswith("/calendars/ich%40example.org/events/e1") and match == '"1"'
    assert body["summary"] == "Zahnarzt" and body["location"] == "Praxis Neu" and body["start"] == {"dateTime": "2026-12-04T14:00:00", "timeZone": "Europe/Berlin", "date": None}
    cal.change_event("ich@example.org", "e2", "", {**change, "ganztaegig": True, "beginn": "2026-12-15", "ende": "2026-12-17"})
    assert seen[1][2] is None and seen[1][3]["start"]["date"] == "2026-12-15" and seen[1][3]["end"]["date"] == "2026-12-18"   # Google will den Tag danach
    for code, error in ((412, google.GoogleConflict), (404, google.GoogleConflict), (403, google.GoogleError)):
        status[0] = code
        with pytest.raises(error):
            cal.change_event("ich@example.org", "e1", '"1"', change)


def test_create_and_delete(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path)); monkeypatch.delenv("BM_TIMEZONE", raising=False)
    google.store_token("Privat", "r1")
    seen, status = [], [200]

    def handler(request):
        if str(request.url) == google.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        seen.append((request.method, str(request.url), request.headers.get("If-Match"), json.loads(request.content) if request.content else None))
        return httpx.Response(status[0], json={"id": "neu1", "etag": '"5"'})
    cal = google.GoogleCalendar(CONFIG, "Privat", httpx.MockTransport(handler))
    change = {"titel": "Zahnarzt", "ganztaegig": False, "beginn": "2026-12-04T14:00", "ende": "2026-12-04T15:30", "ort": "", "beschreibung": "", "wiederholung": "woechentlich", "bis": "2027-01-31"}
    assert cal.create_event("ich@example.org", change) == ("neu1", '"5"')
    method, url, _, body = seen[0]
    assert method == "POST" and url.endswith("/calendars/ich%40example.org/events") and body["recurrence"] == ["RRULE:FREQ=WEEKLY;UNTIL=20270131T225959Z"]
    assert body["start"]["dateTime"] == "2026-12-04T14:00:00" and body["start"]["timeZone"] == "Europe/Berlin"
    status[0] = 204
    cal.delete_event("ich@example.org", "neu1", '"5"')
    assert seen[1][:3] == ("DELETE", google.API + "/calendars/ich%40example.org/events/neu1", '"5"')
    status[0] = 412
    with pytest.raises(google.GoogleConflict):
        cal.delete_event("ich@example.org", "neu1", '"5"')
