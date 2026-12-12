import os
import time

from brainmanager.core import sicherung


def test_names_and_pruning(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_SICHERUNG_DIR", str(tmp_path))
    good = ["brainmanager-sicherung-2026-12-03_101500.zip", "brainmanager-sicherung-2026-12-03_101500-2.zip",
            "brainmanager-sicherung-2026-12-03_101500-auto.zip", "brainmanager-sicherung-2026-12-03_101500-vorher-3.zip"]
    assert all(sicherung.NAME.match(name) for name in good)
    assert not any(sicherung.NAME.match(name) for name in ("../brainmanager-sicherung-2026-12-03_101500.zip", "brainmanager-sicherung-x.zip", "andere.zip"))
    for day in range(1, 18):
        (tmp_path / f"brainmanager-sicherung-2026-11-{day:02d}_030000-auto.zip").write_bytes(b"x")
    (tmp_path / "brainmanager-sicherung-2026-11-01_120000.zip").write_bytes(b"x")
    assert sicherung.prune(keep=14) == 3
    left = sorted(path.name for path in tmp_path.iterdir())
    assert len([name for name in left if name.endswith("-auto.zip")]) == 14 and "brainmanager-sicherung-2026-11-01_120000.zip" in left
    assert "brainmanager-sicherung-2026-11-03_030000-auto.zip" not in left and "brainmanager-sicherung-2026-11-04_030000-auto.zip" in left


def test_auto_due_follows_the_newest_automatic_backup(tmp_path, monkeypatch):
    monkeypatch.setenv("BM_SICHERUNG_DIR", str(tmp_path))
    assert sicherung.auto_due() is True and sicherung.listing() == []
    path = tmp_path / "brainmanager-sicherung-2026-12-03_030000-auto.zip"
    path.write_bytes(b"kein zip")
    assert sicherung.auto_due() is False
    old = time.time() - 21 * 3600
    os.utime(path, (old, old))
    assert sicherung.auto_due() is True
    assert sicherung.listing()[0]["lesbar"] is False   # eine kaputte Datei wird gezeigt, aber nicht zum Einspielen angeboten


def test_describe_counts_payments_and_cards(tmp_path):
    import json, zipfile
    path = tmp_path / "brainmanager-sicherung-2026-12-03_220000.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"format": 1, "erstellt": "2026-12-03T22:00:00+01:00", "art": "hand",
                                                      "tabellen": {"zahlung": 679, "splitwise_karte": 78, "aufgabe": 400}}))
    out = sicherung.describe(path)
    assert out["zahlungen"] == 679 and out["karten"] == 78 and out["zeilen"] == 1157 and out["tabellen"] == 3
