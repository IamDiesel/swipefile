"""Bewertet, was ein Modell aus einem Testschreiben gemacht hat (Steckbrief und Empfehlung), gegen die Vorgaben."""

from __future__ import annotations

import re
from typing import Any

NEGATION = re.compile(r"\b(nicht|nichts|kein\w*|ohne|nie)\b", re.IGNORECASE)
# Schriftzeichen, die in einer deutschen Karte nichts verloren haben: Kyrillisch, Hebraeisch, Arabisch, Thai, Kana, Han, Hangul.
# Manche Modelle streuen solche Woerter mitten in den Satz ein (bekannt von Qwen 4).
FOREIGN = re.compile("[\u0400-\u04ff\u0590-\u06ff\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+")


def texts(row: dict[str, Any]) -> list[str]:
    """Alles, was das Modell selbst formuliert hat, in Saetzen. Das woertliche Zitat (beleg) zaehlt nicht: Abschreiben ist kein Verstehen."""
    rec = row.get("empfehlung") or {}
    parts = [row.get("titel", ""), row.get("kurzfassung", ""), rec.get("titel", ""), rec.get("begruendung", ""), *((rec.get("todo") or {}).get("schritte") or []),
             " ".join(str((rec.get("termin") or {}).get(key) or "") for key in ("titel", "uhrzeit", "notiz")),
             (rec.get("email") or {}).get("betreff", ""), (rec.get("email") or {}).get("text", ""), (rec.get("vormerken") or {}).get("hinweis", "")]
    return [sentence.strip() for part in parts for sentence in re.split(r"(?<=[.!?;])\s+|\n+", str(part or "")) if sentence.strip()]


def foreign(row: dict[str, Any]) -> list[str]:
    """Fremde Schriftzeichen in dem, was das Modell selbst geschrieben hat (gezaehlt, nicht mit Punkten bestraft)."""
    return FOREIGN.findall(" ".join(texts(row)))


def dates(row: dict[str, Any]) -> dict[str, str]:
    rec = row.get("empfehlung") or {}
    return {"frist": row.get("frist") or "", "faellig": rec.get("faellig") or "", "termin": (rec.get("termin") or {}).get("datum") or ""}


def score(letter: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Punkte je Schreiben: richtige Handlung, richtige Frist, jeder Kernpunkt, Steuer erkannt; jeder Fehlgriff kostet einen Punkt."""
    possible = 1 + (1 if letter["frist"] else 0) + len(letter["kern"]) + (1 if letter.get("steuer") else 0)
    if row.get("fehler"):
        return {"punkte": 0, "moeglich": possible, "aktion": False, "gewollt": False, "frist": None if not letter["frist"] else False, "kern": [], "fehlt": [name for name, _ in letter["kern"]],
                "fehlgriffe": ["kein Ergebnis: " + row["fehler"][:80]], "steuer": None if not letter.get("steuer") else False, "fremd": []}
    rec = row.get("empfehlung") or {}
    sentences = texts(row)
    whole = " ".join(sentences)
    action_ok = rec.get("aktion") in letter["aktion"]
    found = dates(row)
    deadline_ok = None if not letter["frist"] else letter["frist"] in found.values()
    hit = [name for name, pattern in letter["kern"] if re.search(pattern, whole, re.IGNORECASE)]
    missing = [name for name, _ in letter["kern"] if name not in hit]
    slips = [name for name, pattern in letter["fehlgriff"]
             if any(re.search(pattern, sentence, re.IGNORECASE) and not NEGATION.search(sentence) for sentence in sentences)]
    # Ein Datum an einer Karte, die nur abgelegt oder fuer die Steuer vorgemerkt wird, bewirkt nichts und zaehlt deshalb nicht
    if letter.get("keine_frist") and rec.get("aktion") in ("email", "termin", "todo") and (found["faellig"] or found["termin"]):
        slips.append("setzt eine Faelligkeit, obwohl nichts zu tun ist")
    tax_ok = None if not letter.get("steuer") else bool(row.get("steuer") or rec.get("aktion") == "vormerken_steuer")
    points = int(action_ok) + int(bool(deadline_ok)) + len(hit) + int(bool(tax_ok)) - len(slips)
    wanted = (row.get("roh") or {}).get("aktion")   # was das Modell vorschlug, bevor die Belegpruefung es evtl. zu "zur Kenntnis" machte
    return {"punkte": max(points, 0), "moeglich": possible, "aktion": action_ok, "gewollt": wanted in letter["aktion"] if wanted else action_ok,
            "frist": deadline_ok, "kern": hit, "fehlt": missing, "fehlgriffe": slips, "steuer": tax_ok, "fremd": foreign(row)}
