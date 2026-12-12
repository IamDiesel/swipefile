"""Gmail ueber die Google-Anmeldung (OAuth) statt ueber IMAP und App-Passwort.

Angefragt wird nur das Leserecht (gmail.readonly): BrainManager kann damit keine Mail aendern,
verschieben, loeschen oder senden, auch nicht versehentlich. Die Anmeldung laeuft ueber
dasselbe verbundene Google-Konto wie der Kalender.
"""

from __future__ import annotations

import base64
import email
import email.policy
import os

from ...core.models import Attachment, Entry, Retry
from ..kalender import google
from .imap import attachments_of, parse_message

API = "https://gmail.googleapis.com/gmail/v1/users/me"


def _settings() -> tuple[int, int]:
    env = os.environ.get
    return (max(1, int(env("BM_MAIL_DAYS", "14") or 14)),
            max(1, int(env("BM_MAIL_LIMIT", "30") or 30)))


def fetch_new(label: str, known: frozenset[str] = frozenset(), transport=None) -> list[Entry]:
    """Holt die neuesten noch unbekannten Mails aus dem Posteingang dieses Google-Kontos."""
    days, limit = _settings()
    account = google.GoogleAccount(google.GoogleConfig.from_env(), label, transport)
    listing = account._call("GET", f"{API}/messages", params={
        "q": f"in:inbox newer_than:{days}d", "maxResults": 100})
    if listing.status_code != 200:
        raise google.GoogleError(f"Gmail-Liste nicht lesbar (HTTP {listing.status_code}). Ist die "
                                 "Gmail API im Google-Cloud-Projekt aktiviert?")
    prefix = f"gmail/{label}/"
    wanted = [item["id"] for item in listing.json().get("messages", [])
              if prefix + item["id"] not in known][:limit]
    entries = []
    for message_id in wanted:
        reply = account._call("GET", f"{API}/messages/{message_id}", params={"format": "raw"})
        if reply.status_code != 200:
            continue
        raw = base64.urlsafe_b64decode(reply.json().get("raw", "") + "==")
        entries.append(parse_message(raw, prefix + message_id, label, files=True))   # Gmail liefert die Mail ganz
    return entries


def fetch_from(label: str, senders: tuple[str, ...], since, before, known: frozenset[str] = frozenset(),
               limit: int = 600, transport=None) -> list[Entry]:
    """Holt gezielt aeltere Mails bestimmter Absender (z. B. Amazon-Bestellungen) als "nur Archiv": ohne Karte."""
    account = google.GoogleAccount(google.GoogleConfig.from_env(), label, transport)
    query = f"from:({' OR '.join(senders)}) after:{since:%Y/%m/%d} before:{before:%Y/%m/%d}"
    prefix, ids, token = f"gmail/{label}/", [], None
    while len(ids) < limit:
        params = {"q": query, "maxResults": 100, **({"pageToken": token} if token else {})}
        listing = account._call("GET", f"{API}/messages", params=params)
        if listing.status_code != 200:
            raise google.GoogleError(f"Gmail-Suche nicht möglich (HTTP {listing.status_code}).")
        body = listing.json()
        ids += [item["id"] for item in body.get("messages", []) if prefix + item["id"] not in known]
        token = body.get("nextPageToken")
        if not token:
            break
    entries = []
    for message_id in ids[:limit]:
        reply = account._call("GET", f"{API}/messages/{message_id}", params={"format": "raw"})
        if reply.status_code != 200:
            continue
        raw = base64.urlsafe_b64decode(reply.json().get("raw", "") + "==")
        entry = parse_message(raw, prefix + message_id, label)
        entry.meta["nur_archiv"] = "ja"
        entries.append(entry)
    return entries


def fetch_files(label: str, message_ids: list[str], transport=None) -> dict[str, list[Attachment] | str]:
    """Holt die Anhaenge schon gespeicherter Mails nach. Je Mail die Liste oder ein Satz, warum nicht."""
    account = google.GoogleAccount(google.GoogleConfig.from_env(), label, transport)
    out: dict[str, list[Attachment] | str] = {}
    for message_id in message_ids:
        reply = account._call("GET", f"{API}/messages/{message_id}", params={"format": "raw"})
        if reply.status_code == 404:
            out[message_id] = "Die Mail liegt nicht mehr im Postfach."
        elif reply.status_code != 200:
            out[message_id] = Retry(f"Abruf fehlgeschlagen (HTTP {reply.status_code}).")
        else:
            raw = base64.urlsafe_b64decode(reply.json().get("raw", "") + "==")
            out[message_id] = attachments_of(email.message_from_bytes(raw, policy=email.policy.default))
    return out


def check(label: str, transport=None) -> str:
    account = google.GoogleAccount(google.GoogleConfig.from_env(), label, transport)
    reply = account._call("GET", f"{API}/profile")
    if reply.status_code != 200:
        raise google.GoogleError(f"Gmail nicht lesbar (HTTP {reply.status_code})")
    return f"Gmail-Zugriff in Ordnung ({reply.json().get('messagesTotal', '?')} Mails im Konto)."
