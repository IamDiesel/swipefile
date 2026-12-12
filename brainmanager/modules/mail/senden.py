"""E-Mails versenden. Standardmaessig ausgeschaltet.

Drei Sicherungen, die alle erfuellt sein muessen:
1. Der Schalter "E-Mails aus BrainManager versenden" ist in den Einstellungen eingeschaltet.
2. Das gewaehlte Konto kann senden: beim Postfach ist ein SMTP-Server eingetragen, beim
   Google-Konto wurde bei der Anmeldung "Mail senden" freigegeben.
3. Du bestaetigst jede einzelne Mail in der Oberflaeche, mit Absender, Empfaenger und Text vor
   Augen. Die KI bereitet nur den Entwurf vor; sie loest nie selbst einen Versand aus.
"""

from __future__ import annotations

import base64
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from ...core import einstellungen, konten
from ..kalender import google
from . import gmail, imap

SETTING = "mail.senden"
ADDRESS = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[A-Za-z]{2,}$")
PLACEHOLDER = re.compile(r"\[(?:Name|Dein Name|Ihr Name|Unterschrift)\]", re.IGNORECASE)


class SendError(RuntimeError):
    """Die Mail wurde nicht gesendet."""


def enabled() -> bool:
    return einstellungen.get(SETTING, False)


def senders() -> list[dict]:
    """Konten, die senden koennen. Leer, solange der Schalter aus ist."""
    if not enabled():
        return []
    found = []
    for entry in konten.accounts(imap.ACCOUNT_TYPE):
        values = entry.get("werte", {})
        if values.get("smtp_host") and values.get("user") and values.get("password"):
            address = values.get("absender") or values.get("user")
            found.append({"id": f"imap:{entry['id']}", "adresse": address,
                          "name": f"{values.get('name') or values['user']} ({address})"})
    if google.GoogleConfig.from_env().ready:
        found += [{"id": f"google:{label}", "adresse": "", "name": f"{label} (Google)"}
                  for label in google.accounts_for("senden")]
    return found


def check(to: str, subject: str, text: str) -> None:
    """Lehnt alles ab, was nicht eindeutig eine fertige Mail an genau einen Empfaenger ist."""
    if not ADDRESS.match(to.strip()):
        raise SendError("Die Empfängeradresse ist nicht gültig. Es geht genau eine Adresse.")
    if not subject.strip() or "\n" in subject or "\r" in subject:
        raise SendError("Der Betreff fehlt oder enthält einen Zeilenumbruch.")
    if not text.strip():
        raise SendError("Der Text ist leer.")
    if PLACEHOLDER.search(text):
        raise SendError("Im Text steht noch ein Platzhalter wie [Name]. Bitte erst ersetzen.")


def build(sender: str, to: str, subject: str, text: str, in_reply_to: str = "") -> EmailMessage:
    message = EmailMessage()
    if sender:
        message["From"] = sender
        message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1])
    message["To"] = to.strip()
    message["Subject"] = subject.strip()
    message["Date"] = formatdate(localtime=True)
    if in_reply_to and "\n" not in in_reply_to and "\r" not in in_reply_to:
        message["In-Reply-To"] = in_reply_to
        message["References"] = in_reply_to
    message.set_content(text)
    return message


def _smtp(values: dict, message: EmailMessage, factory=None) -> None:
    host, port = values["smtp_host"], int(values.get("smtp_port") or 587)
    context = ssl.create_default_context()
    try:
        if factory is not None:
            client = factory(host, port)
        elif port == 465:
            client = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
        else:
            client = smtplib.SMTP(host, port, timeout=30)
        with client:
            if port != 465:
                client.starttls(context=context)   # ohne Verschluesselung wird nicht gesendet
            client.login(values["user"], values["password"])
            client.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise SendError("Der Mailserver hat die Anmeldung abgelehnt.") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise SendError(f"Senden fehlgeschlagen: {exc}"[:200]) from exc


def send(sender_id: str, to: str, subject: str, text: str, in_reply_to: str = "", *,
         smtp_factory=None, transport=None) -> str:
    """Sendet genau eine Mail ueber das gewaehlte Konto. Gibt den Namen des Kontos zurueck."""
    if not enabled():
        raise SendError("Das Versenden ist in den Einstellungen nicht freigegeben.")
    check(to, subject, text)
    account = next((item for item in senders() if item["id"] == sender_id), None)
    if account is None:
        raise SendError("Dieses Konto kann nicht senden.")
    kind, _, ref = sender_id.partition(":")
    if kind == "imap":
        values = konten.get(ref)["werte"]
        _smtp(values, build(account["adresse"], to, subject, text, in_reply_to), smtp_factory)
    else:
        message = build("", to, subject, text, in_reply_to)   # Absender setzt Google selbst
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        try:
            client = google.GoogleAccount(google.GoogleConfig.from_env(), ref, transport)
            reply = client._call("POST", f"{gmail.API}/messages/send", json={"raw": raw})
        except google.GoogleError as exc:
            raise SendError(str(exc)) from exc
        if reply.status_code != 200:
            raise SendError(f"Google hat die Mail nicht angenommen (HTTP {reply.status_code})")
    return account["name"]
