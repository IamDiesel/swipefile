from datetime import date

from brainmanager.core import altbestand


def make(tmp_path):
    steuer = tmp_path / "Steuer"
    (steuer / "2019" / "Belege").mkdir(parents=True)
    (steuer / "Steuer Nadine").mkdir()
    (steuer / "Elster").mkdir()
    (steuer / "2019" / "Belege" / "Spende Verein.pdf").write_bytes(b"%PDF spende")
    (steuer / "2019" / "Bescheid.PDF").write_bytes(b"%PDF bescheid")
    (steuer / "2019" / "Kopie Bescheid.pdf").write_bytes(b"%PDF bescheid")      # gleicher Inhalt
    (steuer / "Steuer Nadine" / "Lohn.pdf").write_bytes(b"%PDF nadine")
    (steuer / "Elster" / "zertifikat.pfx").write_bytes(b"geheim")
    (steuer / "Elster" / "leer.pdf").write_bytes(b"")
    (steuer / "tabelle.xlsx").write_bytes(b"x")
    return steuer


def test_collect_copies_each_file_once_and_leaves_the_rest(tmp_path):
    items, left_out = altbestand.collect([(make(tmp_path), "steuer")], {"steuer nadine"})
    assert sorted(item.source.name for item in items) == ["Bescheid.PDF", "Spende Verein.pdf"]
    assert left_out == {"ausgelassene_ordner": 1, "andere_dateitypen": {".pfx": 1, ".xlsx": 1}, "doppelt": 1, "leer": 1}
    spende = next(item for item in items if "Spende" in item.source.name)
    assert spende.year == 2019 and spende.target_name.startswith("altbestand__steuer__2019__") and spende.target_name.endswith("__Spende Verein.pdf")
    assert altbestand.parse(spende.target_name) == {"hint": "steuer", "year": 2019, "digest": spende.digest}


def test_names_are_safe_and_recognisable():
    item = altbestand.Item(altbestand.Path("C:/x/Über:sicht<2020>?.PDF"), "versicherung", 0, "0123456789ab")
    assert item.target_name == "altbestand__versicherung__0000__0123456789ab__Über_sicht_2020.pdf"
    assert altbestand.parse("2026-11-30_brief.pdf") is None and altbestand.parse(None) is None
    assert altbestand.category_for(item.target_name) == "Versicherung"
    assert altbestand.category_for("altbestand__vermoegen__0000__0123456789ab__x.pdf") is None
    assert altbestand.category_for("brief.pdf") is None


def test_only_old_archive_documents_skip_the_card():
    old = "altbestand__steuer__2019__0123456789ab__Bescheid.pdf"
    undated = "altbestand__steuer__0000__0123456789ab__Bescheid.pdf"
    assert altbestand.archive_only(old, date(2019, 5, 2))
    assert altbestand.archive_only(old, None)                       # kein Datum im Dokument: der Jahresordner zaehlt
    assert altbestand.archive_only(undated, None)                   # weder noch: gilt als alt
    assert not altbestand.archive_only(old, date(2026, 1, 15))      # Ordner 2019, aber Schreiben von 2026: Karte
    assert not altbestand.archive_only("altbestand__steuer__2026__0123456789ab__x.pdf", None)
    assert not altbestand.archive_only("scan_2015.pdf", date(2015, 1, 1))   # normal gescannte alte Briefe bleiben Karten


def test_prepare_files_old_archive_documents_without_asking_the_ai():
    from brainmanager.core import aufgaben

    class Conn:
        def __init__(self): self.sql = []
        def execute(self, sql, params=None):
            self.sql.append((sql, params))
            return type("R", (), {"fetchone": lambda _: ("altbestand__steuer__2019__0123456789ab__Bescheid.pdf", date(2019, 5, 2), "Steuerbescheid 2018")})()
        def commit(self): pass

    def ai(*args, **kwargs):
        raise AssertionError("Für Altbestand darf die KI nicht gefragt werden")

    conn = Conn()
    assert aufgaben.prepare(conn, ai, 77, today=date(2026, 12, 1)) == "abgelegt"
    insert, params = conn.sql[-1]
    assert "'abgelegt'" in insert and params[0] == 77 and params[1] == "Steuerbescheid 2018" and "ohne Karte" in params[2]
