"""Steuerunterlagen: Belegart, Summen, Dateinamen und die Belegliste."""

from brainmanager.core import steuer


def item(**more):
    base = {"id": 1, "dokument_id": 7, "eintrag_id": None, "titel": "Spendenquittung 2026", "absender": "Tierheim e. V.",
            "datum": "2026-03-14", "betrag_eur": 50.0, "betrag_von_dir": False, "quelle": "brief", "kategorie": "Finanzen",
            "kurzfassung": "", "hinweis": "", "art": "Spende", "art_von_dir": False, "erledigt": False, "notiz": "",
            "anhaenge": 0, "status": "abgelegt"}
    return {**base, **more}


def test_kind_is_recognized_from_keywords_and_falls_back():
    assert steuer.classify("Zuwendungsbestätigung", "", "Tierheim") == "Spende"
    assert steuer.classify("Rechnung Heizungswartung", "Rechnung", "Müller Haustechnik") == "Handwerker und Haushalt"
    assert steuer.classify("Beitragsbescheinigung 2026", "", "Allianz Versicherung") == "Versicherung"
    assert steuer.classify("Jahressteuerbescheinigung", "", "Volksbank") == "Kapital und Bank"
    assert steuer.classify("Lohnsteuerbescheinigung 2026") == "Lohn und Arbeit"
    assert steuer.classify("Einkommensteuerbescheid", "Bescheid", "Finanzamt Musterstadt") == "Finanzamt"
    assert steuer.classify("Rezept", None, "Apotheke am Markt") == "Gesundheit"
    assert steuer.classify("Gebührenbescheid Kita Sonnenschein") == "Kinder"
    assert steuer.classify("Irgendein Schreiben", None, "") == steuer.OTHER
    assert steuer.KIND_NAMES[-1] == steuer.OTHER and len(set(steuer.KIND_NAMES)) == len(steuer.KIND_NAMES)


def test_summary_adds_per_kind_and_counts_missing_amounts():
    out = steuer.summary([item(), item(id=2, betrag_eur=25.5, erledigt=True), item(id=3, art="Versicherung", betrag_eur=None)])
    assert out["anzahl"] == 3 and out["erledigt"] == 1
    assert out["arten"] == [{"art": "Spende", "anzahl": 2, "summe_eur": 75.5, "ohne_betrag": 0},
                            {"art": "Versicherung", "anzahl": 1, "summe_eur": 0.0, "ohne_betrag": 1}]
    assert steuer.summary([]) == {"anzahl": 0, "erledigt": 0, "arten": []}


def test_file_names_are_safe_on_every_system():
    assert steuer.file_stem('2026-03-14 Tierheim e. V. - Quittung: "Spende" <2026>?') == "2026-03-14 Tierheim e. V. - Quittung Spende 2026"
    assert steuer.file_stem("../../etc/passwd") == "etc passwd"
    assert steuer.file_stem("a\r\nb\tc") == "a b c" and steuer.file_stem("...") == "Beleg" and steuer.file_stem("") == "Beleg"
    assert len(steuer.file_stem("x" * 300)) == 90 and not steuer.file_stem("Titel mit Punkt am Ende. ").endswith((".", " "))


def test_listing_opens_in_excel_with_umlauts_and_decimal_commas():
    files = [{"beleg": 1, "ordner": "Spende", "name": "2026-03-14 Tierheim - Quittung.pdf"}]
    raw = steuer.listing([item(hinweis="Als Sonderausgabe; Zeile 5", notiz='sagt "Danke"')], files)
    assert raw.startswith(b"\xef\xbb\xbf")                                  # Kennung, an der Excel UTF-8 erkennt
    lines = raw.decode("utf-8-sig").split("\r\n")
    assert lines[0].startswith("Datum;Absender;Titel;Belegart;Betrag EUR;In der Erklärung eingetragen")
    assert lines[1] == ('14.03.2026;Tierheim e. V.;Spendenquittung 2026;Spende;50,00;nein;"Als Sonderausgabe; Zeile 5";'
                        '"sagt ""Danke""";Spende/2026-03-14 Tierheim - Quittung.pdf')
    assert ";;" in steuer.listing([item(betrag_eur=None, datum=None)], []).decode("utf-8-sig").split("\r\n")[1]


def test_context_lists_receipts_for_the_chat():
    text = steuer.context([item(hinweis="Sonderausgabe"), item(id=2, betrag_eur=None, erledigt=True, titel="Beitrag")], 2026)
    assert "STEUERUNTERLAGEN 2026 (2 vorgemerkt)" in text and "nur auf diese Unterlagen" in text
    assert "2026-03-14 | Tierheim e. V. | Spendenquittung 2026 | Spende | 50,00 EUR | offen | Hinweis: Sonderausgabe" in text
    assert "Beitrag | Spende | Betrag unbekannt | eingetragen" in text
    assert "noch nichts vorgemerkt" in steuer.context([], 2025)
    assert "(und 5 weitere)" in steuer.context([item(id=n) for n in range(65)], 2026)


def test_folder_is_shown_as_on_the_users_machine(monkeypatch):
    monkeypatch.setenv("BM_EXPORT_HOST", "D:/Dokumente/Steuer/")
    assert steuer.shown_folder(2026) == "D:/Dokumente/Steuer/Steuer 2026"
    monkeypatch.setenv("BM_EXPORT_HOST", r"D:\Dokumente\Steuer")
    assert steuer.shown_folder(2026) == r"D:\Dokumente\Steuer\Steuer 2026"
    monkeypatch.delenv("BM_EXPORT_HOST")
    assert steuer.shown_folder(2026) == "Steuer 2026" and steuer.tag(2026) == "Steuer 2026"
