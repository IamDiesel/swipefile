"""Amazon-Bestellungen aus den gespeicherten Mails: was hinter einer Abbuchung steckt.

Im Verwendungszweck einer Amazon-Lastschrift steht die Bestellnummer (302-1234567-1234567). Dieselbe Nummer steht
in den Mails von Amazon (Bestellt, Versendet, In Zustellung), darunter je Artikel eine Zeile, die mit "* " beginnt,
dann "Menge: 1", der Preis ("24.99 EUR") und am Ende "Summe" mit dem Betrag. Eine Mail kann mehrere Bestellungen
enthalten. Alles wird lokal gelesen; nichts davon verlaesst den Rechner.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import psycopg

ORDER = re.compile(r"\b(\d{3}-\d{7}-\d{7})\b")
ALONE = re.compile(r"^\s*(\d{3}-\d{7}-\d{7})\s*$")
AMOUNT = re.compile(r"^\s*(?:EUR\s*)?(\d{1,6}(?:[.,]\d+)?)\s*(?:EUR|€)?\s*$")
COUNT = re.compile(r"^\s*Menge\s*:\s*(\d+)\s*$", re.I)
SENDERS = ("bestellbestaetigung@amazon.de", "versandbestaetigung@amazon.de", "shipment-tracking@amazon.de",
           "order-update@amazon.de")
CENT = Decimal("0.01")


def order_number(text: str) -> str:
    found = ORDER.search(text or "")
    return found.group(1) if found else ""


def _money(raw: str) -> Decimal | None:
    raw = raw.strip()
    if "," in raw and "." not in raw:
        raw = raw.replace(",", ".")
    try:
        return Decimal(raw).quantize(CENT, rounding=ROUND_HALF_UP)   # Amazon schreibt auch 9.999999999999999 EUR
    except InvalidOperation:
        return None


def blocks(text: str) -> list[dict[str, Any]]:
    """Die Bestellungen in einer Mail: [{nr, artikel: [{name, menge, preis}], summe}]."""
    out: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    want_sum = False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        alone = ALONE.match(line)
        if alone:
            current = {"nr": alone.group(1), "artikel": [], "summe": None}
            out.append(current)
            want_sum = False
            continue
        if current is None:
            continue
        if line.startswith("* "):
            current["artikel"].append({"name": line[2:].strip()[:300], "menge": 1, "preis": None})
            continue
        count = COUNT.match(line)
        if count and current["artikel"]:
            current["artikel"][-1]["menge"] = int(count.group(1))
            continue
        if line in ("Summe", "Gesamtsumme", "Gesamtbetrag", "Gesamt"):
            want_sum = True
            continue
        price = AMOUNT.match(line) if ("EUR" in line or "€" in line) else None
        if price:
            value = _money(price.group(1))
            if value is None:
                continue
            if want_sum:
                current["summe"] = f"{value:.2f}"
                want_sum = False
            elif current["artikel"] and current["artikel"][-1]["preis"] is None:
                current["artikel"][-1]["preis"] = f"{value:.2f}"
    return [b for b in out if b["artikel"] or b["summe"]]


def lookup(conn: psycopg.Connection, number: str, amount: Decimal | None = None) -> dict[str, Any] | None:
    """Was in den Mails zu dieser Bestellung steht. Passt die Summe einer Sendung zum Betrag, gilt diese Sendung
    (bei geteilten Lieferungen bucht Amazon je Sendung ab), sonst die Bestellung als Ganzes."""
    rows = conn.execute(
        "SELECT id, empfangen, absender_adresse, text FROM eintrag WHERE text LIKE %s AND lower(coalesce(absender_adresse, '')) LIKE '%%amazon%%' "
        "ORDER BY empfangen", (f"%{number}%",)).fetchall()
    found = []
    for mail_id, received, sender, text in rows:
        for block in blocks(text):
            if block["nr"] == number:
                found.append((mail_id, received, (sender or "").lower(), block))
    if not found:
        return None
    ordered = [r for _, r, s, _ in found if s.startswith("bestellbestaetigung")]
    best = None
    if amount is not None:
        best = next((f for f in found if f[3]["summe"] and Decimal(f[3]["summe"]) == amount and f[3]["artikel"]), None)
    if best is None:
        best = next((f for f in found if f[2].startswith("bestellbestaetigung") and f[3]["artikel"]), None) \
            or max(found, key=lambda f: len(f[3]["artikel"]))
    mail_id, received, _, block = best
    first = min(ordered) if ordered else min(r for _, r, _, _ in found)
    return {"nr": number, "artikel": block["artikel"], "summe": block["summe"], "mail": mail_id,
            "bestellt_am": first.date().isoformat() if isinstance(first, datetime) else None,
            "bestellt": bool(ordered), "teil": amount is not None and block["summe"] is not None and Decimal(block["summe"]) == amount}


def short_name(name: str, limit: int = 60) -> str:
    """Der Anfang eines Produktnamens, bis zum ersten Komma oder senkrechten Strich."""
    head = re.split(r"\s[|–-]\s|,|\|", name or "", maxsplit=1)[0].strip()
    return (head if len(head) <= limit else head[:limit].rsplit(" ", 1)[0]).strip() or (name or "")[:limit]


def mail_mark(conn: psycopg.Connection) -> int:
    """Die hoechste Kennung einer Amazon-Mail: ist sie gestiegen, lohnt es sich, noch einmal zu suchen."""
    return conn.execute("SELECT coalesce(max(id), 0) FROM eintrag WHERE lower(coalesce(absender_adresse, '')) LIKE '%%amazon%%'").fetchone()[0]


GAP = 7   # liegt die letzte Suche laenger zurueck, wird die Zeit seither nachgeholt: der normale Mailabruf schaut nur ein paar Tage zurueck


def search_from(start: date, done_from: str | None, done_until: str | None, today: date, force: bool = False) -> date | None:
    """Ab wann im Postfach nach Amazon-Mails zu suchen ist, oder None, wenn nichts fehlt. start: Stichtag minus Vorlauf.
    Noch nie oder nicht so weit zurueck gesucht: ab start. Letzte Suche laenger her als GAP Tage (oder ihr Tag
    unbekannt): ab zwei Tage vor der letzten Suche, hoechstens ab start."""
    if force or not done_from or date.fromisoformat(done_from) > start:
        return start
    if not done_until:
        return start
    last = date.fromisoformat(done_until)
    if (today - last).days >= GAP:
        return max(start, last - timedelta(days=2))
    return None
