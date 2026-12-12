import pytest

from brainmanager.core import termine


def test_change_is_cleaned_and_checked():
    out = termine.clean_change({"titel": "  Zahnarzt \n Kontrolle ", "beginn": "2026-12-03T09:30:00", "ort": " Praxis ", "beschreibung": " Karte \n"})
    assert out == {"titel": "Zahnarzt Kontrolle", "ganztaegig": False, "beginn": "2026-12-03T09:30", "ende": "2026-12-03T10:30", "ort": "Praxis", "beschreibung": "Karte"}
    assert termine.clean_change({"titel": "x", "beginn": "2026-12-03T23:30", "ende": "2026-12-04T00:15"})["ende"] == "2026-12-04T00:15"
    days = termine.clean_change({"titel": "Urlaub", "ganztaegig": True, "beginn": "2026-12-15T08:00", "ende": "2026-12-17"})
    assert days["beginn"] == "2026-12-15" and days["ende"] == "2026-12-17"
    assert termine.clean_change({"titel": "Urlaub", "ganztaegig": True, "beginn": "2026-12-15"})["ende"] == "2026-12-15"


@pytest.mark.parametrize("body, message", [
    ({"titel": " ", "beginn": "2026-12-03T09:30"}, "Titel"),
    ({"titel": "x", "beginn": "morgen"}, "kein gültiges Datum"),
    ({"titel": "x", "beginn": "2026-12-03T09:30", "ende": "2026-12-03T09:30"}, "nach dem Beginn"),
    ({"titel": "x", "ganztaegig": True, "beginn": "2026-12-03", "ende": "2026-12-01"}, "vor dem Beginn"),
])
def test_bad_changes_are_refused(body, message):
    with pytest.raises(ValueError, match=message):
        termine.clean_change(body)


def test_public_view_hides_the_technical_fields():
    event = {"id": 7, "adresse": "termin:7", "titel": "Zahnarzt", "beginn": "2026-12-03T09:30", "ende": "", "ganztaegig": False, "ort": "", "beschreibung": "",
             "kalender": "Privat", "kalender_id": "caldav:1", "uid": "abc", "href": "/cal/abc.ics", "etag": '"1"', "serie": False, "stand": "aktiv"}
    view = termine.public(event)
    assert view["aenderbar"] is True and "href" not in view and "etag" not in view and "uid" not in view
    assert termine.public({**event, "serie": True})["aenderbar"] is False and termine.public({**event, "kalender_id": ""})["aenderbar"] is False
    from datetime import date
    assert termine.window(date(2026, 12, 2)) == (date(2026, 1, 1), date(2028, 1, 6))      # das laufende Jahr ist ganz dabei
    assert termine.window(date(2027, 1, 20)) == (date(2026, 11, 21), date(2028, 2, 24))   # im Januar reichen 60 Tage weiter zurueck
