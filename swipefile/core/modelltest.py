"""Modellvergleich: dieselben Dokumente mit mehreren lokalen Modellen auswerten.

Fuer jedes Modell entstehen zu jedem Dokument Steckbrief und Handlungsempfehlung, genau wie im
Normalbetrieb. Gespeichert wird nichts in Archiv oder Aufgaben; das Ergebnis ist nur ein Bericht,
an dem du Qualitaet und Tempo nebeneinander siehst.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Callable

from ..modules.briefe.steckbrief import Steckbrief, instruction, schema
from . import empfehlung

Extract = Callable[..., dict]


def evaluate(extract: Extract, document: dict, today: date,
             clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    """Ein Dokument mit einem Modell: Steckbrief, Empfehlung, Dauer; Fehler werden festgehalten."""
    row: dict[str, Any] = {"dokument": document["id"], "fehler": ""}
    start = clock()
    try:
        brief = Steckbrief.from_model_output(
            extract(document["text"][:12000], schema(), instruction=instruction()))
        row.update(kategorie=brief.kategorie, titel=brief.titel, absender=brief.absender,
                   datum=brief.datum.isoformat() if brief.datum else "",
                   frist=brief.frist.isoformat() if brief.frist else "",
                   kurzfassung=brief.kurzfassung)
        row["sek_steckbrief"] = round(clock() - start, 1)
        middle = clock()
        rec = empfehlung.recommend(extract, document["text"], brief.as_text(), today=today)
        row.update(aktion=rec["aktion"], aufgabe=rec["titel"], begruendung=rec["begruendung"],
                   steuer=empfehlung.also_tax(rec), empfehlung=rec)
        row["sek_empfehlung"] = round(clock() - middle, 1)
    except Exception as exc:  # ein Ausfall soll den Vergleich nicht abbrechen
        row["fehler"] = f"{type(exc).__name__}: {exc}"[:300]
    row["sek"] = round(clock() - start, 1)
    return row


def run(models: list[str], documents: list[dict], make_extract: Callable[[str], Extract],
        today: date, progress: Callable[[str], None] = lambda line: None) -> dict[str, list[dict]]:
    results: dict[str, list[dict]] = {}
    for model in models:
        extract = make_extract(model)
        results[model] = []
        for document in documents:
            row = evaluate(extract, document, today)
            results[model].append(row)
            progress(f"{model} | Dokument {document['id']} | {row['sek']} s"
                     + (f" | FEHLER {row['fehler']}" if row["fehler"] else
                        f" | {row.get('kategorie')} | {row.get('aktion')}"))
    return results


def _cell(value: Any) -> str:
    return str(value if value not in (None, "") else "–").replace("|", "/").replace("\n", " ")


def report(results: dict[str, list[dict]], documents: list[dict], today: date) -> str:
    """Bericht in Markdown: Ueberblick je Modell, dann jedes Dokument im Direktvergleich."""
    lines = [f"# Modellvergleich vom {today:%d.%m.%Y}", "",
             f"{len(documents)} Dokumente, {len(results)} Modelle. Zeiten in Sekunden je Dokument "
             "(Steckbrief plus Empfehlung).", "",
             "## Überblick", "", "| Modell | Ø Sekunden | längstes | Fehler | Aktionen |",
             "| --- | --- | --- | --- | --- |"]
    for model, rows in results.items():
        times = [row["sek"] for row in rows] or [0]
        actions: dict[str, int] = {}
        for row in rows:
            if not row["fehler"]:
                actions[row["aktion"]] = actions.get(row["aktion"], 0) + 1
        lines.append(f"| {model} | {sum(times) / len(times):.0f} | {max(times):.0f} | "
                     f"{sum(1 for row in rows if row['fehler'])} | "
                     + ", ".join(f"{count}× {name}" for name, count in sorted(actions.items()))
                     + " |")
    for document in documents:
        lines += ["", f"## Dokument {document['id']}: {_cell(document.get('titel'))}", "",
                  f"Bisher im Archiv: {_cell(document.get('kategorie'))}, "
                  f"{_cell(document.get('absender'))}, {_cell(document.get('datum'))}", "",
                  "| Modell | Kategorie | Absender | Datum | Titel | Aktion | Aufgabe | s |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        details = []
        for model, rows in results.items():
            row = next(r for r in rows if r["dokument"] == document["id"])
            if row["fehler"]:
                lines.append(f"| {model} | Fehler: {_cell(row['fehler'])} | | | | | | {row['sek']} |")
                continue
            action = row["aktion"] + (" + Steuer" if row["steuer"] else "")
            lines.append(f"| {model} | {_cell(row['kategorie'])} | {_cell(row['absender'])} | "
                         f"{_cell(row['datum'])} | {_cell(row['titel'])} | {action} | "
                         f"{_cell(row['aufgabe'])} | {row['sek']} |")
            details.append(f"- **{model}:** {_cell(row['kurzfassung'])} "
                           f"Begründung: {_cell(row['begruendung'])}")
        lines += ["", *details]
    return "\n".join(lines) + "\n"
