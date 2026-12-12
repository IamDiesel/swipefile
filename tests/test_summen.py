"""Summenfragen: was als solche erkannt wird und was das Sprachmodell dazu bekommt."""

from datetime import date

from brainmanager.core import summen

TODAY = date(2026, 12, 2)


def test_sum_questions_are_recognized_with_year_and_topic():
    assert summen.detect("Was habe ich 2026 für Strom bezahlt?", TODAY) == {"jahr": 2026, "worte": ["strom"]}
    assert summen.detect("Wie viel hat mich die Schreinerei letztes Jahr gekostet?", TODAY) == {"jahr": 2025, "worte": ["schreinerei"]}
    assert summen.detect("Wieviel habe ich dieses Jahr an die Stadtwerke gezahlt", TODAY) == {"jahr": 2026, "worte": ["stadtwerke"]}
    assert summen.detect("Summe aller Kosten für Zahnarzt und Apotheke", TODAY) == {"jahr": None, "worte": ["zahnarzt", "apotheke"]}
    assert summen.detect("Wie viel habe ich 2026 gespendet?", TODAY) == {"jahr": 2026, "worte": ["spende"]}


def test_other_questions_are_left_to_the_model():
    for text in ("Wann läuft mein Stromvertrag aus?", "Was kostet die Haftpflicht?", "Wie viel Zeit habe ich noch für den Widerspruch?",
                 "Wie viel habe ich insgesamt bezahlt?", "", "Fasse den Brief der Stadtwerke zusammen", "x" * 400):
        assert summen.detect(text, TODAY) is None, text


def test_model_gets_the_sum_and_is_told_not_to_calculate():
    result = {"jahr": 2026, "worte": ["strom"], "alle_worte": True, "anzahl": 2, "summe_eur": 212.4,
              "posten": [{"dokument_id": 1, "titel": "Abschlag", "absender": "Stadtwerke", "datum": "2026-01-15", "betrag_eur": 106.2, "art": "Rechnung"},
                         {"dokument_id": 2, "titel": "Abschlag", "absender": "Stadtwerke", "datum": None, "betrag_eur": 106.2, "art": "Rechnung"}]}
    text = summen.block(result)
    assert "2 Briefe zu „strom“ im Jahr 2026, Summe 212.40 EUR" in text and "rechne nicht selbst" in text
    assert "- 2026-01-15 | Stadtwerke | Abschlag | 106.20 EUR" in text and "- ohne Datum |" in text
    empty = summen.block({"jahr": None, "worte": ["strom"], "anzahl": 0, "summe_eur": 0, "posten": []})
    assert "keinen Brief mit Betrag" in empty and "nenne keine Summe" in empty
