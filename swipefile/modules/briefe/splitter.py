"""Trennt einen gescannten Stapel in Einzeldokumente.

Ablauf: leere Seiten (Rueckseiten) verwerfen, dann jede Seitengrenze bewerten:
erst feste Hinweise ("Seite 2 von 3"), sonst die lokale KI. Unsichere Grenzen werden
geschnitten, aber die angrenzenden Teile zur Pruefung markiert.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pypdf import PdfReader, PdfWriter

# Seitenzaehlung in ihren ueblichen Schreibweisen: "Seite 2 von 3", "Seite 2/3", "Seite: 2 / 3", "Blatt 2 von 3",
# "S. 2/3", "Page 2 of 3"; auch ohne Leerzeichen, wie die Texterkennung sie manchmal liefert ("Seite2von3").
PAGE_OF = re.compile(r"(?:\bSeite|\bBlatt|\bPage|\bS\.)\s*:?\s*(\d{1,3})\s*(?:von|of|v\.|/)\s*(\d{1,3})(?!\d)", re.IGNORECASE)
# Kennung der Druckstrasse am Seitenrand: "P0005-0008" = Seite 5 von 8 dieser Sendung
MAIL_PAGE = re.compile(r"\bP0*(\d{1,3})-0*(\d{1,3})\b")
MAIL_ID = re.compile(r"\bS\d{6,10}\b")   # Kennung der Sendung, steht auf jeder ihrer Seiten
# eine Seitenzahl allein in ihrer Zeile: "- 2 -" oder "Seite 2"
BARE_PAGE = re.compile(r"(?im)^\s*(?:[-–—]\s*(\d{1,2})\s*[-–—]|Seite\s+(\d{1,3}))\s*$")
ANNEX = re.compile(r"^\W{0,8}Anlage\s+\d", re.IGNORECASE)
MAX_TOTAL = 200

BOUNDARY_SCHEMA = {
    "type": "object",
    "properties": {
        "neues_dokument": {"type": "boolean"},
        "sicherheit": {"type": "number", "description": "0.0 bis 1.0"},
        "grund": {"type": "string", "description": "ein kurzer Satz"},
    },
    "required": ["neues_dokument", "sicherheit", "grund"],
}

INSTRUCTION = (
    "Du trennst einen gescannten Papierstapel in einzelne Dokumente. Du bekommst das Ende "
    "von Seite A und den Anfang der direkt folgenden Seite B. Entscheide, ob mit Seite B "
    "ein NEUES Dokument beginnt. Dafuer sprechen: neuer Briefkopf oder Absender, neues "
    "Datum, Anrede, neuer Betreff. Dagegen sprechen: fortlaufender Satz, Seitenzaehlung, "
    "Grussformel oder Anlagen zum selben Schreiben erst auf Seite B. Antworte nur mit JSON."
)

# Entscheider: (Ende Seite A, Anfang Seite B) -> (neues_dokument, sicherheit, grund)
Decider = Callable[[str, str], tuple[bool, float, str]]


@dataclass
class Boundary:
    page: int            # Index der Seite, die NACH der Grenze liegt (0-basiert)
    new_document: bool
    confidence: float
    reason: str


@dataclass
class Part:
    pages: list[int]
    needs_review: bool = False
    notes: list[str] = field(default_factory=list)
    file: Path | None = None


WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{4,}")


def is_blank(text: str) -> bool:
    """Leer ist auch eine Seite, auf der die Texterkennung nur Stoerzeichen fand."""
    return len(WORD.findall(text)) < 5


def ai_decider(ai_extract: Callable[..., dict]) -> Decider:
    """Baut einen Entscheider aus AIRouter.extract bzw. einem Anbieter-extract."""
    def decide(prev_end: str, next_start: str) -> tuple[bool, float, str]:
        answer = ai_extract(
            f"ENDE SEITE A:\n{prev_end}\n\nANFANG SEITE B:\n{next_start}",
            BOUNDARY_SCHEMA, instruction=INSTRUCTION)
        confidence = max(0.0, min(1.0, float(answer.get("sicherheit", 0))))
        return bool(answer.get("neues_dokument")), confidence, str(answer.get("grund", ""))
    return decide


def page_mark(text: str) -> tuple[int, int | None] | None:
    """Was die Seite ueber ihre eigene Nummer sagt: (Seite, von). Ohne Gesamtzahl ("- 2 -") ist der
    zweite Wert None; dann zaehlt nur eine Seite ab 2, denn "Seite 1" allein sagt nichts."""
    found = []
    for pattern in (PAGE_OF, MAIL_PAGE):
        for match in pattern.finditer(text):
            number, total = int(match.group(1)), int(match.group(2))
            if 1 <= number <= total <= MAX_TOTAL:   # "S. 12/2026" ist ein Datum, keine Seitenzahl
                found.append((number, total))
    if found:
        return Counter(found).most_common(1)[0][0]
    bare = BARE_PAGE.search(text)
    if bare:
        number = int(bare.group(1) or bare.group(2))
        if 2 <= number <= 99:
            return number, None
    return None


def judge(prev_text: str, next_text: str, decide: Decider, before: str = "",
          carried: tuple[int, int] | None = None) -> tuple[bool, float, str]:
    """Beginnt mit next_text ein neues Dokument? Erst die festen Zeichen, dann die KI.

    before: bei beidseitigem Scan die Vorderseite des vorigen Blatts, wenn prev_text dessen
    Rueckseite ist. Seitenzaehlung und Sendungskennung stehen oft nur auf der Vorderseite.
    carried: die letzte Seitenzaehlung des laufenden Dokuments ("Seite 5 von 8"), solange danach
    noch Seiten fehlen; nicht jede Seite traegt eine lesbare Zaehlung."""
    mark = page_mark(next_text)
    earlier = page_mark(prev_text) or (page_mark(before) if before else None) or carried
    if mark:
        number, total = mark
        if number > 1:
            return False, 0.95, f"Seitenzählung: Seite {number}" + (f" von {total}" if total else "")
        return True, 0.9, "Seitenzählung: Seite 1"
    if earlier and earlier[1] and earlier[0] < earlier[1]:
        return False, 0.85, f"Zuletzt war Seite {earlier[0]} von {earlier[1]} zu sehen: Das Schreiben geht weiter"
    shared = set(MAIL_ID.findall(next_text)) & set(MAIL_ID.findall(prev_text + "\n" + before))
    if shared:
        return False, 0.9, f"Gleiche Sendungskennung ({sorted(shared)[0]})"
    if ANNEX.search(next_text[:200]):
        # bewusst unter der Schwelle: eine Vermutung, die du in der Pruefung siehst
        return False, 0.7, "Beginnt mit „Anlage“: gehört vermutlich zum Schreiben davor"
    return decide(prev_text[-600:], next_text[:1200])


def plan_parts(texts: list[str], decide: Decider, threshold: float = 0.75,
               duplex: bool = False) -> tuple[list[Part], list[Boundary], list[int]]:
    """Gibt Teile, bewertete Grenzen und verworfene Leerseiten zurueck.

    duplex=True: Seiten kommen als Vorderseite, Rueckseite, Vorderseite, ... Eine
    Rueckseite gehoert immer zum selben Blatt und damit zum selben Dokument; vor ihr
    wird nie geschnitten, egal was die KI meint.
    """
    blank = [i for i, text in enumerate(texts) if is_blank(text)]
    content = [i for i in range(len(texts)) if i not in blank]
    if not content:
        return [], [], blank

    parts = [Part(pages=[content[0]])]
    boundaries: list[Boundary] = []
    last_mark, since = page_mark(texts[content[0]]), 0   # letzte Seitenzaehlung im laufenden Dokument, Seiten seither
    for prev, cur in zip(content, content[1:]):
        if duplex and cur % 2 == 1 and prev == cur - 1:
            new_doc, confidence, reason = False, 1.0, "Rückseite desselben Blatts"
        else:
            front = texts[prev - 1] if duplex and prev % 2 == 1 and prev - 1 in content else ""
            # "Seite 5 von 8" gilt weiter, bis die fehlenden Seiten da sein muessten (beidseitig: je Seite ein Blatt mit zwei Scans)
            room = (last_mark[1] - last_mark[0]) * (2 if duplex else 1) if last_mark and last_mark[1] else 0
            new_doc, confidence, reason = judge(texts[prev], texts[cur], decide, front, last_mark if since < room else None)
        own = page_mark(texts[cur])
        if new_doc:
            last_mark, since = own, 0
        elif own:
            last_mark, since = own, 0
        else:
            since += 1
        boundaries.append(Boundary(cur, new_doc, confidence, reason))
        unsure = confidence < threshold
        if new_doc:
            if unsure:
                parts[-1].needs_review = True
                parts[-1].notes.append(f"Unsicherer Schnitt nach Seite {prev + 1}: {reason}")
            parts.append(Part(pages=[cur], needs_review=unsure))
            if unsure:
                parts[-1].notes.append(f"Unsicherer Schnitt vor Seite {cur + 1}: {reason}")
        else:
            parts[-1].pages.append(cur)
            if unsure:
                parts[-1].needs_review = True
                parts[-1].notes.append(
                    f"Unsicher, ob Seite {cur + 1} noch dazugehoert: {reason}")
    return parts, boundaries, blank


def write_parts(stack_pdf: Path, parts: list[Part], out_dir: Path, prefix: str) -> None:
    reader = PdfReader(stack_pdf)
    out_dir.mkdir(parents=True, exist_ok=True)
    for number, part in enumerate(parts, start=1):
        writer = PdfWriter()
        for index in part.pages:
            writer.add_page(reader.pages[index])
        part.file = out_dir / f"{prefix}_{number:02d}.pdf"
        with part.file.open("wb") as handle:
            writer.write(handle)
