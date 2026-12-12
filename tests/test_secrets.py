from brainmanager.core import secrets

KEY = "sk-ant-api03-" + "A1b2C3d4" * 6


def setup(monkeypatch, tmp_path):
    drop, store = tmp_path / "ablage", tmp_path / "lokal" / "key"
    drop.mkdir()
    monkeypatch.setenv("BM_KEY_DROP", str(drop))
    monkeypatch.setenv("BM_SECRET_STORE", str(store))
    return drop, store


def test_key_is_taken_over_and_removed_from_drop(monkeypatch, tmp_path):
    drop, store = setup(monkeypatch, tmp_path)
    file = drop / "claude-schluessel.txt"
    file.write_text(f"  mein key:\n{KEY}\n")
    assert secrets.import_dropped_key() is True
    assert secrets.stored_key() == KEY
    assert KEY not in file.read_text() and "uebernommen" in file.read_text()
    assert secrets.import_dropped_key() is False          # zweiter Lauf findet nichts mehr


def test_file_without_key_is_left_alone(monkeypatch, tmp_path):
    drop, store = setup(monkeypatch, tmp_path)
    file = drop / "notiz.txt"
    file.write_text("hier steht kein Schluessel")
    assert secrets.import_dropped_key() is False
    assert file.read_text() == "hier steht kein Schluessel" and secrets.stored_key() == ""


def test_missing_folder_is_fine(monkeypatch, tmp_path):
    monkeypatch.setenv("BM_KEY_DROP", str(tmp_path / "gibt-es-nicht"))
    monkeypatch.setenv("BM_SECRET_STORE", str(tmp_path / "key"))
    assert secrets.import_dropped_key() is False and secrets.stored_key() == ""
