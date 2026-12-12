import base64
from email.message import EmailMessage
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from brainmanager.core.modules import load_modules
from brainmanager.modules.kalender import google, kalender
from brainmanager.modules.mail import gmail

CONFIG = google.GoogleConfig(client_id="cid", client_secret="geheim",
                             redirect="http://localhost:8020/api/google/callback")
MAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith(("BM_MAIL", "BM_CALDAV", "BM_GOOGLE")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path / "google"))
    monkeypatch.setenv("BM_KONTEN_DATEI", str(tmp_path / "konten.json"))
    monkeypatch.setenv("BM_GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("BM_GOOGLE_CLIENT_SECRET", "geheim")
    monkeypatch.setenv("BM_MAIL_LIMIT", "2")
    google._states.clear()
    kalender.reset_cache()


def raw_mail(subject: str) -> str:
    message = EmailMessage()
    message["Subject"], message["From"] = subject, "Google Play <noreply@example.org>"
    message["Date"] = "Mon, 30 Nov 2026 09:15:00 +0100"
    message.set_content("YouTube Premium 12,99 EUR monatlich")
    return base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")


def fake_gmail(calls, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        url = str(request.url)
        if url == google.TOKEN_URL:
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                return httpx.Response(200, json={"refresh_token": "r", "scope": MAIL_SCOPE})
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        if url.startswith(gmail.API + "/messages?"):
            return httpx.Response(status, json={"messages": [{"id": "m3"}, {"id": "m2"}, {"id": "m1"}]})
        if url.startswith(gmail.API + "/profile"):
            return httpx.Response(status, json={"messagesTotal": 1234})
        return httpx.Response(200, json={"raw": raw_mail("Beleg " + url.split("/messages/")[1][:2])})
    return httpx.MockTransport(handler)


def test_services_follow_what_google_granted():
    google.store_token("Beides", "r", " ".join(google.SERVICE_SCOPES["kalender"]) + " " + MAIL_SCOPE)
    google.store_token("NurMail", "r", MAIL_SCOPE)
    google.store_token("Alt", "r")                                  # vor der Mail-Erweiterung verbunden
    assert google.services("Beides") == ["kalender", "mail"] and google.services("NurMail") == ["mail"]
    assert google.services("Alt") == ["kalender"] and google.services("Fremd") == []
    assert google.accounts_for("mail") == ["Beides", "NurMail"]
    assert google.accounts_for("kalender") == ["Alt", "Beides"]


def test_login_asks_only_for_chosen_services_and_stores_granted_scope():
    only_mail = parse_qs(urlparse(google.start_login(CONFIG, "P", now=1.0, wanted=["mail"])).query)
    assert only_mail["scope"] == [MAIL_SCOPE]
    both = parse_qs(urlparse(google.start_login(CONFIG, "P", now=1.0, wanted=["mail", "kalender", "unsinn"])).query)
    assert "calendar.events" in both["scope"][0] and "gmail.readonly" in both["scope"][0]
    assert "gmail" not in parse_qs(urlparse(google.start_login(CONFIG, "P", now=1.0)).query)["scope"][0]
    label = google.finish_login(CONFIG, "c", only_mail["state"][0], fake_gmail([]), now=2.0)
    assert google.services(label) == ["mail"]                       # was Google bestaetigt hat, nicht was gewuenscht war


def test_fetch_reads_only_and_skips_known():
    google.store_token("Privat", "r", MAIL_SCOPE)
    calls = []
    entries = gmail.fetch_new("Privat", frozenset({"gmail/Privat/m3"}), fake_gmail(calls))
    assert [e.title for e in entries] == ["Beleg m2", "Beleg m1"]
    assert entries[0].external_id == "gmail/Privat/m2" and entries[0].meta["konto"] == "Privat"
    assert entries[0].meta["absender"] == "Google Play" and "12,99" in entries[0].text
    assert all(method in ("GET", "POST") and (method == "GET" or url == google.TOKEN_URL) for method, url in calls)
    listing = next(url for _, url in calls if "/messages?" in url)
    assert "newer_than%3A14d" in listing and "in%3Ainbox" in listing
    assert gmail.check("Privat", fake_gmail([])) == "Gmail-Zugriff in Ordnung (1234 Mails im Konto)."


def test_disabled_api_gives_a_helpful_error():
    google.store_token("Privat", "r", MAIL_SCOPE)
    with pytest.raises(google.GoogleError, match="Gmail API"):
        gmail.fetch_new("Privat", frozenset(), fake_gmail([], status=403))


def test_mail_module_combines_imap_and_google_and_calendar_ignores_mail_only(monkeypatch):
    google.store_token("NurMail", "r", MAIL_SCOPE)
    google.store_token("Kalender", "r")
    module = load_modules()["mail"]
    assert module.google_accounts() == ["NurMail"] and module.status()["konten"] == "NurMail (Google)"
    monkeypatch.setattr(gmail, "fetch_new", lambda label, known=frozenset(): (_ for _ in ()).throw(google.GoogleError("weg")))
    assert list(module.sync()) == [] and "NurMail (Google)" in module.status()["fehler"]
    connected = {c["name"]: c["info"] for c in load_modules()["kalender"].connected("kalender.google")}
    assert connected == {"Kalender": "Kalender", "NurMail": "Mail lesen"}
    seen = []
    monkeypatch.setattr(kalender, "_google", lambda label, transport=None: seen.append(label) or (_ for _ in ()).throw(google.GoogleError("x")))
    kalender.calendars(fresh=True)
    assert seen == ["Kalender"]                                     # das reine Mail-Konto wird nicht nach Kalendern gefragt
