import base64
import email
import json

import httpx
import pytest

from brainmanager.core import einstellungen, konten
from brainmanager.core.modules import load_modules
from brainmanager.modules.kalender import google
from brainmanager.modules.mail import senden


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith(("BM_MAIL", "BM_CALDAV", "BM_GOOGLE")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BM_KONTEN_DATEI", str(tmp_path / "konten.json"))
    monkeypatch.setenv("BM_EINSTELLUNGEN_DATEI", str(tmp_path / "einstellungen.json"))
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path / "google"))
    monkeypatch.setenv("BM_GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("BM_GOOGLE_CLIENT_SECRET", "s")


def mail_spec():
    return load_modules()["mail"].account_types()[0]


def add_account(**extra):
    return konten.save(mail_spec(), {"name": "GMX", "host": "imap.gmx.net", "user": "ich@example.org",
                                     "password": "geheim", **extra})


class FakeSmtp:
    def __init__(self, log):
        self.log = log

    def __call__(self, host, port):
        self.log.append(("connect", host, port))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.log.append(("quit",))

    def starttls(self, context=None):
        self.log.append(("starttls",))

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, message):
        self.log.append(("send", message))


def test_sending_is_off_by_default_and_setting_is_declared():
    add_account(smtp_host="mail.gmx.net")
    settings = load_modules()["mail"].settings()
    assert settings[0]["schluessel"] == senden.SETTING and settings[0]["standard"] is False
    assert not senden.enabled() and senden.senders() == []
    log = []
    with pytest.raises(senden.SendError, match="nicht freigegeben"):
        senden.send("imap:x", "a@example.org", "Betreff", "Text", smtp_factory=FakeSmtp(log))
    assert log == []


def test_only_accounts_with_smtp_server_can_send():
    without = add_account()
    with_smtp = konten.save(mail_spec(), {"name": "Zweit", "host": "imap.example.org", "user": "zwei@example.org",
                                          "password": "p", "smtp_host": "smtp.example.org", "smtp_port": "465"})
    einstellungen.put(senden.SETTING, True)
    assert [s["id"] for s in senden.senders()] == [f"imap:{with_smtp['id']}"]
    with pytest.raises(senden.SendError, match="kann nicht senden"):
        senden.send(f"imap:{without['id']}", "a@example.org", "B", "T", smtp_factory=FakeSmtp([]))
    einstellungen.put(senden.SETTING, False)
    assert senden.senders() == []


@pytest.mark.parametrize("to, subject, text, reason", [
    ("kein-at", "B", "T", "Empfängeradresse"),
    ("a@example.org, b@example.org", "B", "T", "Empfängeradresse"),
    ("a@example.org", "B\nBcc: x@example.org", "T", "Betreff"),
    ("a@example.org", "", "T", "Betreff"),
    ("a@example.org", "B", "  ", "leer"),
    ("a@example.org", "B", "Mit freundlichen Grüßen\n[Name]", "Platzhalter"),
])
def test_unfinished_or_suspicious_mails_are_refused(to, subject, text, reason):
    account = add_account(smtp_host="mail.gmx.net")
    einstellungen.put(senden.SETTING, True)
    log = []
    with pytest.raises(senden.SendError, match=reason):
        senden.send(f"imap:{account['id']}", to, subject, text, smtp_factory=FakeSmtp(log))
    assert log == []


def test_smtp_send_is_encrypted_and_threads_replies():
    account = add_account(smtp_host="mail.gmx.net", absender="max@example.org")
    einstellungen.put(senden.SETTING, True)
    log = []
    name = senden.send(f"imap:{account['id']}", "praxis@example.org", "Re: Termin", "Ich komme.\nMax",
                       "<abc@example.org>", smtp_factory=FakeSmtp(log))
    assert name == "GMX (max@example.org)"
    assert [step[0] for step in log] == ["connect", "starttls", "login", "send", "quit"]
    assert log[0] == ("connect", "mail.gmx.net", 587) and log[2] == ("login", "ich@example.org", "geheim")
    message = log[3][1]
    assert message["From"] == "max@example.org" and message["To"] == "praxis@example.org"
    assert message["In-Reply-To"] == "<abc@example.org>" and "Ich komme." in message.get_content()


def test_google_account_needs_send_permission_and_posts_raw_mail():
    google.store_token("Lesen", "r", "https://www.googleapis.com/auth/gmail.readonly")
    google.store_token("Privat", "r", "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send")
    einstellungen.put(senden.SETTING, True)
    assert [s["id"] for s in senden.senders()] == ["google:Privat"]
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == google.TOKEN_URL:
            return httpx.Response(200, json={"access_token": "zugang", "expires_in": 3600})
        calls.append((request.method, str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"id": "1"})

    assert senden.send("google:Privat", "a@example.org", "Kündigung", "Hiermit kündige ich.\nMax",
                       transport=httpx.MockTransport(handler)) == "Privat (Google)"
    method, url, body = calls[0]
    assert method == "POST" and url.endswith("/users/me/messages/send")
    sent = email.message_from_bytes(base64.urlsafe_b64decode(body["raw"]), policy=email.policy.default)
    assert sent["To"] == "a@example.org" and sent["Subject"] == "Kündigung" and sent["From"] is None
    with pytest.raises(senden.SendError, match="kann nicht senden"):
        senden.send("google:Lesen", "a@example.org", "B", "T", transport=httpx.MockTransport(handler))
