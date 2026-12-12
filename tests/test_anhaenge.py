"""Mail-Anhaenge: aus der Mail lesen, sicher ausliefern, an Paperless vermerken."""

import io
from datetime import date, datetime
from email.message import EmailMessage

from brainmanager.core import anhaenge, archiv
from brainmanager.core.models import Attachment, Retry
from brainmanager.modules.mail import imap
from brainmanager.modules.mail.imap import MailConfig, attachments_of, fetch_new, parse_message
from brainmanager.modules.mail.module import Plugin

CONFIG = MailConfig(host="imap.example.org", port=993, user="ich@example.org", password="x",
                    folder="INBOX", days=14, limit=5)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def pdf(text: str = "Rechnung 4711, Betrag 120,00 EUR") -> bytes:
    """Ein kleinstes PDF mit einer Textzeile, wie es pypdf lesen kann."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (number, body))
    start = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    return out.getvalue()


def mail(files=(), subject="Ihre Rechnung", **headers) -> bytes:
    message = EmailMessage()
    message["Subject"], message["From"] = subject, "Stadtwerke <service@example.org>"
    message["Date"] = "Mon, 30 Nov 2026 09:15:00 +0100"
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    message.set_content("Anbei Ihre Rechnung.")
    for name, kind, data in files:
        main, _, sub = kind.partition("/")
        message.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return message.as_bytes()


def test_attachments_are_read_from_a_full_mail():
    raw = mail([("Rechnung.pdf", "application/pdf", pdf()), ("logo.png", "image/png", PNG),
                ("smime.p7s", "application/pkcs7-signature", b"sig")])
    entry = parse_message(raw, "x", files=True)
    assert [a.name for a in entry.attachments] == ["Rechnung.pdf"]          # Logo und Signatur bleiben draussen
    assert entry.attachments[0].data.startswith(b"%PDF-")
    assert "Rechnung.pdf" in entry.meta["anhaenge"] and "anhaenge_stand" not in entry.meta


def test_without_files_only_names_are_kept_and_newsletters_never_carry_files():
    raw = mail([("Rechnung.pdf", "application/pdf", pdf())])
    assert parse_message(raw, "x").attachments == []
    bulk = parse_message(mail([("Angebot.pdf", "application/pdf", pdf())], List_Id="<news.example.org>"), "x", files=True)
    assert bulk.attachments == [] and bulk.meta["massenmail"] == "ja"


def test_mail_with_only_a_logo_is_marked_so_it_is_not_fetched_again():
    entry = parse_message(mail([("logo.png", "image/png", PNG)]), "x", files=True)
    assert entry.attachments == [] and entry.meta["anhaenge_stand"] == "keine"


class FakeImap:
    """Antwortet wie ein Server: erst der Anfang der Mail mit ihrer Groesse, auf Wunsch die ganze."""

    def __init__(self, messages: dict[bytes, bytes], cut: int = 400000):
        self.messages, self.cut, self.calls = messages, cut, []

    def select(self, folder, readonly=False):
        self.calls.append(("select", folder, readonly))
        return "OK", [b"3"]

    def response(self, code):
        return code, [b"77"]

    def logout(self):
        pass

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if command == "SEARCH":
            return "OK", [b" ".join(self.messages)]
        raw = self.messages.get(args[0])
        if raw is None:
            return "OK", [None]
        head = b"1 (UID %s RFC822.SIZE %d BODY[] {%d}" % (args[0], len(raw), len(raw))
        if args[1] == "(RFC822.SIZE)":
            return "OK", [b"1 (UID %s RFC822.SIZE %d)" % (args[0], len(raw))]   # ohne Inhalt: eine Zeile, kein Paar
        return "OK", [(head, raw if args[1] == imap.FETCH_FULL else raw[:self.cut]), b")"]


def test_fetch_gets_the_whole_mail_only_when_it_has_attachments():
    client = FakeImap({b"5": mail(), b"6": mail([("Rechnung.pdf", "application/pdf", pdf())]),
                       b"7": mail([("Angebot.pdf", "application/pdf", pdf())], List_Id="<n.example.org>")})
    entries = fetch_new(client, CONFIG, today=date(2026, 11, 30))
    assert [len(entry.attachments) for entry in entries] == [0, 1, 0]
    full = [call for call in client.calls if call[0] == "FETCH" and call[2] == imap.FETCH_FULL]
    assert [call[1] for call in full] == [b"6"]                             # nur die Mail mit Anhang, kein Newsletter
    assert all("PEEK" in call[2] for call in client.calls if call[0] == "FETCH")   # nie als gelesen markieren


def test_truncated_mail_is_fetched_whole_and_old_mails_are_left_alone():
    big = mail([("Rechnung.pdf", "application/pdf", pdf())])
    client = FakeImap({b"5": big}, cut=300)          # der Anfang reicht nicht bis zum Anhang
    entry = fetch_new(client, CONFIG, today=date(2026, 11, 30))[0]
    assert [a.name for a in entry.attachments] == ["Rechnung.pdf"] and "Rechnung.pdf" in entry.meta["anhaenge"]
    old = MailConfig(host="h", port=993, user="ich@example.org", password="x", folder="INBOX", days=400,
                     limit=5, card_days=14)
    client = FakeImap({b"5": big})
    entry = fetch_new(client, old, today=date(2027, 6, 1))[0]
    assert entry.meta["nur_archiv"] == "ja" and entry.attachments == []     # Rueckblick bleibt zuegig
    assert not [call for call in client.calls if call[0] == "FETCH" and call[2] == imap.FETCH_FULL]


def test_too_large_mail_is_not_fetched(monkeypatch):
    monkeypatch.setattr(imap, "FULL_LIMIT", 100)
    client = FakeImap({b"5": mail([("Rechnung.pdf", "application/pdf", pdf())])})
    entry = fetch_new(client, CONFIG, today=date(2026, 11, 30))[0]
    assert entry.attachments == [] and entry.meta["anhaenge_stand"] == "zu gross"


def test_too_large_mail_is_not_fetched_later_either(monkeypatch):
    monkeypatch.setattr(imap, "FULL_LIMIT", 100)
    client = FakeImap({b"6": mail([("Rechnung.pdf", "application/pdf", pdf())])})
    monkeypatch.setattr(imap, "open_mailbox", lambda config: client)
    out = imap.fetch_files(CONFIG, ["ich@example.org/INBOX/77/6"])
    assert "zu groß" in out["ich@example.org/INBOX/77/6"]
    assert not [call for call in client.calls if call[0] == "FETCH" and call[2] == imap.FETCH_FULL]


def test_files_are_fetched_later_with_one_login(monkeypatch):
    client = FakeImap({b"6": mail([("Rechnung.pdf", "application/pdf", pdf())])})
    logins = []
    monkeypatch.setattr(imap, "open_mailbox", lambda config: logins.append(config.user) or client)
    out = imap.fetch_files(CONFIG, ["ich@example.org/INBOX/77/6", "ich@example.org/INBOX/77/9",
                                    "ich@example.org/INBOX/12/6", "wer@anders/INBOX/77/6"])
    assert [a.name for a in out["ich@example.org/INBOX/77/6"]] == ["Rechnung.pdf"]
    assert "nicht mehr im Postfach" in out["ich@example.org/INBOX/77/9"]
    assert "neu aufgebaut" in out["ich@example.org/INBOX/12/6"]             # UIDVALIDITY hat sich geaendert
    assert "nicht zu diesem Postfach" in out["wer@anders/INBOX/77/6"]
    assert logins == ["ich@example.org"] and client.calls[0] == ("select", "INBOX", True)


def test_plugin_routes_each_mail_to_its_mailbox(monkeypatch):
    monkeypatch.setattr(imap, "all_accounts", lambda: [CONFIG])
    monkeypatch.setattr(Plugin, "google_accounts", staticmethod(lambda: []))
    monkeypatch.setattr(imap, "fetch_files", lambda config, ids: {i: [Attachment(name="a.pdf", data=b"%PDF-")] for i in ids})
    plugin = Plugin.__new__(Plugin)
    plugin.rejected = set()
    out = plugin.files_for(["ich@example.org/INBOX/77/6", "weg@example.org/INBOX/1/2", "gmail/Privat/abc"])
    assert out["ich@example.org/INBOX/77/6"][0].name == "a.pdf"
    assert isinstance(out["weg@example.org/INBOX/1/2"], Retry)             # Postfach fehlt: spaeter noch einmal
    assert isinstance(out["gmail/Privat/abc"], Retry)


def test_only_pdfs_and_images_are_shown_in_the_browser():
    assert anhaenge.shown_type(pdf()) == "application/pdf" and anhaenge.shown_type(PNG) == "image/png"
    assert anhaenge.shown_type(b"\xff\xd8\xff\xe0JFIF") == "image/jpeg"
    assert anhaenge.shown_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    # eine HTML- oder SVG-Datei wird nie angezeigt, egal was die Mail als Typ behauptet
    assert anhaenge.shown_type(b"<html><script>alert(1)</script>") == ""
    assert anhaenge.shown_type(b"<svg xmlns='http://www.w3.org/2000/svg' onload='x()'>") == ""
    assert anhaenge.shown_type(b"") == ""


def test_names_are_cleaned_and_paths_cannot_escape():
    assert anhaenge.clean_name("../../etc/passwd") == "etc passwd"
    assert anhaenge.clean_name("Rechnung", pdf=True) == "Rechnung.pdf"
    assert anhaenge.clean_name("a\r\nb.pdf") == "a b.pdf" and anhaenge.clean_name("") == "anhang"
    for bad in ("", "../x", "abc", "g" * 64):
        try:
            anhaenge.path_of(bad)
            raise AssertionError("ungültige Prüfsumme angenommen")
        except ValueError:
            pass
    assert anhaenge.path_of("ab" + "0" * 62).name == "ab" + "0" * 62


def test_pdf_text_is_read_and_broken_files_do_not_fail():
    assert "120,00 EUR" in anhaenge.pdf_text(pdf())
    assert anhaenge.pdf_text(b"%PDF-1.4 kaputt") == "" and anhaenge.pdf_text(b"") == ""
    assert anhaenge.is_pdf(pdf()) and not anhaenge.is_pdf(PNG)


def test_note_names_the_mail():
    item = {"name": "Rechnung.pdf", "betreff": "Ihre Rechnung", "absender": "Stadtwerke",
            "adresse": "service@example.org", "empfangen": datetime(2026, 11, 30, 9, 15), "konto": "GMX"}
    note = anhaenge.note_text(item)
    assert "„Rechnung.pdf“" in note and "„Ihre Rechnung“" in note and "Stadtwerke <service@example.org>" in note
    assert "30.11.2026" in note and "Postfach: GMX" in note
    assert anhaenge.source_label(item) == "Mail: Ihre Rechnung (Stadtwerke, 30.11.2026)"
    assert "unbekannt" in anhaenge.note_text({"name": "a.pdf"})


def test_search_knows_the_names_and_reads_text_only_when_it_stays_with_the_mail():
    when = datetime(2026, 11, 30, 9, 15)
    files = [("Rechnung.pdf", "Betrag 120,00 EUR", "uebergeben"), ("Notiz.pdf", "Zählerstand 4711", "keine")]
    chunks = archiv.mail_chunks("Ihre Rechnung", "Stadtwerke", when, "Anbei.", files)
    assert "Anhänge: Rechnung.pdf, Notiz.pdf" in chunks[0]
    assert any("Zählerstand 4711" in chunk for chunk in chunks)             # bleibt bei der Mail: durchsuchbar
    assert not any("120,00 EUR" in chunk for chunk in chunks)               # liegt in Paperless: dort durchsuchbar
    assert archiv.mail_chunks("Betreff", "X", None, "Text") == ["E-Mail von X. Betreff: Betreff", "Text"]


def test_can_fetch_only_when_nothing_is_stored_and_nothing_was_decided():
    assert anhaenge.can_fetch({"anhaenge": "a.pdf"}, 0)
    assert not anhaenge.can_fetch({"anhaenge": "a.pdf"}, 1)
    assert not anhaenge.can_fetch({"anhaenge": "a.pdf", "anhaenge_stand": "keine"}, 0)
    assert not anhaenge.can_fetch({"anhaenge": "a.pdf", "massenmail": "ja"}, 0)
    assert not anhaenge.can_fetch({}, 0)
