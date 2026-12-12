"""Steckbrief je Dokument: feste Felder plus Kurzfassung.

Der Steckbrief ist die sparsame Sicht fuer Mensch und KI: wenige Zeilen statt des
ganzen Briefs. Er wird von der lokalen KI erzeugt; Briefe sind "nur lokal".
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from ...core import arten, datum, kategorien

CATEGORIES = [*kategorien.BUILTIN, kategorien.FALLBACK]   # die mitgelieferten

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "titel": {"type": "string", "description": "kurz und eindeutig, ohne Datum"},
        "absender": {"type": "string", "description": "Organisation oder Person"},
        "dokumenttyp": {"type": "string", "enum": list(arten.ARTEN)},
        "art_genau": {"type": "string", "description": "die genaue Bezeichnung, z. B. Lohnsteuerbescheinigung; sonst leer"},
        "kategorie": {"type": "string", "enum": CATEGORIES},
        "datum": {"type": "string", "description": "Datum des Schreibens als JJJJ-MM-TT, sonst leer"},
        "betrag_eur": {"type": ["number", "null"],
                       "description": "der wichtigste zu zahlende oder genannte Betrag, sonst null"},
        "frist": {"type": "string",
                  "description": "Frist oder Faelligkeit als JJJJ-MM-TT, sonst leer"},
        "kennzeichen": {
            "type": "array", "maxItems": 8,
            "description": "Nummern zum Wiederfinden: Kundennummer, Aktenzeichen, Vertragsnummer",
            "items": {"type": "object",
                      "properties": {"art": {"type": "string"}, "wert": {"type": "string"}},
                      "required": ["art", "wert"]},
        },
        "schlagworte": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "kurzfassung": {"type": "string", "description": "drei bis fuenf Saetze auf Deutsch"},
        "handlung_noetig": {
            "type": "boolean",
            "description": "true nur, wenn der Empfaenger selbst etwas tun MUSS: zahlen, antworten, "
                           "einreichen, unterschreiben, Termin wahrnehmen. Reine Information, "
                           "Bestaetigung, Abbuchung per Lastschrift oder 'zu den Unterlagen "
                           "nehmen' ist false."},
        "handlung": {"type": "string",
                     "description": "die Aufgabe als kurzer Befehlssatz, z. B. 'Steuererklaerung "
                                    "2020 abgeben'; leer, wenn handlung_noetig false ist"},
    },
    "required": ["titel", "absender", "dokumenttyp", "art_genau", "kategorie", "datum", "betrag_eur",
                 "frist", "kennzeichen", "schlagworte", "kurzfassung", "handlung_noetig",
                 "handlung"],
}

INSTRUCTION = (
    "Du erstellst einen Steckbrief zu einem gescannten deutschen Schreiben. Der Text stammt "
    "aus einer Texterkennung und kann Fehler enthalten. Nimm nur Angaben auf, die im Text "
    "stehen; erfinde nichts. Der Empfaenger ist der Besitzer des Archivs und nie der Absender.\n"
    "titel: der Betreff des Schreibens in wenigen Worten, z. B. 'Beitragsanpassung "
    "Krankenversicherung'. Nie 'Steckbrief', 'Schreiben' oder 'Dokument'.\n"
    "absender: nur der Name der Organisation oder Praxis, ohne Slogan und Anschrift.\n"
    "dokumenttyp: genau eine dieser Arten:\n"
    "{arten}\n"
    "art_genau: die genaue Bezeichnung, wenn sie mehr sagt als die Art (z. B. 'Lohnsteuerbescheinigung', "
    "'Nebenkostenabrechnung'), sonst leer.\n"
    "kategorie, nach dem Absender:\n"
    "{kategorien}\n"
    "Antworte nur mit JSON."
)
INSTRUCTION_TEMPLATE = INSTRUCTION.replace("{arten}", arten.described())


def schema() -> dict[str, Any]:
    """Das Schema mit den aktuell gueltigen Kategorien (mitgelieferte und eigene)."""
    current = {**SCHEMA, "properties": {**SCHEMA["properties"]}}
    current["properties"]["kategorie"] = {"type": "string", "enum": kategorien.all_names()}
    return current


def instruction() -> str:
    """Die Anweisung mit den Beschreibungen aller Kategorien."""
    lines = "\n".join(f"- {name}: {text or 'siehe Name'}" for name, text in kategorien.described())
    return INSTRUCTION_TEMPLATE.replace("{kategorien}", lines)


INSTRUCTION = INSTRUCTION_TEMPLATE.replace("{kategorien}", "\n".join(
    f"- {name}: {text}" for name, text in [*kategorien.BUILTIN.items(),
                                           (kategorien.FALLBACK, "nur wenn nichts davon passt")]))

# Eine Nummer in der Art des Schreibens: "Versicherungsschein-Nr. 2220…", "Police Nr. L 1234 5678". Die Nummer ist
# ein Kennzeichen, keine Art: Sie macht aus jedem Schein eine eigene Art und gehoert in die Kennzeichen.
KIND_NUMBER = re.compile(r"[\s,;:–-]*(?:\b(?:Nr|Nummer|No)\.?\s*)?(?:\b[A-Z]{1,3}\s*)?\d[\d ./-]{2,}\d\b|[\s,;:–-]*\b(?:Nr|Nummer|No)\.?\s*$",
                         re.IGNORECASE)


def clean_kind(value: Any) -> str:
    """Die Art eines Schreibens ohne Nummern darin ("Versicherungsschein-Nr. 2220…" -> "Versicherungsschein").
    Kurze Zahlen und Jahre bleiben ("Formular E 101", "Steuerbescheid 2024"): Erst ab vier Ziffern ist es ein Kennzeichen."""
    text = " ".join(str(value or "").split())
    year = lambda part: re.fullmatch(r"[\s,;:–-]*(?:19|20)\d\d", part) is not None   # "Steuerbescheid 2024": das Jahr bleibt
    if not any(not year(m.group(0)) for m in KIND_NUMBER.finditer(text)):
        return text
    previous = None
    while previous != text:
        previous, text = text, KIND_NUMBER.sub(lambda m: m.group(0) if year(m.group(0)) else "", text).strip(" ,;:–-/")
    return text


def tidy_kinds(conn: Any) -> int:
    """Bereinigt einmalig die Art schon abgelegter Schreiben (siehe clean_kind). Gibt zurueck, wie viele es waren."""
    done = 0
    for doc_id, kind in conn.execute("SELECT paperless_id, dokumenttyp FROM dokument WHERE dokumenttyp ~ '[0-9]{4}'").fetchall():
        clean = clean_kind(kind)
        if clean != kind:
            conn.execute("UPDATE dokument SET dokumenttyp = %s WHERE paperless_id = %s", (clean, doc_id))
            done += 1
    conn.commit()
    return done


def parse_date(value: str | None) -> date | None:
    """Das Modell liefert mal ISO, mal TT.MM.JJJJ, auch mitten im Satz: beides annehmen, Unsinn verwerfen."""
    return datum.parse(value, anywhere=True)


def _exact(raw: dict[str, Any]) -> str:
    """Die genaue Bezeichnung: art_genau, sonst eine freie Art, die nicht schon eine der festen ist (aeltere Modelle)."""
    exact = clean_kind(raw.get("art_genau"))[:80]
    if exact and exact.lower() not in (name.lower() for name in arten.ARTEN):
        return exact
    kind = clean_kind(raw.get("dokumenttyp"))[:80]
    return kind if kind and kind.lower() not in (name.lower() for name in arten.ARTEN) else ""


class Steckbrief(BaseModel):
    titel: str
    absender: str = ""
    dokumenttyp: str = ""
    art_frei: str = ""   # die genaue Bezeichnung neben der festen Art (core/arten.py)
    kategorie: str = "Sonstiges"
    datum: date | None = None
    betrag_eur: float | None = None
    frist: date | None = None
    kennzeichen: list[dict[str, str]] = Field(default_factory=list)
    schlagworte: list[str] = Field(default_factory=list)
    kurzfassung: str = ""
    handlung: str = ""

    @classmethod
    def from_model_output(cls, raw: dict[str, Any]) -> "Steckbrief":
        category = raw.get("kategorie")
        amount = raw.get("betrag_eur")
        # Die KI haelt gelegentlich eine Konto- oder Vertragsnummer fuer den Betrag. So etwas ist
        # kein Betrag und wuerde die Datenbank sprengen.
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount != amount \
                or abs(amount) >= 100_000_000:
            amount = None
        written = parse_date(raw.get("datum"))
        if written and written > date.today() + timedelta(days=31):   # ein Schreiben aus der Zukunft gibt es nicht
            written = None
        return cls(
            titel=str(raw.get("titel") or "Ohne Titel").strip()[:200],
            absender=str(raw.get("absender") or "").strip(),
            dokumenttyp=arten.normalize(clean_kind(raw.get("dokumenttyp")), str(raw.get("titel") or "")),
            art_frei=_exact(raw),
            kategorie=category if category in kategorien.all_names() else "Sonstiges",
            datum=written,
            betrag_eur=float(amount) if amount is not None else None,
            frist=parse_date(raw.get("frist")),
            kennzeichen=[{"art": str(k.get("art", "")), "wert": str(k.get("wert", ""))}
                         for k in raw.get("kennzeichen") or [] if isinstance(k, dict)],
            schlagworte=[str(s) for s in (raw.get("schlagworte") or [])][:6],
            kurzfassung=str(raw.get("kurzfassung") or "").strip(),
            # ohne ausdrueckliches "noetig" keine Aufgabe: lieber eine zu wenig als Rauschen
            handlung=str(raw.get("handlung") or "").strip()
            if raw.get("handlung_noetig") is True else "",
        )

    def as_text(self) -> str:
        """Kompakte Fassung fuer Suchindex und KI-Kontext."""
        lines = [f"{self.titel} ({self.art_frei or self.dokumenttyp}, {self.kategorie})",
                 f"Absender: {self.absender}"]
        if self.datum:
            lines.append(f"Datum: {self.datum.isoformat()}")
        if self.betrag_eur is not None:
            lines.append(f"Betrag: {self.betrag_eur:.2f} EUR")
        if self.frist:
            lines.append(f"Frist: {self.frist.isoformat()}")
        if self.kennzeichen:
            lines.append("Kennzeichen: " + ", ".join(f"{k['art']} {k['wert']}"
                                                     for k in self.kennzeichen))
        if self.schlagworte:
            lines.append("Schlagworte: " + ", ".join(self.schlagworte))
        lines.append(self.kurzfassung)
        if self.handlung:
            lines.append(f"Zu tun: {self.handlung}")
        return "\n".join(lines)


def chunk_text(text: str, size: int = 1200) -> list[str]:
    """Teilt an Absaetzen in Abschnitte von hoechstens etwa `size` Zeichen."""
    chunks: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        while len(paragraph) > size:  # sehr lange Absaetze hart teilen
            chunks.append(paragraph[:size])
            paragraph = paragraph[size:]
        if current and len(current) + len(paragraph) + 1 > size:
            chunks.append(current)
            current = paragraph
        else:
            current = f"{current} {paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks
