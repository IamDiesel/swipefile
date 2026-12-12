"""Verdichten statt abschneiden: Passt ein langer Text nicht ins Fenster des Modells, behaelt die App die Saetze,
die zur Frage (oder zum Fokus, den das Modell nennt) am besten passen, im Wortlaut und in ihrer Reihenfolge.
Bewertet wird mit dem Suchmodell (bge-m3, liegt ohnehin auf der Karte) und den Stichwoertern der Frage. Saetze mit
Datum, Betrag oder Frist zaehlen extra: Gerade die gehen bei einer Zusammenfassung verloren oder werden verfaelscht.

Nichts wird umformuliert. Wo Saetze fehlen, steht "…"; ein Kopf sagt, wie viel fehlt und wie das Modell an den Rest
kommt. Ohne Suchmodell (nicht erreichbar) wird nur nach Stichwoertern und festen Angaben bewertet."""
from __future__ import annotations

import math
import re
from typing import Callable

from .search import query_terms

# Ein Satz endet an . ! ? oder einem Zeilenumbruch; Abkuerzungen wie "z. B." oder "Nr. 5" trennen manchmal zu frueh,
# das schadet nicht: Die Stuecke werden nur ausgewaehlt, nicht verstanden.
SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9„\"(])|\n+")
FIXED = re.compile(r"\b\d{1,2}\.\s?\d{1,2}\.(\s?\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b|\d[\d.]*,\d{2}\s?(€|EUR|Euro)|(€|EUR)\s?\d"
                   r"|\b(Frist|fristgerecht|spätestens|spaetestens|bis zum|innerhalb|kündig|kuendig|Widerspruch|Zahlung|Betrag|"
                   r"Beitrag|Aktenzeichen|Vertragsnummer|Versicherungsnummer)", re.IGNORECASE)
EMBED_BATCH = 64
MAX_SENTENCES = 400   # mehr bewertet das Suchmodell nicht (ein Brief mit 400.000 Zeichen): der Rest nur nach Stichwoertern


def sentences(text: str) -> list[str]:
    parts = [" ".join(part.split()) for part in SPLIT.split(text or "")]
    return [part for part in parts if len(part) >= 3]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def scores(parts: list[str], query: str, embed: Callable[[list[str]], list[list[float]]] | None = None) -> list[float]:
    """Je Satz, wie gut er zur Frage passt: Naehe laut Suchmodell (0 bis 1), Stichwoerter (je 0,25) und feste
    Angaben wie Datum, Betrag oder Frist (0,35)."""
    terms = query_terms(query)
    out = [0.25 * sum(1 for term in terms if term in part.lower()) + (0.35 if FIXED.search(part) else 0.0) for part in parts]
    if embed and query.strip() and parts:
        try:
            wanted = embed([query])[0]
            for start in range(0, min(len(parts), MAX_SENTENCES), EMBED_BATCH):
                batch = parts[start:min(start + EMBED_BATCH, MAX_SENTENCES)]
                for n, vector in enumerate(embed(batch)):
                    out[start + n] += _cosine(wanted, vector)
        except Exception:   # Suchmodell nicht erreichbar: dann eben nur Stichwoerter und feste Angaben
            pass
    return out


def condense(text: str, query: str, room: int, embed: Callable[[list[str]], list[list[float]]] | None = None,
             keep_start: int = 2) -> tuple[str, int, int]:
    """Der Text, verdichtet auf hoechstens `room` Zeichen: die besten Saetze im Wortlaut, in ihrer Reihenfolge, Luecken
    als "…". Die ersten `keep_start` Saetze (Absender, Betreff) bleiben immer. Gibt Text, behaltene und alle Saetze zurueck;
    passt der Text schon, kommt er unveraendert."""
    if len(text) <= room:
        n = len(sentences(text))
        return text, n, n
    parts = sentences(text)
    if not parts:
        return text[:room], 0, 0
    rank = scores(parts, query, embed)
    chosen, used = set(range(min(keep_start, len(parts)))), sum(len(parts[n]) + 1 for n in range(min(keep_start, len(parts))))
    for n in sorted(range(len(parts)), key=lambda n: -rank[n]):
        if n in chosen:
            continue
        if used + len(parts[n]) + 3 > room:
            continue
        chosen.add(n)
        used += len(parts[n]) + 3
    out, last = [], -1
    for n in sorted(chosen):
        if n != last + 1:
            out.append("…")
        out.append(parts[n])
        last = n
    if last != len(parts) - 1:
        out.append("…")
    return " ".join(out), len(chosen), len(parts)


def condense_sections(sections: list[tuple[int, str]], query: str, room: int,
                      embed: Callable[[list[str]], list[list[float]]] | None = None) -> tuple[str, int, int, set[int]]:
    """Wie condense, aber ueber die Abschnitte eines Briefs: Die Auswahl steht je Abschnitt ("#7: … Satz … Satz"),
    damit das Modell einen Abschnitt gezielt ganz anfordern kann. Gibt Text, behaltene und alle Saetze sowie die
    Abschnitte mit Auswahl zurueck. Der Anfang des Briefs (Absender, Betreff) bleibt immer."""
    items = [(nr, part) for nr, text in sections for part in sentences(text)]
    if not items:
        return "", 0, 0, set()
    rank = scores([part for _, part in items], query, embed)
    chosen = {0, 1} & set(range(len(items)))
    used = sum(len(items[n][1]) + 3 for n in chosen)
    for n in sorted(range(len(items)), key=lambda n: -rank[n]):
        if n in chosen or used + len(items[n][1]) + 3 > room:
            continue
        chosen.add(n)
        used += len(items[n][1]) + 3
    lines, shown, last = [], set(), -1
    for n in sorted(chosen):
        nr, part = items[n]
        if nr not in shown:
            first_of_section = n == 0 or items[n - 1][0] != nr
            lines.append(f"\n#{nr}: " + ("" if first_of_section else "… ") + part)
            shown.add(nr)
        else:
            lines.append(("… " if n != last + 1 else "") + part)
        last = n
    return " ".join(lines).strip(), len(chosen), len(items), shown
