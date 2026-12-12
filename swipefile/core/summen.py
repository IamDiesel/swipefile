"""Fragen, die zusammenzaehlen: Das Programm rechnet, nicht das Sprachmodell.

"Was habe ich 2026 fuer Strom bezahlt?" laesst sich aus Fundstellen nicht verlaesslich beantworten:
Ein Sprachmodell sieht nur wenige Textstellen und verrechnet sich. Dieses Modul erkennt solche
Fragen, sucht die passenden Schreiben mit Betrag heraus und zaehlt zusammen. Die Liste geht mit
in die Antwort, damit du siehst, was gezaehlt wurde: Die Betraege stammen aus den Steckbriefen,
und eine Mahnung oder Jahresabrechnung kann denselben Betrag ein zweites Mal nennen.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import psycopg

ASKS_SUM = re.compile(r"\b(wie ?viel|wieviel|was habe ich|was hat mich|summe|insgesamt|gesamt(?:kosten|betrag|summe)?|zusammen)\b", re.IGNORECASE)
ABOUT_MONEY = re.compile(r"\b(bezahlt|gezahlt|zahle|gekostet|kostet|kosten|ausgegeben|ausgaben|gespendet|spenden|überwiesen|ueberwiesen|"
                         r"beitr[aä]ge?|rechnungen|euro|eur|geld)\b", re.IGNORECASE)
YEAR = re.compile(r"\b(20\d\d)\b")
STOP = {"wie", "viel", "wieviel", "was", "habe", "hab", "ich", "hat", "mich", "mir", "wir", "haben", "für", "fuer", "an", "im", "in", "das",
        "der", "die", "den", "dem", "des", "ein", "eine", "und", "oder", "bei", "von", "vom", "zu", "zum", "zur", "mit", "jahr", "jahres", "dieses",
        "diesem", "letztes", "letzten", "voriges", "vorigen", "bisher", "schon", "denn", "eigentlich", "insgesamt", "gesamt", "summe", "zusammen",
        "bezahlt", "gezahlt", "zahle", "gekostet", "kostet", "kosten", "ausgegeben", "ausgaben", "gespendet", "überwiesen", "ueberwiesen",
        "euro", "eur", "geld", "alle", "allen", "aller", "meine", "meinen", "meiner", "sind", "ist", "waren", "war", "bitte", "rechne", "rechnen",
        "zähl", "zaehl", "zähle", "zaehle", "mal", "auf", "aus", "pro", "the", "gesamtkosten", "gesamtbetrag", "gesamtsumme", "betrag", "beträge",
        "rechnungen", "rechnung", "beitrag", "beiträge", "spenden", "spende"}
KEEP = {"spenden": "spende", "spende": "spende", "gespendet": "spende", "rechnungen": "rechnung"}   # Geldwoerter, die zugleich das Thema nennen


def detect(question: str, today: date) -> dict[str, Any] | None:
    """Erkennt eine Summenfrage und liefert Jahr und Suchwoerter, sonst None."""
    text = " ".join((question or "").split())
    if len(text) > 300 or not (ASKS_SUM.search(text) and ABOUT_MONEY.search(text)):
        return None
    year = YEAR.search(text)
    lowered = text.lower()
    if year:
        wanted = int(year.group(1))
    elif re.search(r"\b(letztes|letzten|voriges|vorigen|vergangenes|vergangenen) jahr", lowered):
        wanted = today.year - 1
    elif re.search(r"\b(dieses|diesem|laufenden?) jahr|\bbisher\b|\bheuer\b", lowered):
        wanted = today.year
    else:
        wanted = None
    raw = re.findall(r"[a-zäöüß][a-zäöüß\-]{2,}", lowered)
    words = list(dict.fromkeys([word for word in raw if word not in STOP] + [KEEP[word] for word in raw if word in KEEP and not
                                                                             any(w not in STOP for w in raw)]))[:4]
    if not words:
        return None   # ohne Thema waere es die Summe ueber alles: Das ist keine sinnvolle Antwort
    return {"jahr": wanted, "worte": words}


ROWS = """
SELECT d.paperless_id, d.titel, coalesce(d.absender, ''), d.datum, d.betrag_eur, coalesce(d.kategorie, 'Sonstiges'), coalesce(d.dokumenttyp, '')
FROM dokument d WHERE d.betrag_eur IS NOT NULL AND d.betrag_eur > 0 {year} AND ({match})
ORDER BY d.datum NULLS LAST, d.paperless_id LIMIT 200
"""
FIELDS = "coalesce(d.titel, '') || ' ' || coalesce(d.absender, '') || ' ' || coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, '') || ' ' || coalesce(d.kurzfassung, '')"


def compute(conn: psycopg.Connection, found: dict[str, Any], locked: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
    """Zaehlt die Betraege der passenden Briefe zusammen. Erst muessen alle Suchwoerter passen;
    findet sich so nichts, genuegt eines. locked: Kategorien, die nicht herausgegeben werden."""
    words, year = found["worte"], found["jahr"]
    params: list[Any] = [f"%{word}%" for word in words]
    year_sql = ""
    if year:
        year_sql = "AND d.datum >= %s AND d.datum < %s"
    def run(joiner: str) -> list[tuple]:
        match = joiner.join(f"{FIELDS} ILIKE %s" for _ in words)
        args = ([date(year, 1, 1), date(year + 1, 1, 1)] if year else []) + params
        return conn.execute(ROWS.format(year=year_sql, match=match), args).fetchall()
    rows, strict = run(" AND "), True
    if not rows and len(words) > 1:
        rows, strict = run(" OR "), False
    items = [{"dokument_id": doc_id, "titel": title, "absender": sender, "datum": day.isoformat() if day else None,
              "betrag_eur": float(amount), "art": kind}
             for doc_id, title, sender, day, amount, category, kind in rows if category not in locked]
    return {"jahr": year, "worte": words, "alle_worte": strict, "anzahl": len(items),
            "summe_eur": round(sum(item["betrag_eur"] for item in items), 2), "posten": items}


def block(result: dict[str, Any], limit: int = 25) -> str:
    """Das Ergebnis als Text fuer das Sprachmodell: Es soll die Summe uebernehmen, nicht nachrechnen."""
    span = f" im Jahr {result['jahr']}" if result["jahr"] else " (ohne Einschränkung auf ein Jahr)"
    what = " ".join(result["worte"])
    if not result["anzahl"]:
        return (f"RECHNUNG DER APP: Zu „{what}“{span} gibt es keinen Brief mit Betrag im Archiv. Sag das dem Nutzer "
                "und nenne keine Summe.")
    lines = [f"RECHNUNG DER APP: {result['anzahl']} Briefe zu „{what}“{span}, Summe {result['summe_eur']:.2f} EUR. "
             "Uebernimm genau diese Summe und rechne nicht selbst. Sag dazu, dass die Betraege aus den Steckbriefen stammen "
             "und die Liste unter der Antwort steht."]
    for item in result["posten"][:limit]:
        lines.append(f"- {item['datum'] or 'ohne Datum'} | {item['absender']} | {item['titel']} | {item['betrag_eur']:.2f} EUR")
    if result["anzahl"] > limit:
        lines.append(f"(und {result['anzahl'] - limit} weitere)")
    return "\n".join(lines)
