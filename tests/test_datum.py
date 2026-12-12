from datetime import date

from brainmanager.core import datum


def test_one_reader_for_every_way_dates_are_written():
    assert datum.parse("2026-12-16") == datum.parse("16.12.2026") == datum.parse("16.12.2026, 08:40 Uhr") == date(2026, 12, 16)
    assert datum.parse("2026-12-16T08:40") == date(2026, 12, 16) and datum.parse(date(2026, 1, 2)) == date(2026, 1, 2)
    assert datum.parse("bis zum 3.12.2026") is None and datum.parse("bis zum 3.12.2026", anywhere=True) == date(2026, 12, 3)
    assert datum.parse("31.02.2026") is None and datum.parse("bald") is None and datum.parse(None) is None
    assert datum.iso("16.12.2026, 08:40 Uhr") == "2026-12-16" and datum.iso("Unsinn") == ""
    assert datum.parse_bank("02.12.26") == datum.parse_bank("20261202") == datum.parse_bank("02/12/2026") == date(2026, 12, 2)
    assert datum.parse_bank("2026-12-02T00:00:00") == date(2026, 12, 2) and datum.parse_bank("bald") is None
