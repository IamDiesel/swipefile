from datetime import date
from email.message import EmailMessage

from brainmanager.modules.mail import imap
from brainmanager.modules.mail.imap import (MailConfig, accounts_from_env, fetch_new,
                                            html_to_text, imap_date, parse_message)
from brainmanager.modules.mail.module import Plugin

CONFIG = MailConfig(host="imap.example.org", port=993, user="ich@example.org", password="x",
                    folder="INBOX", days=14, limit=2)


def mail(subject="Ihre Rechnung", sender="Stadtwerke <service@example.org>", body="Bitte zahlen.",
         html=None, **headers) -> bytes:
    message = EmailMessage()
    message["Subject"], message["From"] = subject, sender
    message["Date"] = "Mon, 30 Nov 2026 09:15:00 +0100"
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype="html")
    return message.as_bytes()


class FakeImap:
    def __init__(self, messages: dict[bytes, bytes]):
        self.messages, self.calls = messages, []

    def select(self, folder, readonly=False):
        self.calls.append(("select", folder, readonly))
        return "OK", [b"3"]

    def response(self, code):
        return code, [b"77"]

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b" ".join(self.messages)]
        return "OK", [(b"1 (UID %s BODY[] {10}" % args[0], self.messages[args[0]]), b")"]


def test_plain_mail_becomes_entry():
    entry = parse_message(mail(), "konto/INBOX/77/5")
    assert entry.module == "mail" and entry.kind == "mail" and entry.title == "Ihre Rechnung"
    assert entry.meta["absender"] == "Stadtwerke" and entry.meta["adresse"] == "service@example.org"
    assert entry.text == "Bitte zahlen." and entry.received.year == 2026
    assert entry.meta["massenmail"] == "nein"


def test_html_only_mail_is_reduced_to_text():
    message = EmailMessage()
    message["Subject"], message["From"] = "Hallo", "a@example.org"
    message.set_content("<html><head><style>p{}</style></head><body><p>Erste Zeile</p>"
                        "<script>boese()</script><p>Zweite&nbsp;Zeile</p></body></html>",
                        subtype="html")
    entry = parse_message(message.as_bytes(), "x")
    assert "Erste Zeile" in entry.text and "Zweite Zeile" in entry.text
    assert "boese" not in entry.text and "p{}" not in entry.text


def test_newsletter_is_marked_as_bulk():
    entry = parse_message(mail(List_Unsubscribe="<mailto:raus@example.org>"), "x")
    assert entry.meta["massenmail"] == "ja"


def test_missing_subject_and_broken_date_do_not_fail():
    message = EmailMessage()
    message["From"], message["Date"] = "a@example.org", "irgendwann"
    message.set_content("Text")
    entry = parse_message(message.as_bytes(), "x")
    assert entry.title == "(ohne Betreff)" and entry.received is None


def test_fetch_is_read_only_and_skips_known():
    client = FakeImap({b"5": mail("Eins"), b"6": mail("Zwei"), b"7": mail("Drei"), b"8": mail("Vier")})
    known = frozenset({"ich@example.org/INBOX/77/8"})
    entries = fetch_new(client, CONFIG, known, today=date(2026, 11, 30))
    assert [entry.title for entry in entries] == ["Zwei", "Drei"]          # neueste zwei, 8 bekannt
    assert entries[0].external_id == "ich@example.org/INBOX/77/6"
    assert client.calls[0] == ("select", "INBOX", True)                     # schreibgeschuetzt
    assert ("SEARCH", None, "SINCE", "16-Nov-2026") in client.calls
    fetches = [call for call in client.calls if call[0] == "FETCH"]
    assert all(call[2] == imap.FETCH and "PEEK" in call[2] for call in fetches) and len(fetches) == 2


def test_helpers():
    assert imap_date(date(2026, 3, 5)) == "05-Mar-2026"
    assert html_to_text("<div>a</div><br>b").split() == ["a", "b"]
    assert not MailConfig(host="", port=993, user="", password="", folder="INBOX", days=1,
                          limit=1).ready


def set_accounts(monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith("BM_MAIL"):
            monkeypatch.delenv(key)
    for key, value in {"BM_MAIL_HOST": "imap.gmx.net", "BM_MAIL_USER": "ich@gmx.de",
                       "BM_MAIL_PASSWORD": "a", "BM_MAIL_NAME": "GMX", "BM_MAIL_DAYS": "7",
                       "BM_MAIL_2_HOST": "imap.gmail.com", "BM_MAIL_2_USER": "eins@gmail.com",
                       "BM_MAIL_2_PASSWORD": "b", "BM_MAIL_2_LIMIT": "5",
                       "BM_MAIL_3_HOST": "imap.gmail.com", "BM_MAIL_3_USER": "zwei@gmail.com",
                       "BM_MAIL_4_HOST": "imap.example.org", "BM_MAIL_4_USER": "x@example.org",
                       "BM_MAIL_4_PASSWORD": "d"}.items():
        monkeypatch.setenv(key, value)


def test_several_mailboxes_from_env(monkeypatch):
    set_accounts(monkeypatch)
    accounts = accounts_from_env()
    assert [a.name for a in accounts] == ["GMX", "eins@gmail.com", "x@example.org"]   # Nr. 3 ohne Passwort
    assert [a.days for a in accounts] == [7, 7, 7] and [a.limit for a in accounts] == [30, 5, 30]
    assert accounts[1].host == "imap.gmail.com" and accounts[1].password == "b"


def test_one_failing_mailbox_does_not_stop_the_others(monkeypatch):
    set_accounts(monkeypatch)

    def fake_sync(config, known=frozenset()):
        if config.user == "eins@gmail.com":
            raise RuntimeError("AUTHENTICATIONFAILED")
        return [parse_message(mail("Von " + config.name), config.user + "/1", config.name)]

    monkeypatch.setattr(imap, "sync", fake_sync)
    plugin = Plugin.__new__(Plugin)
    entries = list(plugin.sync())
    assert [e.title for e in entries] == ["Von GMX", "Von x@example.org"]
    assert entries[0].meta["konto"] == "GMX"
    status = plugin.status()
    assert status["zustand"] == "bereit" and "eins@gmail.com: RuntimeError" in status["fehler"]
    assert status["konten"] == "GMX, eins@gmail.com, x@example.org"


class LoginServer:
    """Stellt einen IMAP-Server nach, der genau ein Passwort annimmt."""
    accepts, tried, how = "geheim1234abcd", [], []

    def __init__(self, host, port, timeout=None): pass

    def login(self, user, password):
        LoginServer.tried.append(password); LoginServer.how.append("login")
        if password != LoginServer.accepts:
            raise imap.imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Authentication failed.")

    def authenticate(self, mechanism, respond):
        password = respond(b"").decode("utf-8").split("\0")[2]
        LoginServer.tried.append(password); LoginServer.how.append(mechanism)
        if password != LoginServer.accepts:
            raise imap.imaplib.IMAP4.error("authentication failed")

    def select(self, folder, readonly=False): return "OK", [b"7"]
    def logout(self): pass
    def shutdown(self): pass


def fake_server(monkeypatch, accepts="geheim1234abcd"):
    LoginServer.accepts, LoginServer.tried, LoginServer.how = accepts, [], []
    monkeypatch.setattr(imap.imaplib, "IMAP4_SSL", LoginServer)
    return lambda password: imap.from_values({"host": "imap.gmx.net", "user": "ich@gmx.de", "password": password})


def test_pasted_password_with_spaces_or_line_break_still_logs_in(monkeypatch):
    config = fake_server(monkeypatch)
    assert "7 Mails" in imap.check(config("geheim1234abcd\n"))            # Zeilenumbruch vom Kopieren
    assert LoginServer.tried == ["geheim1234abcd\n", "geheim1234abcd"]
    LoginServer.tried.clear()
    assert "7 Mails" in imap.check(config("gehe im12 34ab cd"))            # in Gruppen angezeigt
    LoginServer.tried.clear()
    assert "7 Mails" in imap.check(config("geheim1234abcd")) and LoginServer.tried == ["geheim1234abcd"]


def test_rejected_login_says_what_the_server_said_and_what_usually_helps(monkeypatch):
    config = fake_server(monkeypatch)
    try:
        imap.check(config("falsch"))
    except RuntimeError as exc:
        text = str(exc)
    assert LoginServer.tried == ["falsch"]                                    # ohne Leerzeichen kein zweiter Versuch
    assert "[AUTHENTICATIONFAILED] Authentication failed." in text and "b'" not in text
    assert "POP3 und IMAP Zugriff erlauben" in text and "anwendungsspezifisches Passwort" in text
    other = imap.from_values({"host": "mail.example.org", "user": "ich", "password": "x"})
    assert "IMAP-Zugriff beim Anbieter" in imap.rejection_help(other, "") and "Antwort des Servers" not in imap.rejection_help(other, "")


def test_password_with_umlauts_is_sent_as_utf8(monkeypatch):
    config = fake_server(monkeypatch, accepts="Grüße§2026")
    assert "7 Mails" in imap.check(config("Grüße§2026")) and LoginServer.how == ["PLAIN"]


def test_rejected_mailbox_is_not_retried_automatically_until_changed(monkeypatch):
    from brainmanager.modules.mail.module import Plugin as Module
    from brainmanager.core import konten
    config = fake_server(monkeypatch)
    accounts = [config("falsch")]
    monkeypatch.setattr(imap, "all_accounts", lambda: accounts)
    monkeypatch.setattr(Module, "google_accounts", staticmethod(lambda: []))
    monkeypatch.setattr(imap, "fetch_new", lambda client, config, known: [])
    module = Module.__new__(Module); module.errors, module.rejected = {}, set()
    module.sync(); module.sync(); module.sync()
    assert LoginServer.tried == ["falsch"] and "pausiert" in module.errors["ich@gmx.de"]   # nur ein Versuch beim Anbieter
    accounts[0] = config("geheim1234abcd")                                 # Passwort geaendert: es geht von selbst weiter
    module.sync()
    assert module.errors == {} and LoginServer.tried[-1] == "geheim1234abcd"
    spec = konten.account_type("mail.imap", "Postfach", [konten.field("user", "Benutzer"), konten.field("password", "Passwort", "password")])
    assert konten.clean(spec, {"user": " ich@gmx.de ", "password": " abc def \n"}) == {"user": "ich@gmx.de", "password": "abc def"}


def test_lookback_fetches_in_batches_and_files_old_mail_without_card(monkeypatch):
    def dated(subject, day):
        message = EmailMessage()
        message["From"] = "Stadtwerke <service@stadtwerke.example>"; message["Subject"] = subject
        message["Date"] = f"{day} 10:00:00 +0100"; message.set_content("Ihre Abrechnung liegt bei.")
        return message.as_bytes()

    mails = {str(n).encode(): dated(f"Mail {n}", "Mon, 02 Mar 2026") for n in range(1, 201)}
    mails[b"201"] = dated("Neu", "Fri, 27 Nov 2026")
    config = imap.from_values({"host": "imap.gmx.net", "user": "ich@gmx.de", "password": "x", "tage": "730", "karten_tage": "14"})
    assert (config.days, config.card_days) == (730, 14)
    assert imap.from_values({"host": "h", "user": "u", "password": "x"}).days == 14          # ohne Angabe wie bisher
    client, known = FakeImap(mails), set()
    first = fetch_new(client, config, frozenset(known), today=date(2026, 12, 1))
    assert len(first) == imap.BACKLOG_BATCH and first[-1].title == "Neu"                    # die neuesten zuerst
    assert "nur_archiv" not in first[-1].meta and first[0].meta["nur_archiv"] == "ja"       # nur die frische bekommt eine Karte
    assert imap.progress["ich@gmx.de"] == {"gesamt": 201, "offen": 51}
    known |= {entry.external_id for entry in first}
    second = fetch_new(FakeImap(mails), config, frozenset(known), today=date(2026, 12, 1))
    assert len(second) == 51 and imap.progress["ich@gmx.de"]["offen"] == 0
    assert ("SEARCH", None, "SINCE", "01-Dec-2024") in client.calls


def test_old_mail_from_lookback_is_filed_without_asking_the_ai():
    from brainmanager.core import aufgaben

    class Conn:
        def __init__(self): self.sql = []
        def execute(self, sql, params=None):
            self.sql.append((sql, params))
            if "schlagwort_regel" in sql:   # keine gelernte Regel fuer diesen Absender
                return type("R", (), {"fetchone": lambda _: None})()
            return type("R", (), {"fetchone": lambda _: (self.title, "service@stadtwerke.example", self.meta, "Stadtwerke")})()
        def commit(self): pass

    def ai(*args, **kwargs):
        raise AssertionError("Für diese Mails darf die KI nicht gefragt werden")

    conn = Conn(); conn.title, conn.meta = "Abrechnung 2025", {"nur_archiv": "ja", "massenmail": "nein"}
    assert aufgaben.prepare_entry(conn, ai, 5, today=date(2026, 12, 1)) == "abgelegt"
    assert "Rückblick" in conn.sql[-1][1][2]
    # Routine: Eine Versandmitteilung wird ohne KI abgelegt und bekommt Art und Haendler als Schlagworte
    conn = Conn(); conn.title, conn.meta = "Ihre Bestellung wurde versendet", {}
    assert aufgaben.prepare_entry(conn, ai, 6, today=date(2026, 12, 1)) == "abgelegt"
    assert conn.sql[-1][1][2] == "Bestellung: abgelegt, ohne Karte." and conn.sql[-1][1][-2] == ["Bestellung", "Stadtwerke"] and conn.sql[-1][1][-1] == ""


class SenderImap(FakeImap):
    """Ein Postfach, in dem die Suche nach Absender filtert und mehrere Mails mit einer Abfrage kommen."""

    def __init__(self, messages, senders, uid_after=False):
        super().__init__(messages)
        self.senders, self.uid_after = senders, uid_after

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            wanted = args[args.index("FROM") + 1].strip('"')
            return "OK", [b" ".join(uid for uid, sender in self.senders.items() if sender == wanted)]
        out = []
        for uid in args[0].split(b","):
            if self.uid_after:   # manche Server nennen die UID erst nach dem Inhalt
                out += [(b"1 (BODY[]<0> {10}", self.messages[uid]), b" UID %s)" % uid]
            else:
                out += [(b"1 (UID %s RFC822.SIZE 10 BODY[]<0> {10}" % uid, self.messages[uid]), b")"]
        return "OK", out


def test_fetch_from_takes_only_wanted_senders_as_archive():
    from datetime import date
    messages = {b"3": mail(subject="Bestellt", sender="Amazon.de <bestellbestaetigung@amazon.de>", body="302-1111111-1111111"),
                b"5": mail(subject="Angebote", sender="Amazon.de <promotion5@amazon.de>"),
                b"8": mail(subject="Versendet", sender="Amazon.de <versandbestaetigung@amazon.de>"),
                b"9": mail(subject="Bestellt", sender="Amazon.de <bestellbestaetigung@amazon.de>")}
    senders = {b"3": "bestellbestaetigung@amazon.de", b"5": "promotion5@amazon.de", b"8": "versandbestaetigung@amazon.de",
               b"9": "bestellbestaetigung@amazon.de"}
    for uid_after in (False, True):
        client = SenderImap(messages, senders, uid_after)
        known = frozenset({"ich@example.org/INBOX/77/9"})
        entries = imap.fetch_from(client, CONFIG, ("bestellbestaetigung@amazon.de", "versandbestaetigung@amazon.de"),
                                  date(2026, 4, 24), date(2026, 12, 4), known)
        assert [e.external_id for e in entries] == ["ich@example.org/INBOX/77/3", "ich@example.org/INBOX/77/8"]
        assert all(e.meta["nur_archiv"] == "ja" for e in entries) and entries[0].text.startswith("302-1111111")
        searches = [c for c in client.calls if c[0] == "SEARCH"]
        assert searches[0][1:] == (None, "FROM", '"bestellbestaetigung@amazon.de"', "SINCE", "24-Apr-2026", "BEFORE", "04-Dec-2026")
        fetches = [c for c in client.calls if c[0] == "FETCH"]
        assert len(fetches) == 1 and fetches[0][1] == b"3,8" and "PEEK" in fetches[0][2]   # eine Abfrage, nur lesend
        assert ("select", "INBOX", True) in client.calls


def test_mail_module_fetch_from_reports_each_mailbox(monkeypatch):
    from datetime import date
    first = MailConfig(host="a", port=993, user="a@x", password="p", folder="INBOX", days=14, limit=5, name="A")
    second = MailConfig(host="b", port=993, user="b@x", password="p", folder="INBOX", days=14, limit=5, name="B")
    monkeypatch.setattr(imap, "all_accounts", lambda: [first, second])
    monkeypatch.setattr(Plugin, "google_accounts", staticmethod(lambda: []))

    def fake(config, senders, since, before, known, limit):
        if config.name == "B":
            raise OSError("weg")
        return [parse_message(mail(), "a@x/INBOX/1/1")]
    monkeypatch.setattr(imap, "sync_from", fake)
    entries, errors = Plugin.__new__(Plugin).fetch_from(("x@amazon.de",), date(2026, 5, 1), date(2026, 12, 4))
    assert len(entries) == 1 and list(errors) == ["B"] and "weg" in errors["B"]
