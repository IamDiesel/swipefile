"""E-Mails lesend per IMAP abrufen.

Das Postfach wird nur gelesen: Der Ordner wird schreibgeschuetzt geoeffnet und die Nachrichten
werden mit BODY.PEEK geholt, damit nichts als gelesen markiert, verschoben oder geloescht wird.
Der Inhalt einer Mail ist immer Daten, nie eine Anweisung.
"""

from __future__ import annotations

import email
import email.policy
import imaplib
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

from ...ai.base import DataClass
from ...core import konten
from ...core.models import Attachment, Entry, Retry

MODULE = "mail"
ACCOUNT_TYPE = "mail.imap"
MAX_TEXT = 20000
FULL_LIMIT = 30 * 1024 * 1024        # groessere Mails werden nicht ganz geholt
MAX_ATTACHMENT = 25 * 1024 * 1024    # groessere Anhaenge bleiben im Postfach
MAX_ATTACHMENTS = 12
SMALL_IMAGE = 15 * 1024              # kleinere Bilder sind Logos und Signaturen
SKIP_TYPES = {"application/pkcs7-signature", "application/x-pkcs7-signature",
              "application/pgp-signature", "application/pgp-keys"}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class MailConfig:
    host: str
    port: int
    user: str
    password: str
    folder: str
    days: int
    limit: int
    name: str = ""
    card_days: int = 0    # nur Mails der letzten so vielen Tage bekommen eine Karte; 0: alle

    @classmethod
    def from_env(cls, prefix: str = "BM_MAIL") -> "MailConfig":
        """Ein Postfach. Das erste heisst BM_MAIL_..., weitere BM_MAIL_2_... bis BM_MAIL_9_...
        Zeitraum und Hoechstzahl gelten fuer alle, lassen sich aber je Postfach ueberschreiben."""
        def env(key: str, default: str = "") -> str:
            return os.environ.get(f"{prefix}_{key}", os.environ.get(f"BM_MAIL_{key}", default)
                                  if key in ("DAYS", "LIMIT", "PORT", "FOLDER") else default)
        user = env("USER").strip()
        return cls(host=env("HOST").strip(), port=int(env("PORT", "993") or 993), user=user,
                   password=env("PASSWORD"), folder=env("FOLDER", "INBOX").strip() or "INBOX",
                   days=max(1, int(env("DAYS", "14") or 14)),
                   limit=max(1, int(env("LIMIT", "30") or 30)),
                   name=env("NAME").strip() or user)

    @property
    def ready(self) -> bool:
        return bool(self.host and self.user and self.password)


def from_values(values: dict) -> "MailConfig":
    """Ein in der Oberflaeche angelegtes Postfach. Zeitraum und Hoechstzahl gelten global."""
    env = os.environ.get
    user = str(values.get("user", "")).strip()

    def days_of(key: str, default: int) -> int:
        try:
            return max(1, min(36500, int(values.get(key) or default)))
        except (TypeError, ValueError):
            return default
    default_days = max(1, int(env("BM_MAIL_DAYS", "14") or 14))
    return MailConfig(host=str(values.get("host", "")).strip(),
                      port=int(values.get("port") or 993), user=user,
                      password=str(values.get("password", "")),
                      folder=str(values.get("folder") or "INBOX").strip() or "INBOX",
                      days=days_of("tage", default_days),
                      limit=max(1, int(env("BM_MAIL_LIMIT", "30") or 30)),
                      name=str(values.get("name") or "").strip() or user,
                      card_days=days_of("karten_tage", 14))


def all_accounts() -> list[MailConfig]:
    """Alle Postfaecher: zuerst die aus der Oberflaeche, dann die aus der .env. Ein Postfach,
    das an beiden Stellen steht, zaehlt einmal."""
    found = [from_values(entry.get("werte", {})) for entry in konten.accounts(ACCOUNT_TYPE)]
    found = [config for config in found if config.ready]
    seen = {(config.host, config.user, config.folder) for config in found}
    return found + [config for config in accounts_from_env()
                    if (config.host, config.user, config.folder) not in seen]


def check(config: MailConfig) -> str:
    """Meldet sich an und oeffnet den Ordner schreibgeschuetzt. Es wird nichts veraendert."""
    try:
        client = open_mailbox(config)
    except (LoginRejected, imaplib.IMAP4.error) as exc:
        text = str(exc) if isinstance(exc, LoginRejected) else _server_text(exc)
        raise RuntimeError(rejection_help(config, text)) from exc
    except OSError as exc:
        raise RuntimeError(f"Server {config.host} nicht erreichbar: {exc}") from exc
    try:
        count = _ok(client.select(config.folder, readonly=True))[0]
        count = count.decode() if isinstance(count, bytes) else count
        return f"Anmeldung in Ordnung. Ordner {config.folder} enthält {count} Mails."
    finally:
        try:
            client.logout()
        except Exception:
            pass


def accounts_from_env() -> list[MailConfig]:
    """Alle eingerichteten Postfaecher, in der Reihenfolge BM_MAIL, BM_MAIL_2 ... BM_MAIL_9."""
    configs = [MailConfig.from_env(prefix)
               for prefix in ("BM_MAIL", *(f"BM_MAIL_{n}" for n in range(2, 10)))]
    return [config for config in configs if config.ready]


class _Text(HTMLParser):
    """Zieht den lesbaren Text aus einer HTML-Mail."""

    SKIP = {"script", "style", "head", "title"}
    BREAK = {"p", "br", "div", "tr", "li", "h1", "h2", "h3", "table"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return "".join(parser.parts)


def tidy(text: str) -> str:
    text = text.replace("\r", "").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*", "\n\n", text).strip()


def body_text(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain",))
    if part is not None:
        return tidy(part.get_content())
    part = message.get_body(preferencelist=("html",))
    return tidy(html_to_text(part.get_content())) if part is not None else ""


def is_bulk(message: EmailMessage) -> bool:
    """Newsletter und automatische Rundschreiben; sie werden abgelegt, nicht ausgewertet."""
    if message.get("List-Unsubscribe") or message.get("List-Id"):
        return True
    return str(message.get("Precedence", "")).strip().lower() in {"bulk", "list", "junk"}


def attachments_of(message: EmailMessage) -> list[Attachment]:
    """Die Anhaenge einer vollstaendig geholten Mail. Signaturdateien, Logos und uebergrosse
    Dateien bleiben aussen vor; eine weitergeleitete Mail als Anhang ebenfalls."""
    found: list[Attachment] = []
    for part in message.iter_attachments():
        name, kind = (part.get_filename() or "").strip(), part.get_content_type()
        if kind in SKIP_TYPES or (not name and kind != "application/pdf"):
            continue
        try:
            data = part.get_payload(decode=True)
        except Exception:
            data = None
        if not isinstance(data, bytes) or not data or len(data) > MAX_ATTACHMENT:
            continue
        if kind.startswith("image/") and len(data) < SMALL_IMAGE:
            continue
        found.append(Attachment(name=(name or "anhang.pdf")[:200], content_type=kind, data=data))
        if len(found) >= MAX_ATTACHMENTS:
            break
    return found


def parse_message(raw: bytes, external_id: str, account: str = "", files: bool = False) -> Entry:
    """`files`: Die Mail liegt vollstaendig vor, ihre Anhaenge werden mitgenommen (ausser bei
    Rundschreiben). Ohne das bleibt es bei den Dateinamen."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    senders = getaddresses([str(message.get("From", ""))])
    name, address = senders[0] if senders else ("", "")
    try:
        received = parsedate_to_datetime(str(message.get("Date", "")))
    except (TypeError, ValueError):
        received = None
    attachments = [part.get_filename() for part in message.iter_attachments()
                   if part.get_filename()]
    meta = {"absender": (name or address).strip()[:200], "adresse": address.strip()[:200],
            "massenmail": "ja" if is_bulk(message) else "nein"}
    if account:
        meta["konto"] = account[:200]   # in welchem Postfach die Mail lag
    if attachments:
        meta["anhaenge"] = ", ".join(attachments)[:500]
    if message.get("Message-ID"):
        meta["message_id"] = str(message["Message-ID"]).strip()[:300]
    taken: list[Attachment] = []
    if files and attachments and meta["massenmail"] != "ja":
        taken = attachments_of(message)
        if not taken:
            meta["anhaenge_stand"] = "keine"   # nur Signatur, Logo oder zu gross
    return Entry(module=MODULE, external_id=external_id, kind="mail",
                 title=str(message.get("Subject", "")).strip()[:300] or "(ohne Betreff)",
                 text=body_text(message)[:MAX_TEXT], received=received,
                 data_class=DataClass.LOCAL_ONLY, meta=meta, attachments=taken)


def imap_date(day: date) -> str:
    return f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}"


def _ok(reply: tuple[str, list]) -> list:
    status, data = reply
    if status != "OK":
        raise RuntimeError(f"IMAP-Fehler: {status} {data!r}"[:200])
    return data


BACKLOG_BATCH = 150          # so viele Mails je Abruf, solange ein Rueckblick aufzuholen ist
FETCH = "(RFC822.SIZE BODY.PEEK[]<0.400000>)"   # nur lesen, und zuerst nur den Anfang: der Text steht vorn
FETCH_FULL = "(BODY.PEEK[])"                     # die ganze Mail, nur wenn sie Anhaenge hat
SIZE = re.compile(rb"RFC822\.SIZE (\d+)")
progress: dict[str, dict] = {}       # Postfach -> {"gesamt": im Zeitraum, "offen": noch nicht geholt}


def _fetched(data: list) -> tuple[bytes | None, int]:
    """(Inhalt, Groesse der ganzen Mail laut Server) aus einer FETCH-Antwort."""
    head, raw = b"", None
    for part in data:   # mit Inhalt kommt ein Paar (Kopf, Inhalt), ohne nur eine Zeile
        if isinstance(part, tuple):
            head, raw = head + (part[0] or b""), part[1]
        elif isinstance(part, bytes):
            head += part
    size = SIZE.search(head)
    return raw, int(size.group(1)) if size else len(raw or b"")


def _load_files(client: Any, uid: bytes, entry: Entry, size: int) -> None:
    """Holt die Mail ein zweites Mal, diesmal ganz, und haengt ihre Anhaenge an den Eintrag.
    Scheitert das, bleibt die Mail trotzdem erhalten; die Anhaenge lassen sich nachholen."""
    if size > FULL_LIMIT:
        entry.meta["anhaenge_stand"] = "zu gross"
        return
    try:
        raw, _ = _fetched(_ok(client.uid("FETCH", uid, FETCH_FULL)))
    except Exception:
        return
    if raw:
        full = parse_message(raw, entry.external_id, files=True)
        entry.attachments = full.attachments
        if full.meta.get("anhaenge"):
            entry.meta["anhaenge"] = full.meta["anhaenge"]
        if full.meta.get("anhaenge_stand"):
            entry.meta["anhaenge_stand"] = full.meta["anhaenge_stand"]


def fetch_new(client: Any, config: MailConfig, known: frozenset[str] = frozenset(),
              today: date | None = None) -> list[Entry]:
    """Holt die neuesten noch unbekannten Mails der letzten `config.days` Tage.

    `client` ist eine angemeldete imaplib-Verbindung. Die Kennung einer Mail besteht aus
    Konto, Ordner, UIDVALIDITY und UID und bleibt damit stabil. Liegt mehr zurueck, als ein
    Abruf holt (Rueckblick auf Monate oder Jahre), kommen die neuesten zuerst und der Rest in
    den folgenden Abrufen. Mails, die aelter sind als `config.card_days` Tage, werden als
    "nur Archiv" markiert: durchsuchbar, aber ohne Karte.

    Hat eine Mail Anhaenge, wird sie ein zweites Mal ganz geholt. Das gilt nicht fuer
    Rundschreiben und nicht fuer "nur Archiv": Ein Rueckblick ueber Jahre soll zuegig bleiben,
    die Anhaenge aelterer Mails holst du bei Bedarf nach."""
    today = today or date.today()
    _ok(client.select(config.folder, readonly=True))
    validity = (client.response("UIDVALIDITY")[1] or [b"0"])[0]
    validity = validity.decode() if isinstance(validity, bytes) else str(validity or 0)
    since = today - timedelta(days=config.days)
    found = _ok(client.uid("SEARCH", None, "SINCE", imap_date(since)))
    uids = (found[0] or b"").split()
    prefix = f"{config.user}/{config.folder}/{validity}/"
    unknown = [uid for uid in uids if prefix + uid.decode() not in known]
    lookback = bool(config.card_days) and config.days > config.card_days   # es gibt Aelteres aufzuholen
    wanted = unknown[-(BACKLOG_BATCH if lookback and len(unknown) > config.limit else config.limit):]
    progress[config.name or config.user] = {"gesamt": len(uids), "offen": len(unknown) - len(wanted)}
    card_from = today - timedelta(days=config.card_days) if config.card_days else None
    entries = []
    for uid in wanted:
        raw, size = _fetched(_ok(client.uid("FETCH", uid, FETCH)))
        if raw:
            entry = parse_message(raw, prefix + uid.decode(), config.name or config.user)
            if card_from and entry.received and entry.received.date() < card_from:
                entry.meta["nur_archiv"] = "ja"
            elif entry.meta["massenmail"] != "ja" and (entry.meta.get("anhaenge") or size > len(raw)):
                _load_files(client, uid, entry, size)
            entries.append(entry)
    return entries


UID_OF = re.compile(rb"UID (\d+)")
BATCH = 20   # so viele Mails je Abfrage beim gezielten Nachholen


def _fetch_many(client: Any, uids: list[bytes]) -> dict[bytes, bytes]:
    """Holt mehrere Mails mit einer Abfrage (nur lesend, nur der Anfang). UID -> Inhalt."""
    out: dict[bytes, bytes] = {}
    waiting: bytes | None = None   # Inhalt, dessen UID erst nach dem Inhalt kommt
    for part in _ok(client.uid("FETCH", b",".join(uids), FETCH)):
        if isinstance(part, tuple):
            head, raw = part[0] or b"", part[1]
            uid = UID_OF.search(head)
            if uid:
                out[uid.group(1)], waiting = raw, None
            else:
                waiting = raw
        elif isinstance(part, bytes) and waiting is not None:
            uid = UID_OF.search(part)
            if uid:
                out[uid.group(1)] = waiting
            waiting = None
    return out


def fetch_from(client: Any, config: MailConfig, senders: tuple[str, ...], since: date, before: date,
               known: frozenset[str] = frozenset(), limit: int = 600) -> list[Entry]:
    """Holt gezielt aeltere Mails bestimmter Absender, z. B. die Bestell- und Versandmails von Amazon, damit zu einer
    alten Abbuchung das Produkt bekannt ist. Nur lesend und ohne Anhaenge. Die Mails kommen als "nur Archiv": in der
    Suche zu finden, aber ohne Karte im Eingang."""
    _ok(client.select(config.folder, readonly=True))
    validity = (client.response("UIDVALIDITY")[1] or [b"0"])[0]
    validity = validity.decode() if isinstance(validity, bytes) else str(validity or 0)
    prefix = f"{config.user}/{config.folder}/{validity}/"
    found: set[bytes] = set()
    for sender in senders:
        reply = _ok(client.uid("SEARCH", None, "FROM", f'"{sender}"', "SINCE", imap_date(since), "BEFORE", imap_date(before)))
        found.update((reply[0] or b"").split())
    wanted = sorted((uid for uid in found if prefix + uid.decode() not in known), key=int)[-limit:]
    entries: list[Entry] = []
    for start in range(0, len(wanted), BATCH):
        chunk = wanted[start:start + BATCH]
        got = _fetch_many(client, chunk)
        for uid in chunk:
            raw = got.get(uid)
            if raw is None:   # Server hat die Antwort anders sortiert: einzeln nachfragen
                raw, _ = _fetched(_ok(client.uid("FETCH", uid, FETCH)))
            if raw:
                entry = parse_message(raw, prefix + uid.decode(), config.name or config.user)
                entry.meta["nur_archiv"] = "ja"
                entries.append(entry)
    return entries


def sync_from(config: MailConfig, senders: tuple[str, ...], since: date, before: date,
              known: frozenset[str] = frozenset(), limit: int = 600) -> list[Entry]:
    client = open_mailbox(config)
    try:
        return fetch_from(client, config, senders, since, before, known, limit)
    finally:
        try:
            client.logout()
        except Exception:
            pass


def fetch_files(config: MailConfig, external_ids: list[str]) -> dict[str, list[Attachment] | str]:
    """Holt die Anhaenge schon gespeicherter Mails nach, mit einer Anmeldung fuer alle. Je Mail
    kommt die Liste der Anhaenge zurueck oder ein Satz, warum es nicht ging."""
    prefix = f"{config.user}/{config.folder}/"
    client = open_mailbox(config)
    out: dict[str, list[Attachment] | str] = {}
    try:
        _ok(client.select(config.folder, readonly=True))
        validity = (client.response("UIDVALIDITY")[1] or [b"0"])[0]
        validity = validity.decode() if isinstance(validity, bytes) else str(validity or 0)
        for external_id in external_ids:
            then, _, uid = external_id[len(prefix):].partition("/")
            if not external_id.startswith(prefix) or not uid.isdigit():
                out[external_id] = "Diese Mail gehört nicht zu diesem Postfach."
            elif then != validity:
                out[external_id] = "Das Postfach wurde beim Anbieter neu aufgebaut; die Mail ist dort nicht mehr zuzuordnen."
            else:
                try:
                    _, size = _fetched(_ok(client.uid("FETCH", uid.encode(), "(RFC822.SIZE)")))
                    if size > FULL_LIMIT:
                        out[external_id] = "Die Mail ist zu groß, um sie ganz zu holen."
                        continue
                    raw, _ = _fetched(_ok(client.uid("FETCH", uid.encode(), FETCH_FULL)))
                except (RuntimeError, imaplib.IMAP4.error, OSError) as exc:
                    out[external_id] = Retry(f"Abruf fehlgeschlagen: {exc}"[:160])
                    continue
                if not raw:
                    out[external_id] = "Die Mail liegt nicht mehr im Postfach."
                else:
                    out[external_id] = attachments_of(email.message_from_bytes(raw, policy=email.policy.default))
    finally:
        try:
            client.logout()
        except Exception:
            pass
    return out


class LoginRejected(RuntimeError):
    """Der Server hat die Anmeldung abgelehnt. Der Text ist die Antwort des Servers."""


def _server_text(exc: Exception) -> str:
    """Die Antwort des Servers ohne die Verpackung von imaplib (b'...')."""
    text = exc.args[0] if exc.args else ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = str(text)
    if len(text) > 3 and text[0] == "b" and text[1] in "'\"" and text[-1] == text[1]:
        text = text[2:-1]
    return " ".join(text.split())[:160]


def _login(config: MailConfig, password: str) -> imaplib.IMAP4_SSL:
    client = imaplib.IMAP4_SSL(config.host, config.port, timeout=30)
    try:
        if password.isascii() and config.user.isascii():
            client.login(config.user, password)
        else:   # Umlaute und Sonderzeichen kann das einfache LOGIN nicht uebertragen
            client.authenticate("PLAIN", lambda _: f"\0{config.user}\0{password}".encode("utf-8"))
        return client
    except imaplib.IMAP4.error:
        try:
            client.shutdown()
        except Exception:
            pass
        raise


def open_mailbox(config: MailConfig) -> imaplib.IMAP4_SSL:
    """Meldet sich an. Wird das Passwort abgelehnt und enthaelt es Leerzeichen oder Zeilenumbrueche
    (beim Kopieren schnell passiert, App-Passwoerter werden oft in Gruppen angezeigt), folgt genau
    ein zweiter Versuch ohne sie."""
    try:
        return _login(config, config.password)
    except imaplib.IMAP4.error as exc:
        compact = "".join(config.password.split())
        if compact and compact != config.password:
            try:
                return _login(config, compact)
            except imaplib.IMAP4.error:
                pass
        raise LoginRejected(_server_text(exc)) from exc


PROVIDER_HINTS = {
    ("gmx.net", "gmx.de", "gmx.com", "web.de"): (
        "Bei GMX und WEB.DE muss in den E-Mail-Einstellungen unter „POP3/IMAP Abruf“ der Haken bei „POP3 und IMAP "
        "Zugriff erlauben“ gesetzt sein. Mit Zwei-Faktor-Anmeldung gilt nur ein anwendungsspezifisches Passwort, ohne sie "
        "das normale."),
    ("gmail.com", "googlemail.com"): (
        "Google nimmt hier nur ein App-Passwort an (Google-Konto, Sicherheit, App-Passwörter); dafür muss die "
        "Bestätigung in zwei Schritten eingeschaltet sein."),
}


def rejection_help(config: MailConfig, server_text: str) -> str:
    """Erklaert eine abgelehnte Anmeldung: was der Server gesagt hat und was meist dahintersteckt."""
    where = f"{config.host} {config.user}".lower()
    hint = next((text for names, text in PROVIDER_HINTS.items() if any(name in where for name in names)),
                "Stimmt das (App-)Passwort, und ist der IMAP-Zugriff beim Anbieter erlaubt?")
    said = f" Antwort des Servers: „{server_text}“." if server_text else ""
    return f"Anmeldung abgelehnt.{said} {hint}"


def sync(config: MailConfig, known: frozenset[str] = frozenset()) -> list[Entry]:
    client = open_mailbox(config)
    try:
        return fetch_new(client, config, known)
    finally:
        try:
            client.logout()
        except Exception:  # Abmelden darf den Abruf nicht scheitern lassen
            pass


def last_seen(entries: list[Entry]) -> datetime | None:
    stamps = [entry.received for entry in entries if entry.received]
    return max(stamps) if stamps else None
