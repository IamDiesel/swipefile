from pypdf import PdfReader, PdfWriter

from brainmanager.modules.briefe.splitter import (ai_decider, is_blank, plan_parts,
                                                   write_parts)

LETTER_A1 = "Stadtwerke Musterstadt GmbH\nJahresabrechnung Strom 2026\nSehr geehrter Herr Mustermann, " * 3
LETTER_A2 = "Seite 2 von 2\nZaehlerstand alt 1234 neu 5678, Verbrauch in kWh " * 3
LETTER_B = "Allianz Versicherung\nBeitragsrechnung Hausrat\nSehr geehrter Kunde, anbei " * 3
LETTER_C = "Finanzamt Musterstadt\nEinkommensteuerbescheid fuer 2025 Festsetzung " * 3


def decider(new_doc, confidence):
    return lambda prev, nxt: (new_doc, confidence, "Test")


def test_blank_detection():
    assert is_blank("  \n . ")
    assert is_blank('en et EN m Te om" Fs z = rn. a mar An Yee')  # Rauschen einer Leerseite
    assert is_blank('= a) u "KTE - % rh Fa A re poe N = i u Le Rt rn Tg: u GEnel u m gem')
    assert not is_blank(LETTER_B)


def test_page_numbering_wins_over_ai():
    # KI wuerde schneiden, die Seitenzaehlung sagt: gehoert zusammen
    parts, boundaries, blank = plan_parts([LETTER_A1, LETTER_A2], decider(True, 0.99))
    assert [p.pages for p in parts] == [[0, 1]]
    assert not parts[0].needs_review
    assert blank == []


def test_duplex_blank_backs_are_dropped():
    texts = [LETTER_A1, "", LETTER_B, " ", LETTER_C, ""]
    parts, _, blank = plan_parts(texts, decider(True, 0.9))
    assert [p.pages for p in parts] == [[0], [2], [4]]
    assert blank == [1, 3, 5]
    assert not any(p.needs_review for p in parts)


def test_unsure_cut_marks_both_sides():
    parts, _, _ = plan_parts([LETTER_A1, LETTER_B], decider(True, 0.4))
    assert [p.pages for p in parts] == [[0], [1]]
    assert all(p.needs_review for p in parts)


def test_unsure_continuation_marks_part():
    parts, _, _ = plan_parts([LETTER_A1, LETTER_B], decider(False, 0.4))
    assert [p.pages for p in parts] == [[0, 1]]
    assert parts[0].needs_review


def test_all_blank_stack():
    parts, boundaries, blank = plan_parts(["", " "], decider(True, 1.0))
    assert parts == [] and boundaries == [] and blank == [0, 1]


def test_ai_decider_clamps_confidence():
    decide = ai_decider(lambda text, schema, *, instruction:
                        {"neues_dokument": True, "sicherheit": 7, "grund": "x"})
    assert decide("a", "b") == (True, 1.0, "x")


def test_write_parts(tmp_path):
    stack = tmp_path / "stapel.pdf"
    writer = PdfWriter()
    for _ in range(4):
        writer.add_blank_page(width=595, height=842)
    with stack.open("wb") as handle:
        writer.write(handle)
    parts, _, _ = plan_parts([LETTER_A1, LETTER_A2, "", LETTER_B], decider(True, 0.9))
    write_parts(stack, parts, tmp_path / "teile", prefix="t")
    assert [len(PdfReader(p.file).pages) for p in parts] == [2, 1]


def test_duplex_never_cuts_before_back_side():
    # KI will ueberall schneiden; Rueckseiten (Index 1, 3) bleiben beim Blatt
    texts = [LETTER_A1, LETTER_B, LETTER_C, LETTER_A2]
    parts, boundaries, _ = plan_parts(texts, decider(True, 1.0), duplex=True)
    assert [p.pages for p in parts] == [[0, 1], [2, 3]]
    assert boundaries[0].reason.startswith("Rückseite")


def test_duplex_blank_back_then_new_sheet_is_judged():
    texts = [LETTER_A1, "", LETTER_B, ""]
    parts, _, _ = plan_parts(texts, decider(True, 1.0), duplex=True)
    assert [p.pages for p in parts] == [[0], [2]]


# ---- Seitenzaehlung in vielen Schreibweisen -------------------------------------------------

def test_page_marks_in_their_usual_spellings():
    from brainmanager.modules.briefe.splitter import page_mark
    assert page_mark("Text\nSeite 2 von 3\n") == (2, 3)
    assert page_mark("Seite2von3") == (2, 3) and page_mark("Seite: 2 / 3") == (2, 3) and page_mark("Seite 2/3") == (2, 3)
    assert page_mark("Blatt 3 von 4") == (3, 4) and page_mark("Page 2 of 5") == (2, 5) and page_mark("S. 2/3 der Mitteilung") == (2, 3)
    assert page_mark("100910316 S00000073 P0005-0008 mhplus") == (5, 8)          # Kennung der Druckstrasse
    assert page_mark("Text\n- 2 -\nmehr Text") == (2, None) and page_mark("oben\nSeite 3\nunten") == (3, None)
    assert page_mark("Rechnung S. 12/2026 vom Januar") is None                  # ein Datum, keine Seitenzahl
    assert page_mark("Seite 5 von 3") is None and page_mark("siehe Seite 1\n") is None and page_mark("- 1 -") is None
    assert page_mark("Betrag 2/3 der Summe, Telefon 0711 123") is None


def test_mailing_marks_keep_a_letter_together_even_when_the_ai_would_cut():
    cut = decider(True, 0.95)
    first = "100910316 S00000073 P0001-0004 " + LETTER_A1
    info = "S00000073 100910316 Informationen zur freiwilligen Versicherung in der gesetzlichen Krankenversicherung und weitere Hinweise"
    last = "100910316 S00000073 P0004-0004 mhplus Informationen zur Beitragsberechnung für freiwillig versicherte Mitglieder"
    parts, boundaries, _ = plan_parts([first, info, last, LETTER_B], cut)
    assert [p.pages for p in parts] == [[0, 1, 2], [3]]
    assert "Seite 1 von 4" in boundaries[0].reason and boundaries[1].reason.startswith("Seitenzählung: Seite 4 von 4")
    assert boundaries[0].confidence >= 0.75 and boundaries[2].new_document     # der fremde Brief wird weiter von der KI beurteilt


def test_duplex_uses_the_front_page_mark_when_the_back_is_noise():
    noise = "nanotilsmeotni woes arena aria metallia irre spats eoe tnie sgnu rehc"   # durchscheinende Rueckseite
    front = "Seite 1 von 2 " + LETTER_A1
    nxt = "Erhebung und Fälligkeit der Beiträge nach den Grundsätzen für freiwillig versicherte Mitglieder der Krankenkasse"
    parts, boundaries, blank = plan_parts([front, noise, nxt, ""], decider(True, 0.95), duplex=True)
    assert [p.pages for p in parts] == [[0, 1, 2]] and blank == [3]
    assert boundaries[1].reason.startswith("Zuletzt war Seite 1 von 2 zu sehen")


def test_a_page_count_carries_over_pages_without_a_readable_mark():
    noise = "nanotilsmeotni woes arena aria metallia irre spats eoe tnie sgnu rehc"
    def sheet(n):
        return f"Informationsblatt Nummer {n} mit Erläuterungen zur Mitgliedschaft und zu den Beiträgen der freiwillig Versicherten"
    texts = ["100910316 S00000073 P0005-0008 " + LETTER_A1, "", sheet(6), noise, sheet(7), noise, "P0008-0008 " + sheet(8), sheet(9), LETTER_B, ""]
    parts, boundaries, _ = plan_parts(texts, decider(True, 0.95), duplex=True)
    assert [p.pages for p in parts] == [[0, 2, 3, 4, 5, 6, 7], [8]]       # bis Seite 8 von 8 ein Schreiben, der naechste Brief ist neu
    assert boundaries[2].reason.startswith("Zuletzt war Seite 5 von 8")   # vor dem dritten Blatt, dessen Rueckseite davor nur durchscheint
    # fehlen die letzten Seiten, haelt die Zaehlung nicht ewig: danach entscheidet wieder die KI
    lost = ["Seite 1 von 2 " + LETTER_A1, sheet(1), sheet(2), LETTER_B]
    parts, _, _ = plan_parts(lost, decider(True, 0.95))
    assert [p.pages for p in parts] == [[0, 1], [2], [3]]


def test_an_annex_is_only_a_guess_and_stays_below_the_threshold():
    parts, boundaries, _ = plan_parts([LETTER_A1, "Anlage 7 Teilnahmeerklärung zum Vertrag über die hausarztzentrierte Versorgung in Baden"], decider(True, 0.95))
    assert [p.pages for p in parts] == [[0, 1]] and boundaries[0].confidence < 0.75 and parts[0].needs_review
