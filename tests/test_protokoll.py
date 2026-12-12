"""Protokoll der Sammelaenderungen: was festgehalten wird und wie es heisst."""

from brainmanager.core import protokoll


def test_description_names_what_was_done():
    assert protokoll.describe(23, "Hausbau", False, ["Rechnung"], ["Bestellung"]) == (
        "23 Schreiben: dem Vorgang „Hausbau“ zugeordnet; Schlagworte dazu: Rechnung; Schlagworte weg: Bestellung")
    assert protokoll.describe(2, "", True, [], []) == "2 Schreiben: Vorgangs-Vorschlag abgelehnt"
    assert protokoll.describe(1, " ", False, [], []) == "1 Schreiben: ohne Änderung"


def test_nothing_is_recorded_without_affected_letters():
    assert protokoll.record(None, "claude", "egal", []) is None       # fasst die Datenbank gar nicht an
    assert set(protokoll.SOURCES) == {"claude", "chat", "du"}
