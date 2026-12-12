"""Wie stark die App zu lange Unterlagen fuer ein lokales Modell verdichtet: Stufen aus, 1, 2, 3 und automatisch,
waehlbar im Chat und an der Karte (wie der Denkaufwand), mit Vorgaben in den Einstellungen. Die Erklaerungen stehen
hier, damit Chatleiste, Karte und Einstellungen dieselben Saetze zeigen.

Was die Stufen steuern (verdichten.py, nachschlagen.py, auftrag.chat, empfehlung.discuss):
  aus  nichts verdichten; zu Langes mit Anfang und Abschnittsliste, alte Gespraechsrunden fallen weg
  1    Satzauswahl nach der Frage; kein Fokus, keine Zusammenfassung des Verlaufs
  2    wie 1, dazu Aufklappen und Fokus, wenn das Modell es will; Verlauf im Hintergrund zusammengefasst
  3    bei verdichteten Unterlagen legt das Modell immer erst den Fokus fest (eine Runde mehr); Verlauf frueher zusammengefasst
  auto die App waehlt je Frage
Nachschlagen in anderen Briefen und das Kuerzen als Notbremse (llamacpp.fit) gibt es auf jeder Stufe."""
from __future__ import annotations

import re

from . import einstellungen
from .search import query_terms

LEVELS = ("auto", "aus", "1", "2", "3")
NAMES = {"auto": "Verdichten: automatisch", "aus": "Verdichten: aus", "1": "Verdichten: Stufe 1", "2": "Verdichten: Stufe 2",
         "3": "Verdichten: Stufe 3"}
SHORT = {"auto": "automatisch", "aus": "aus", "1": "Stufe 1 · schnell", "2": "Stufe 2 · ausgewogen", "3": "Stufe 3 · gründlich"}
HELP = {
    "auto": "Die App wählt je Frage: Passt alles ins Fenster des Modells, wird nichts verdichtet. Vage Fragen zu langen "
            "Unterlagen („Was soll ich tun?“) bekommen Stufe 3, sonst gilt Stufe 2. Mit Nachdenken „hoch“ eine Stufe mehr.",
    "aus": "Nichts wird verdichtet. Zu lange Briefe kommen mit ihrem Anfang und einer Liste der übrigen Abschnitte, alte "
           "Gesprächsrunden fallen weg, wenn der Platz fehlt. Am schnellsten, aber der Rest eines langen Briefs fehlt.",
    "1": "Schnell: Aus langen Briefen gehen die Sätze mit, die am besten zu deiner Frage passen, im Wortlaut. Sätze mit "
         "Datum, Betrag oder Frist bleiben bevorzugt. Keine zusätzliche Runde, der Verlauf wird nicht zusammengefasst.",
    "2": "Ausgewogen: wie Stufe 1. Reicht dem Modell die Auswahl nicht, holt es Abschnitte ganz oder lässt nach einem "
         "Fokus neu auswählen; dann dauert es eine Runde länger. Ältere Gesprächsrunden werden im Hintergrund zusammengefasst.",
    "3": "Gründlich: Bei verdichteten Briefen legt das Modell immer zuerst fest, worauf es ankommt (etwa „Fristen, "
         "Beträge“); danach wählt die App die Sätze aus. Immer eine Runde länger. Der Verlauf wird früher "
         "zusammengefasst, damit mehr Wortlaut der Unterlagen ins Fenster passt.",
}
NOTE = "Nachschlagen in anderen Briefen geht auf jeder Stufe. Online-Modelle bekommen keine vollen Briefe; für sie gilt das nicht."

SETTING = {"chat": "ki.verdichten.chat", "karte": "ki.verdichten.karte"}
SUMMARIES = "ki.kurzfassungen"   # Kurzfassungen je Abschnitt sehr langer Briefe (abschnitte.py)
SUMMARY_CHOICES = ("leerlauf", "nachts", "aus")
# Vorgabe seit 10.12.2026 "leerlauf": Der Heim-PC ist nachts meist aus, nachts allein kam keine einzige Kurzfassung zustande.
SUMMARY_HELP = {"leerlauf": "Wenn seit zehn Minuten kein Gespräch lief und sonst nichts zu tun ist, auch tagsüber. Nachts ebenso.",
                "nachts": "Nur nachts (22 bis 7 Uhr), damit tagsüber die Grafikkarte frei bleibt. Ist der Rechner nachts aus, entsteht nichts.",
                "aus": "Keine Kurzfassungen. Bei sehr langen Briefen sieht das Modell dann nur Satzauswahl und Abschnittsanfänge."}

VAGUE = re.compile(r"was soll ich|was muss ich|was tun|worum geht|was steht|zusammenfass|fass\w* (\w+ ){0,3}zusammen|was bedeutet|was hei(ß|ss)t|"
                   r"überblick|ueberblick|erklär|erklaer|was ist (hier|das|damit)|kurz gesagt", re.IGNORECASE)
HIGH_EFFORT = ("high", "xhigh", "max")


def levels() -> list[dict[str, str]]:
    """Die Stufen fuer Auswahllisten, mit Erklaerung (fuer ⓘ und Tooltip)."""
    return [{"wert": level, "name": NAMES[level], "kurz": SHORT[level], "erklaerung": HELP[level]} for level in LEVELS]


def default(where: str) -> str:
    """Die Vorgabe aus den Einstellungen fuer "chat" oder "karte"."""
    value = einstellungen.get_text(SETTING[where], "auto")
    return value if value in LEVELS else "auto"


def chosen(value: str | None, where: str) -> str:
    """Was gilt: die Wahl an der Eingabe, sonst die Vorgabe."""
    return value if value in LEVELS else default(where)


def summaries() -> str:
    value = einstellungen.get_text(SUMMARIES, "leerlauf")
    return value if value in SUMMARY_CHOICES else "leerlauf"


def vague(question: str) -> bool:
    """Eine Frage ohne klares Thema ("Was soll ich hier tun?"): Dann hilft ein Fokus mehr als die Frage selbst."""
    return bool(VAGUE.search(question or "")) or len(query_terms(question or "")) <= 1


def effective(choice: str, *, condensed: bool, question: str = "", effort: str = "") -> str:
    """Die Stufe, die fuer diese Frage gilt. Automatisch: nichts verdichtet -> 1, vage Frage -> 3, sonst 2;
    mit hohem Denkaufwand eine Stufe mehr (hoechstens 3)."""
    if choice in ("aus", "1", "2", "3"):
        return choice
    base = 1 if not condensed else 3 if vague(question) else 2
    if effort in HIGH_EFFORT:
        base = min(3, base + 1)
    return str(base)


def condenses(choice: str) -> bool:
    """Wird ueberhaupt verdichtet? Nur "aus" verdichtet nicht."""
    return choice != "aus"


def focus_allowed(level: str) -> bool:
    return level in ("2", "3")
