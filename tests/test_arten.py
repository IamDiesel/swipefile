from brainmanager.core import arten
from brainmanager.modules.briefe.steckbrief import Steckbrief, schema, instruction


def test_fixed_kinds_stay():
    assert arten.normalize("bescheid") == "Bescheid" and arten.normalize("Beitragsänderung") == "Beitragsänderung"


def test_free_kinds_map():
    cases = {"Lohnsteuerbescheinigung": "Bescheinigung", "Gebührenbescheid": "Bescheid", "Kontoauszug/Rechnungsabschluss": "Abrechnung",
             "Rechnung mit SEPA-Lastschrift-Mandat": "Rechnung", "Nachtrag zum Versicherungsschein / Vorankündigung SEPA-Lastschrifteinzug": "Vertrag",
             "Versicherungsbeitragserhöhung": "Beitragsänderung", "Bestellbestätigung": "Bestätigung", "Mahnschreiben": "Mahnung",
             "Arztbrief": "Befund", "Steckbrief": "Sonstiges", "Versicherungsbrief": "Mitteilung", "Spendenbestätigung": "Bescheinigung",
             "Teilnahme- und Einwilligungserklärung": "Antrag", "Beitragsrechnung": "Rechnung", "Kündigungsbestätigung": "Kündigung"}
    assert {k: arten.normalize(k) for k in cases} == cases


def test_area_uses_title():
    assert arten.normalize("Versicherung", "Beitragsanpassung Hausrat") == "Beitragsänderung"
    assert arten.normalize("Steuer", "Ohne Hinweis") == "Sonstiges" and arten.normalize("", "") == "Sonstiges"


def test_steckbrief_keeps_exact_name():
    base = {"titel": "Lohnsteuer 2025", "absender": "AG", "kategorie": "Steuer"}
    b = Steckbrief.from_model_output({**base, "dokumenttyp": "Bescheinigung", "art_genau": "Lohnsteuerbescheinigung"})
    assert (b.dokumenttyp, b.art_frei) == ("Bescheinigung", "Lohnsteuerbescheinigung") and "(Lohnsteuerbescheinigung, Steuer)" in b.as_text()
    b = Steckbrief.from_model_output({**base, "dokumenttyp": "Zinsbescheinigung"})   # aeltere Modelle ohne Auswahl
    assert (b.dokumenttyp, b.art_frei) == ("Bescheinigung", "Zinsbescheinigung")
    b = Steckbrief.from_model_output({**base, "dokumenttyp": "Rechnung", "art_genau": "rechnung"})
    assert (b.dokumenttyp, b.art_frei) == ("Rechnung", "")


def test_schema_and_instruction():
    assert schema()["properties"]["dokumenttyp"]["enum"] == list(arten.ARTEN) and "art_genau" in schema()["required"]
    assert "- Beitragsänderung:" in instruction() and "{arten}" not in instruction()
