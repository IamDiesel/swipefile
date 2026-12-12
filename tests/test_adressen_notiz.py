"""Notizen haben eine Adresse wie jedes andere Artefakt; Gespraeche am Vorgang bekommen ihren Namen aus der ersten Frage."""
from brainmanager.core import adressen, gespraeche


def test_note_addresses_are_recognised():
    assert adressen.parse("notiz:12") == ("notiz", 12)
    assert adressen.find_all("Siehe notiz:12 und brief:412, nicht xnotiz:3.") == ["notiz:12", "brief:412"]
    assert adressen.NAMES["notiz"] == "Notiz" and "notiz" in adressen.KINDS


def test_talk_title_is_one_short_line():
    assert gespraeche._title("  Was ist\nder Stand?  ") == "Was ist der Stand?"
    assert len(gespraeche._title("x" * 500)) == gespraeche.TITLE_CHARS
