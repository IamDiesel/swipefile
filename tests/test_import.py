import io
from datetime import date

import pytest
from pypdf import PdfReader

from brainmanager.core import importdienst
from brainmanager.modules.briefe.paperless import parse_task


def test_paths_stay_inside_the_import_folder(tmp_path):
    (tmp_path / "Steuer" / "2019").mkdir(parents=True)
    (tmp_path / "Steuer" / "Bescheid.pdf").write_bytes(b"%PDF")
    (tmp_path / "Steuer" / "tabelle.xlsx").write_bytes(b"x")
    (tmp_path / ".verborgen").mkdir()
    assert importdienst.resolve(tmp_path, "Steuer/2019") == tmp_path / "Steuer" / "2019"
    assert importdienst.resolve(tmp_path, "") == tmp_path
    for bad in ("../", "Steuer/../../etc", "Steuer\\..\\..", "gibtsnicht"):
        with pytest.raises(importdienst.ImportProblem):
            importdienst.resolve(tmp_path, bad)
    assert importdienst.browse(tmp_path) == {"pfad": "", "ordner": [{"name": "Steuer", "pfad": "Steuer"}], "dateien": 0}
    assert importdienst.browse(tmp_path, "Steuer") == {"pfad": "Steuer", "ordner": [{"name": "2019", "pfad": "Steuer/2019"}], "dateien": 1}


def test_names_and_rules():
    assert importdienst.slug("Vermögensbildung & Rente") == "vermoegensbildungren" and importdienst.slug(None) == "import"
    assert importdienst.safe_filename("C:\\Users\\x\\Brief <1>.PDF") == "Brief _1.pdf"
    assert importdienst.safe_filename("../../etc/passwd") == "passwd" and importdienst.safe_filename("") == "dokument"
    assert importdienst.card_rule("ab", 2026) == ("ab", 2026) and importdienst.card_rule("nie", 2026) == ("nie", None)
    for cards, year in (("ab", None), ("ab", 12), ("vielleicht", 2026)):
        with pytest.raises(importdienst.ImportProblem):
            importdienst.card_rule(cards, year)


def test_card_or_archive_only():
    old, new = date(2019, 5, 2), date(2026, 2, 1)
    marked = "altbestand__steuer__2019__0123456789ab__Bescheid.pdf"
    assert importdienst.decide(("immer", None), marked, old) is False
    assert importdienst.decide(("nie", None), "brief.pdf", new) is True
    assert importdienst.decide(("ab", 2026), "brief.pdf", old) is True and importdienst.decide(("ab", 2026), "brief.pdf", new) is False
    assert importdienst.decide(("ab", 2020), marked, None) is True          # ohne Datum zaehlt der Jahresordner
    assert importdienst.decide(("ab", 2026), "brief.pdf", None) is True       # ohne beides gilt es als alt
    # ohne Regel aus der App gilt die aus dem Dateinamen (Import per Skript)
    assert importdienst.decide(None, marked, old) is True and importdienst.decide(("name", None), marked, new) is False
    assert importdienst.decide(None, "brief.pdf", old) is False


def test_paperless_task_answers_old_and_new():
    assert parse_task([]) is None and parse_task({"results": []}) is None
    assert parse_task([{"status": "STARTED"}])["stand"] == "wartet"
    assert parse_task([{"status": "SUCCESS", "result": "Success. New document id 12 created", "related_document": 12}]) == {
        "stand": "fertig", "dokument": 12, "doppelt": None, "meldung": "Success. New document id 12 created"}
    duplicate = parse_task([{"status": "FAILURE", "result": "Not consuming: It is a duplicate of document #7", "duplicate_documents": [{"id": 7}]}])
    assert duplicate["stand"] == "fehler" and duplicate["doppelt"] == 7
    assert parse_task([{"status": "FAILURE", "result": "x.pdf: Not consuming x.pdf: It is a duplicate of Brief (#9)"}])["doppelt"] == 9
    failed = parse_task([{"status": "FAILURE", "result": "File type application/zip not supported"}])
    assert failed["stand"] == "fehler" and failed["doppelt"] is None and "zip" in failed["meldung"]
    new = parse_task({"results": [{"status": "success", "result_data": {"document_id": 31}, "related_document_ids": [31]}]})
    assert new["stand"] == "fertig" and new["dokument"] == 31
    assert parse_task({"results": [{"status": "failure", "result_data": {"duplicate_of": 5}}]})["doppelt"] == 5
    assert parse_task({"results": [{"status": "pending"}]})["stand"] == "wartet"


def test_photos_become_one_document():
    from PIL import Image

    def photo(size):
        out = io.BytesIO()
        Image.new("RGB", size, "white").save(out, "JPEG")
        return out.getvalue()

    pdf = importdienst.images_to_pdf([photo((4000, 3000)), photo((900, 1200)), photo((600, 600))])
    assert pdf.startswith(b"%PDF") and len(PdfReader(io.BytesIO(pdf)).pages) == 3
    with pytest.raises(importdienst.ImportProblem):
        importdienst.images_to_pdf([b"kein bild"])


def test_upload_is_checked_before_it_reaches_paperless():
    sent = []

    class Conn:
        def execute(self, sql, params=None):
            rows = [("abcabcabcabc",)] if sql.startswith("SELECT digest") else [(1,)]
            return type("R", (), {"fetchone": lambda _: rows[0], "__iter__": lambda _: iter([])})()
        def commit(self): pass

    def upload(name, data):
        sent.append(name)
        return "task-1"

    add = lambda name, data, **more: importdienst.add_upload(Conn(), upload, 1, name, data, **more)
    assert add("Brief.PDF", b"%PDF 1")["status"] == "uebergeben" and sent == ["Brief.pdf"]
    assert add("tabelle.xlsx", b"x")["status"] == "abgelehnt" and add("leer.pdf", b"")["status"] == "abgelehnt" and sent == ["Brief.pdf"]

    def broken(name, data):
        raise RuntimeError("Paperless POST: HTTP 503")
    out = importdienst.add_upload(Conn(), broken, 1, "b.pdf", b"%PDF 2")
    assert out["status"] == "abgelehnt" and "503" in out["grund"]


def test_files_from_a_chosen_folder_get_recognisable_names():
    name = importdienst.folder_name("Unterlagen/Steuer/2019/Belege/Spende Verein.PDF", b"%PDF spende", "Steuer")
    assert name.startswith("altbestand__steuer__2019__") and name.endswith("__Spende Verein.pdf")
    from brainmanager.core import altbestand
    assert altbestand.parse(name)["year"] == 2019 and altbestand.category_for(name) == "Steuer"
    assert importdienst.folder_name("Lose.pdf", b"x", None).startswith("altbestand__import__0000__")
    assert importdienst.folder_name("C:\\Ordner\\2024\\a b.jpg", b"x", "Vermögensbildung").startswith("altbestand__vermoegensbildung__2024__")


def test_known_files_are_recognised_by_path_and_size_without_transfer():
    class Conn:
        def execute(self, sql, params=None):
            return [("D:\\Dropbox\\Projekte\\Steuer\\2019\\Bescheid.pdf", 1200), ("Steuer/2026/Lohn.pdf", 800)]
        def commit(self): pass

    files = [{"pfad": "Steuer/2019/Bescheid.pdf", "groesse": 1200},        # frueher per Skript mit vollem Pfad
             {"pfad": "Projekte/Steuer/2026/Lohn.pdf", "groesse": 800},    # diesmal einen Ordner weiter oben gewaehlt
             {"pfad": "Steuer/2019/Bescheid.pdf", "groesse": 999},         # gleicher Name, anderer Inhalt
             {"pfad": "Anderes/Bescheid.pdf", "groesse": 1200},            # gleiche Groesse, anderer Ort
             {"pfad": "euer/2026/Lohn.pdf", "groesse": 800}]               # nur ein Stueck des Ordnernamens
    assert importdienst.known_sources(Conn(), files) == [0, 1]


def test_progress_numbers_of_a_run():
    from datetime import datetime
    row = (7, "skript", "Ordner Steuer", "laeuft", {}, {}, "", datetime(2026, 12, 1, 10, 5), None)
    run = importdienst._run_dict(row, {"extern": 100, "eingelesen": 250, "ausgewertet": 30, "doppelt": 1}, 40.0)
    assert (run["gesamt"], run["eingelesen"], run["erledigt"], run["aktiv"]) == (381, 281, 31, True)
    assert run["rest_sekunden"] == 350 * 40 and run["art_name"] == "Per Skript"
    receiving = importdienst._run_dict((8, "ordner", "Ordner X", "empfaengt", {"erwartet": 50}, {}, "", datetime(2026, 12, 1), None), {"uebergeben": 12}, None)
    assert receiving["gesamt"] == 50 and receiving["angekommen"] == 12 and receiving["aktiv"] and receiving["rest_sekunden"] is None
    done = importdienst._run_dict((9, "upload", "x", "fertig", {}, {}, "", datetime(2026, 12, 1), datetime(2026, 12, 1)), {"ausgewertet": 2}, 40.0)
    assert not done["aktiv"] and done["rest_sekunden"] is None


def test_steps_of_a_file():
    steps = lambda *args: tuple(importdienst.file_steps(*args)[key] for key, _ in importdienst.STEPS)
    assert steps("extern", False, None) == ("laeuft", "wartet", "wartet", "wartet")
    assert steps("uebergeben", True, None) == ("ok", "laeuft", "wartet", "wartet")
    assert steps("eingelesen", True, None) == ("ok", "ok", "wartet", "wartet")
    assert steps("ausgewertet", True, None) == ("ok", "ok", "ok", "laeuft")
    assert steps("ausgewertet", True, "offen") == ("ok", "ok", "ok", "ok")
    assert importdienst.file_steps("ausgewertet", True, "offen")["karte_art"] == "karte"
    assert importdienst.file_steps("ausgewertet", True, "abgelegt")["karte_art"] == "archiv"
    assert steps("abgelehnt", False, None) == ("fehler", "entfaellt", "entfaellt", "entfaellt")   # falscher Dateityp
    assert steps("abgelehnt", True, None) == ("ok", "fehler", "entfaellt", "entfaellt")           # Paperless weist ab
    assert steps("doppelt", True, None)[:2] == ("ok", "entfaellt") and steps("unausgewertet", True, None)[2] == "fehler"


def test_steps_of_a_run():
    def table(status, counts, total, early=0, cards=(0, 0)):
        return {s["schritt"]: (s["stand"], s["fertig"], s["gesamt"], s["fehler"]) for s in importdienst.run_steps(status, counts, total, early, cards)}

    # mitten im Lauf des Skripts: 47 noch nicht in Paperless, 329 warten auf den Steckbrief
    running = table("laeuft", {"extern": 47, "eingelesen": 329, "ausgewertet": 5}, 381, cards=(1, 2))
    assert running == {"uebergabe": ("laeuft", 334, 381, 0), "einlesen": ("laeuft", 334, 381, 0),
                       "steckbrief": ("laeuft", 5, 381, 0), "karte": ("laeuft", 3, 381, 0)}
    # fertig, mit je einem Ausfall an jeder Stelle
    done = table("fertig", {"ausgewertet": 6, "doppelt": 1, "abgelehnt": 2, "unausgewertet": 1, "abgebrochen": 1}, 11, early=1, cards=(2, 4))
    assert done == {"uebergabe": ("fertig", 9, 10, 1), "einlesen": ("fertig", 8, 9, 1),
                    "steckbrief": ("fertig", 6, 7, 1), "karte": ("fertig", 6, 6, 0)}
    assert [s["hinweis"] for s in importdienst.run_steps("fertig", {"ausgewertet": 6, "doppelt": 1}, 7, 0, (2, 4))][1::2] == ["1 schon im Archiv", "2 im Eingang · 4 nur Archiv"]
    assert {v[0] for v in table("vorschau", {"vorschau": 7}, 7).values()} == {"wartet"}
    assert table("empfaengt", {"uebergeben": 12}, 50)["uebergabe"] == ("laeuft", 12, 50, 0)
    # nur Doppelte: Steckbrief und Karten entfallen
    assert table("fertig", {"doppelt": 2}, 2)["steckbrief"][0] == "entfaellt"
