import os
import json

import pytest

from brainmanager.core import konten
from brainmanager.core.modules import load_modules
from brainmanager.modules.kalender import google, kalender
from brainmanager.modules.mail import imap


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(__import__("os").environ):
        if key.startswith(("BM_MAIL", "BM_CALDAV", "BM_GOOGLE")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BM_KONTEN_DATEI", str(tmp_path / "geheim" / "konten.json"))
    monkeypatch.setenv("BM_GOOGLE_TOKEN_DIR", str(tmp_path / "google"))
    kalender.reset_cache()


def specs():
    return {spec["typ"]: spec for module in load_modules().values()
            for spec in module.account_types()}


MAIL = {"name": "GMX", "host": "imap.gmx.net", "user": "ich@example.org", "password": "geheim1"}


def test_modules_bring_their_own_account_types():
    found = specs()
    assert set(found) == {"mail.imap", "kalender.caldav", "kalender.google", "splitwise.api"}
    assert found["kalender.google"]["einmalig"] and found["kalender.google"]["anmeldung"]["start"]
    assert not found["kalender.google"]["pruefbar"] and found["mail.imap"]["pruefbar"]
    assert [v["name"].split()[0] for v in found["mail.imap"]["vorlagen"]][:2] == ["GMX", "Gmail"]
    assert [o["wert"] for o in found["kalender.google"]["anmeldung"]["optionen"]] == ["kalender", "mail", "senden"]
    assert [o["an"] for o in found["kalender.google"]["anmeldung"]["optionen"]] == [True, True, False]   # Senden ist nie vorausgewaehlt


def test_save_applies_defaults_and_public_view_hides_secrets():
    spec = specs()["mail.imap"]
    entry = konten.save(spec, MAIL)
    assert entry["werte"]["port"] == "993" and entry["werte"]["folder"] == "INBOX"
    shown = konten.public(entry, spec)
    assert shown["name"] == "GMX" and shown["gesetzt"] == ["password"]
    assert "password" not in shown["werte"] and "geheim1" not in json.dumps(shown)
    if os.name != "nt":   # Windows kennt diese Dateirechte nicht; der Dienst laeuft im Linux-Container
        assert (konten.store_file().stat().st_mode & 0o077) == 0      # nur fuer den Besitzer lesbar


def test_update_keeps_password_when_left_empty():
    spec = specs()["mail.imap"]
    entry = konten.save(spec, MAIL)
    changed = konten.save(spec, {**MAIL, "name": "GMX neu", "password": ""}, entry["id"])
    assert changed["werte"]["name"] == "GMX neu" and changed["werte"]["password"] == "geheim1"
    replaced = konten.save(spec, {**MAIL, "password": "neu2"}, entry["id"])
    assert replaced["werte"]["password"] == "neu2" and len(konten.accounts()) == 1
    with pytest.raises(LookupError):
        konten.save(spec, MAIL, "gibtsnicht")


def test_validation():
    found = specs()
    with pytest.raises(konten.AccountError, match="IMAP-Server"):
        konten.save(found["mail.imap"], {**MAIL, "host": " "})
    with pytest.raises(konten.AccountError, match="App-Passwort"):
        konten.save(found["mail.imap"], {**MAIL, "password": ""})
    with pytest.raises(konten.AccountError, match="Zahl"):
        konten.save(found["mail.imap"], {**MAIL, "port": "abc"})
    with pytest.raises(konten.AccountError, match="https"):
        konten.save(found["kalender.caldav"], {"url": "http://cloud.example.org/x/", "user": "u", "password": "p"})
    assert konten.accounts() == []


def test_single_type_and_delete():
    spec = specs()["kalender.google"]
    entry = konten.save(spec, {"client_id": "cid", "client_secret": "s"})
    with pytest.raises(konten.AccountError, match="gibt es schon"):
        konten.save(spec, {"client_id": "x", "client_secret": "y"})
    assert google.GoogleConfig.from_env().client_id == "cid" and google.GoogleConfig.from_env().ready
    konten.delete(entry["id"])
    assert not google.GoogleConfig.from_env().ready
    with pytest.raises(LookupError):
        konten.delete(entry["id"])


def test_mail_uses_stored_and_env_accounts_without_duplicates(monkeypatch):
    konten.save(specs()["mail.imap"], MAIL)
    for key, value in {"BM_MAIL_HOST": "imap.gmx.net", "BM_MAIL_USER": "ich@example.org",
                       "BM_MAIL_PASSWORD": "alt", "BM_MAIL_2_HOST": "imap.gmail.com",
                       "BM_MAIL_2_USER": "zwei@example.org", "BM_MAIL_2_PASSWORD": "b"}.items():
        monkeypatch.setenv(key, value)
    accounts = imap.all_accounts()
    assert [(a.name, a.password) for a in accounts] == [("GMX", "geheim1"), ("zwei@example.org", "b")]
    module = load_modules()["mail"]
    assert module.status()["konten"] == "GMX, zwei@example.org"
    assert [f["name"] for f in module.fixed_accounts()] == ["ich@example.org", "zwei@example.org"]


def test_calendar_from_store_gets_its_own_id(monkeypatch):
    entry = konten.save(specs()["kalender.caldav"], {
        "url": "https://cloud.example.org/remote.php/dav/calendars/max/familie/", "user": "max",
        "password": "p"})
    monkeypatch.setenv("BM_CALDAV_URL", "https://dav.example.org/cal/")
    monkeypatch.setenv("BM_CALDAV_USER", "ich")
    monkeypatch.setenv("BM_CALDAV_PASSWORD", "y")
    configs = kalender.caldav_configs()
    assert [key for key, _ in configs] == [f"caldav:k{entry['id']}", "caldav:1"]
    assert configs[0][1].name == "familie" and configs[0][1].password == "p"
    assert [f["name"] for f in load_modules()["kalender"].fixed_accounts()] == ["cal"]


def test_account_test_reports_provider_errors(monkeypatch):
    def refuse(config):
        raise imap.imaplib.IMAP4.error("[AUTHENTICATIONFAILED]")
    monkeypatch.setattr(imap, "open_mailbox", refuse)
    with pytest.raises(RuntimeError, match="Anmeldung abgelehnt"):
        load_modules()["mail"].test_account("mail.imap", MAIL)


# ---- Verschluesselte Ablage ---------------------------------------------------------------

KEY = "ein-langer-zufallsschluessel-0123456789"


def test_without_a_key_the_file_stays_readable_text(monkeypatch):
    monkeypatch.delenv("BM_KONTEN_SCHLUESSEL", raising=False)
    konten.save(specs()["mail.imap"], MAIL)
    assert "geheim1" in konten.store_file().read_text(encoding="utf-8")
    assert konten.protection()["verschluesselt"] is False and konten.protection()["schluessel"] is False


def test_with_a_key_the_password_is_not_in_the_file(monkeypatch):
    pytest.importorskip("cryptography")   # die Verschluesselung ist optional; ohne die Bibliothek bleibt die Datei offen
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", KEY)
    entry = konten.save(specs()["mail.imap"], MAIL)
    raw = konten.store_file().read_bytes()
    assert raw.startswith(konten.MARK) and b"geheim1" not in raw and b"imap.gmx.net" not in raw
    assert konten.get(entry["id"])["werte"]["password"] == "geheim1"
    assert konten.protection() == {"verschluesselt": True, "datei": True, "schluessel": True, "schluessel_zu_kurz": False,
                                   "bibliothek": True, "gesperrt": False}


def test_an_open_file_is_encrypted_once_a_key_exists(monkeypatch):
    pytest.importorskip("cryptography")   # die Verschluesselung ist optional; ohne die Bibliothek bleibt die Datei offen
    monkeypatch.delenv("BM_KONTEN_SCHLUESSEL", raising=False)
    entry = konten.save(specs()["mail.imap"], MAIL)
    assert konten.secure() is False   # ohne Schluessel bleibt alles, wie es ist
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", KEY)
    assert konten.secure() is True and konten.secure() is False
    assert b"geheim1" not in konten.store_file().read_bytes()
    assert konten.get(entry["id"])["werte"]["password"] == "geheim1"


def test_a_missing_or_wrong_key_never_overwrites_the_file(monkeypatch):
    pytest.importorskip("cryptography")   # die Verschluesselung ist optional; ohne die Bibliothek bleibt die Datei offen
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", KEY)
    konten.save(specs()["mail.imap"], MAIL)
    before = konten.store_file().read_bytes()
    for wrong in ("", "ein-ganz-anderer-schluessel-9876543210"):
        monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", wrong)
        assert konten.accounts() == [] and konten.protection()["gesperrt"] is True
        with pytest.raises(konten.AccountError, match="verschlüsselt"):
            konten.save(specs()["mail.imap"], {**MAIL, "name": "Zweites"})
        assert konten.secure() is False
        assert konten.store_file().read_bytes() == before
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", KEY)
    assert [e["werte"]["name"] for e in konten.accounts()] == ["GMX"]


def test_a_short_key_is_not_used(monkeypatch):
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", "kurz")
    konten.save(specs()["mail.imap"], MAIL)
    assert "geheim1" in konten.store_file().read_text(encoding="utf-8")
    assert konten.protection()["schluessel_zu_kurz"] is True


def test_a_key_without_the_library_leaves_the_file_as_it_was(monkeypatch):
    monkeypatch.setenv("BM_KONTEN_SCHLUESSEL", KEY)
    monkeypatch.setattr(konten, "_cipher", lambda: None)
    monkeypatch.setattr(konten, "_library", lambda: False)
    entry = konten.save(specs()["mail.imap"], MAIL)
    assert konten.get(entry["id"])["werte"]["password"] == "geheim1" and konten.secure() is False
    state = konten.protection()
    assert state["schluessel"] is True and state["bibliothek"] is False and state["verschluesselt"] is False
