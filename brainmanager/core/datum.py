"""Datumsangaben lesen, an einer Stelle.

Modelle sollen JJJJ-MM-TT schreiben, schreiben aber auch TT.MM.JJJJ, haengen eine Uhrzeit an
("16.12.2026, 08:40 Uhr") oder betten das Datum in einen Satz ("bis zum 3.12.2026"). Kontoauszuege
kommen in noch mehr Formen. Frueher hatte jedes Modul seinen eigenen Leser, und jeder verstand etwas
anderes: Ein deutsch geschriebenes Ende einer Vertragslaufzeit ging verloren, ein Termin nicht.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

# Am Anfang des Felds, danach Ende, Uhrzeit oder Komma (Modellantworten)
ISO_START = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?=$|[T ,])")
GERMAN_START = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})(?=$|[ ,])")
# Irgendwo im Text ("bis zum 3.12.2026")
ISO_ANY = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
GERMAN_ANY = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
# Kontoauszuege (CSV der Banken)
BANK_FORMATS = ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y%m%d")


def parse(value: Any, *, anywhere: bool = False) -> date | None:
    """Ein Datum aus JJJJ-MM-TT oder TT.MM.JJJJ, auch mit angehaengter Uhrzeit. anywhere: auch mitten im Text.
    Ein date-Objekt kommt unveraendert zurueck; Unsinn ("31.02.2026", "bald") ergibt None."""
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    iso, german = (ISO_ANY, GERMAN_ANY) if anywhere else (ISO_START, GERMAN_START)
    try:
        if match := iso.search(text):
            return date(int(match[1]), int(match[2]), int(match[3]))
        if match := german.search(text):
            return date(int(match[3]), int(match[2]), int(match[1]))
    except ValueError:
        pass
    return None


def iso(value: Any, *, anywhere: bool = False) -> str:
    """Wie parse, als JJJJ-MM-TT; "" wenn es keines ist."""
    found = parse(value, anywhere=anywhere)
    return found.isoformat() if found else ""


def parse_bank(text: Any) -> date | None:
    """Ein Datum aus einer Zelle eines Kontoauszugs: die ganze Zelle in einer der Formen der Banken,
    auch mit zweistelligem Jahr ("02.12.26") oder als JJJJ-MM-TT mit Uhrzeit."""
    text = str(text or "").strip()
    for pattern in BANK_FORMATS:
        try:
            return datetime.strptime(text[:10] if pattern == "%Y-%m-%d" else text, pattern).date()
        except ValueError:
            continue
    return None
