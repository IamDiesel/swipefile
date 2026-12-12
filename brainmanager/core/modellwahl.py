"""Welches lokale Modell welche Aufgabe uebernimmt.

Je Aufgabe gibt es eine Einstellung. Steht sie auf "Voreinstellung", gilt das Modell, das in der
Messung fuer diese Aufgabe am besten abschnitt (docs/modellmessung.md), sofern es auf diesem Rechner
bereitsteht; sonst das Standardmodell. Dasselbe gilt, wenn ein ausdruecklich gewaehltes Modell
gerade nicht erreichbar ist: Die Arbeit bleibt nicht liegen, und an jeder Karte steht, wer sie las.
"""

from __future__ import annotations

from typing import Any

from . import einstellungen

QWEN4 = "llamacpp:qwen4-35b"
# Schluessel -> Titel, Erklaerung, Wunschliste der Voreinstellung (das erste verfuegbare gilt)
TASKS: dict[str, dict[str, Any]] = {
    "briefe": {"titel": "Neue Schreiben",
               "text": "Gescannte und einzeln hochgeladene Schreiben: Steckbrief und Karte. Hier zählt Gründlichkeit mehr als Tempo.",
               "wunsch": [QWEN4]},
    "mails": {"titel": "Mails und Sammelimport",
              "text": "Mails samt Anhängen und ganze Ordner aus dem Import. Hier kommt viel auf einmal; ein kleines Modell hält den Rechner frei.",
              "wunsch": ["ollama:gemma4:e4b"]},
    "vertraege": {"titel": "Verträge erkennen",
                  "text": "Liest Anbieter, Betrag und Rhythmus aus Schreiben und Mails.",
                  "wunsch": []},
    "chat": {"titel": "Gespräch",
             "text": "Das Modell, das im Gespräch vorgewählt ist. Dort kannst du jederzeit ein anderes wählen.",
             "wunsch": [QWEN4]},
}
# Wer nachliest, wenn ein kleines Modell eine Aufgabe vermutete, aber keinen Beleg fand
SECOND = [QWEN4, "llamacpp:qwen3.6-35b-a3b", "llamacpp:gemma4-26b-a4b", "llamacpp:bonsai-2.5-27b"]
IMPORT_BULK = ("ordner", "skript", "nachzug")   # Import-Laeufe, die als Sammelimport zaehlen


def key(task: str) -> str:
    return f"ki.modell.{task}"


def effort_key(task: str) -> str:
    return f"ki.denken.{task}"


def effort(task: str, levels: list[str]) -> str:
    """Die Denkstufe fuer diese Hintergrundaufgabe: deine Wahl, wenn das Modell, das die Aufgabe gerade
    uebernimmt, sie kennt (levels); sonst ohne Nachdenken. Im Gespraech waehlst du die Stufe an der Eingabe."""
    if task not in TASKS or task == "chat":
        return ""
    wanted = einstellungen.get_text(effort_key(task))
    return wanted if wanted in levels and wanted != "aus" else ""


def stored(task: str) -> str:
    """Was du fuer diese Aufgabe gewaehlt hast ("" = Voreinstellung)."""
    return einstellungen.get_text(key(task))


def default(task: str, available: list[str], standard: str) -> str:
    """Die Voreinstellung fuer diese Aufgabe auf diesem Rechner."""
    return next((wish for wish in TASKS.get(task, {}).get("wunsch", []) if wish in available), standard)


def chosen(task: str, available: list[str], standard: str) -> str:
    """Das Modell, das diese Aufgabe jetzt uebernimmt: deine Wahl, wenn es erreichbar ist, sonst die
    Voreinstellung. Aufgaben ohne eigene Einstellung (Stapel trennen, Auftraege) nimmt das Standardmodell."""
    if task not in TASKS:
        return standard
    wanted = stored(task)
    return wanted if wanted in available else default(task, available, standard)


def second(first: str, available: list[str]) -> str:
    """Das grosse Modell fuer die zweite Lesung: das fuer neue Schreiben, wenn es eines der grossen
    ist, sonst das beste erreichbare. "" = keines da."""
    big = [model for model in available if model.startswith("llamacpp:")]
    if first in big:
        return first
    return next((model for model in SECOND if model in big), big[0] if big else "")


def task_for_import(kind: str | None) -> str:
    """Die Aufgabe, zu der ein Dokument aus einem Import-Lauf dieser Art gehoert."""
    if kind == "mail":
        return "mails"
    return "mails" if kind in IMPORT_BULK else "briefe"
