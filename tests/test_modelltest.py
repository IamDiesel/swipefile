from datetime import date

from brainmanager.core import modelltest

TODAY = date(2026, 12, 1)
DOCS = [{"id": 2, "titel": "Beitragsrechnung", "kategorie": "Versicherung", "absender": "Nordlicht",
         "datum": "2026-11-05", "text": "Bitte ueberweisen Sie 148,60 EUR bis 15.12.2026."},
        {"id": 3, "titel": "Info", "kategorie": "Sonstiges", "absender": "Verein", "datum": "",
         "text": "Nur zur Information."}]


def good(text, schema, *, instruction):
    if "aktion" in schema["properties"]:
        return {"aktion": "todo", "titel": "148,60 EUR ueberweisen", "begruendung": "Rechnung",
                "beleg": text.split("SCHREIBEN:\n", 1)[1].strip(),   # der Satz, der es verlangt, steht im Schreiben
                "faellig": "2026-12-15", "todo": {"schritte": ["Ueberweisen"]},
                "steuer_vormerken": True, "vormerken": {"steuerjahr": 2026, "hinweis": ""}}
    return {"titel": "Beitragsrechnung | 2026", "absender": "Nordlicht", "kategorie": "Versicherung",
            "dokumenttyp": "Rechnung", "datum": "2026-11-05", "kurzfassung": "Beitrag faellig."}


def broken(text, schema, *, instruction):
    raise TimeoutError("Modell antwortet nicht")


def test_run_collects_results_and_survives_failures():
    lines = []
    results = modelltest.run(["klein", "kaputt"], DOCS,
                             lambda model: good if model == "klein" else broken, TODAY,
                             progress=lines.append)
    # das zweite Schreiben ("Nur zur Information.") verlangt nichts: Daraus wird keine Aufgabe. Was das Modell fuer die
    # Steuer vormerken wollte, bleibt aber vorgemerkt
    assert [row["aktion"] for row in results["klein"]] == ["todo", "vormerken_steuer"]
    assert results["klein"][0]["steuer"] is True and results["klein"][0]["kategorie"] == "Versicherung"
    assert all("TimeoutError" in row["fehler"] for row in results["kaputt"])
    assert len(lines) == 4 and "FEHLER" in lines[-1]


def test_report_shows_models_side_by_side():
    results = modelltest.run(["klein", "kaputt"], DOCS,
                             lambda model: good if model == "klein" else broken, TODAY)
    text = modelltest.report(results, DOCS, TODAY)
    assert "# Modellvergleich vom 01.12.2026" in text
    assert "| klein | 0 | 0 | 0 | 1× todo, 1× vormerken_steuer |" in text and "| kaputt | 0 | 0 | 2 |  |" in text
    assert "## Dokument 2: Beitragsrechnung" in text and "todo + Steuer" in text
    assert "Fehler: TimeoutError" in text
