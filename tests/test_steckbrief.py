from datetime import date

from brainmanager.modules.briefe.steckbrief import Steckbrief, chunk_text, parse_date


def test_parse_date_accepts_both_formats():
    assert parse_date("2026-11-12") == date(2026, 11, 12)
    assert parse_date("12.11.2026") == date(2026, 11, 12)
    assert parse_date("bis zum 3.12.2026") == date(2026, 12, 3)


def test_parse_date_rejects_nonsense():
    assert parse_date("") is None
    assert parse_date(None) is None
    assert parse_date("31.02.2026") is None
    assert parse_date("unbekannt") is None


def test_from_model_output_is_forgiving():
    brief = Steckbrief.from_model_output({
        "titel": " Jahresabrechnung Strom ", "kategorie": "Quatsch", "datum": "12.11.2026",
        "betrag_eur": "viel", "frist": "", "kennzeichen": [{"art": "Kundennummer", "wert": 4711},
                                                            "kaputt"],
        "schlagworte": list("abcdefgh"), "kurzfassung": None})
    assert brief.titel == "Jahresabrechnung Strom"
    assert brief.kategorie == "Sonstiges"
    assert brief.datum == date(2026, 11, 12)
    assert brief.betrag_eur is None and brief.frist is None
    assert brief.kennzeichen == [{"art": "Kundennummer", "wert": "4711"}]
    assert len(brief.schlagworte) == 6


def test_as_text_contains_search_terms():
    brief = Steckbrief(titel="Beitragsrechnung", absender="Nordlicht", betrag_eur=148.6,
                       kennzeichen=[{"art": "Vertrag", "wert": "HR-1"}], kurzfassung="Kurz.")
    text = brief.as_text()
    assert "Nordlicht" in text and "148.60 EUR" in text and "HR-1" in text


def test_chunk_text_respects_size_and_keeps_everything():
    text = "\n\n".join(f"Absatz {i} " + "wort " * 60 for i in range(10))
    chunks = chunk_text(text, size=500)
    assert all(len(c) <= 500 for c in chunks)
    assert sum(c.count("Absatz") for c in chunks) == 10


def test_chunk_text_splits_overlong_paragraph():
    chunks = chunk_text("x" * 2500, size=1000)
    assert [len(c) for c in chunks] == [1000, 1000, 500]


def test_safe_name_removes_path_characters():
    from brainmanager.modules.briefe.paperless import safe_name
    assert safe_name('Beitrag 2026/27: "Hausrat" <neu>') == "Beitrag 2026 27 Hausrat neu"
    assert safe_name("  ") == "Unbekannt"
    assert len(safe_name("x" * 200)) == 60


def test_action_only_when_explicitly_needed():
    base = {"titel": "x", "handlung": "Betrag ueberweisen"}
    assert Steckbrief.from_model_output({**base, "handlung_noetig": True}).handlung == "Betrag ueberweisen"
    assert Steckbrief.from_model_output({**base, "handlung_noetig": False}).handlung == ""
    assert Steckbrief.from_model_output(base).handlung == ""


def test_implausible_amount_and_future_date_are_dropped():
    from brainmanager.modules.briefe.steckbrief import Steckbrief
    brief = Steckbrief.from_model_output({"titel": "Depotauszug", "betrag_eur": 4912345678901234, "datum": "2090-01-01", "frist": "2090-01-01"})
    assert brief.betrag_eur is None and brief.datum is None and brief.frist is not None   # ein Rentenbeginn darf in der Zukunft liegen
    assert Steckbrief.from_model_output({"titel": "x", "betrag_eur": 1234.5, "datum": "2019-05-02"}).betrag_eur == 1234.5
    assert Steckbrief.from_model_output({"titel": "x", "betrag_eur": True}).betrag_eur is None
    assert Steckbrief.from_model_output({"titel": "x", "betrag_eur": float("nan")}).betrag_eur is None


def test_numbers_are_taken_out_of_the_kind_of_letter():
    from brainmanager.modules.briefe.steckbrief import clean_kind
    assert clean_kind("Versicherungsschein-Nr. 222005004817") == "Versicherungsschein"
    assert clean_kind("Versicherungsschein-Nr. L 222005004817") == "Versicherungsschein"
    assert clean_kind("Police Nr. 1234 5678 / Nachtrag") == "Police / Nachtrag"
    assert clean_kind("Beitragsrechnung 2026-0815-77") == "Beitragsrechnung"
    assert clean_kind("Nachtrag zum Versicherungsschein / Vorankündigung SEPA-Lastschrifteinzug") == "Nachtrag zum Versicherungsschein / Vorankündigung SEPA-Lastschrifteinzug"
    assert clean_kind("Formular E 101") == "Formular E 101" and clean_kind("Steuerbescheid 2024") == "Steuerbescheid 2024"   # kurze Zahlen und Jahre bleiben
    assert clean_kind("  Rechnung  ") == "Rechnung" and clean_kind(None) == "" and clean_kind("123456") == ""
