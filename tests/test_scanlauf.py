import io

from PIL import Image
from pypdf import PdfReader, PdfWriter

from brainmanager.core import scanlauf

LETTER = "Sehr geehrter Herr Mustermann, hiermit erhalten Sie Ihre Abrechnung für das Jahr."


def stack(tmp_path, shades):
    """Ein gescannter Stapel: je Seite ein Bild; der Grauwert sagt der falschen Texterkennung, welche Seite es ist."""
    writer = PdfWriter()
    for shade in shades:
        page = io.BytesIO()
        Image.new("L", (240, 340), shade).save(page, "PDF", resolution=72)
        writer.add_page(PdfReader(page).pages[0])
    path = tmp_path / "stapel.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def shade_of(image: bytes) -> int:
    return Image.open(io.BytesIO(image)).convert("L").getpixel((5, 5))


def test_upside_down_page_is_read_again_instead_of_dropped():
    seen = []

    def ocr(image):   # die erste Lesung findet nichts, die gedrehte den Text
        seen.append(1)
        return "9YI9MIpEelSs usghiD uSy>Hpunad yangqaßge pımMOn SsIpEels" if len(seen) == 1 else LETTER
    assert scanlauf.page_text(_jpeg(), ocr) == (LETTER, True)                 # Buchstabensalat ist keine Lesung
    assert scanlauf.page_text(_jpeg(), lambda image: LETTER) == (LETTER, False)
    assert scanlauf.page_text(_jpeg(), lambda image: "") == ("", False)       # wirklich leer


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("L", (60, 80), 200).save(out, "JPEG")
    return out.getvalue()


def test_pages_are_read_and_get_a_preview(tmp_path):
    texts = {10: LETTER + " Das ist die Rechnung Nummer eins", 120: "", 230: LETTER + " Das ist Seite 2 von 2"}
    progress = []
    out = scanlauf.read_pages(stack(tmp_path, [10, 120, 230]), tmp_path / "lauf",
                              ocr=lambda image: texts[min(texts, key=lambda shade: abs(shade - shade_of(image)))],
                              progress=lambda done, total: progress.append((done, total)))
    assert out[0].endswith("eins") and out[1] == "" and out[2].endswith("Seite 2 von 2")
    assert progress[-1] == (3, 3) and sorted(p.name for p in (tmp_path / "lauf").glob("*.jpg")) == ["seite-001.jpg", "seite-002.jpg", "seite-003.jpg"]


def test_plan_asks_only_where_the_ai_is_unsure():
    texts = [LETTER + " A", LETTER + " A2", "", LETTER + " B", LETTER + " C"]
    answers = iter([(False, 0.9, "geht weiter"), (True, 0.5, "anderes Thema?"), (True, 0.95, "neuer Briefkopf")])
    plan = scanlauf.make_plan(texts, lambda prev, nxt: next(answers), duplex=False)
    assert plan["leer"] == [2] and plan["inhalt"] == [0, 1, 3, 4]
    assert [(b["seite"], b["davor"], b["neu"]) for b in plan["grenzen"]] == [(1, 0, False), (3, 1, True), (4, 3, True)]
    assert [q["seite"] for q in scanlauf.questions(plan)] == [3]                 # nur die unsichere Stelle
    assert scanlauf.parts_of(plan) == [[0, 1], [3], [4]]                         # vorlaeufig gilt das Urteil der KI
    scanlauf.decide(plan, {3: False})                                            # du sagst: gehoert zusammen
    assert scanlauf.questions(plan) == [] and scanlauf.parts_of(plan) == [[0, 1, 3], [4]]


def test_duplex_never_cuts_before_a_back_page():
    texts = [LETTER + " vorne", LETTER + " hinten", LETTER + " neues Blatt"]
    asked = []
    plan = scanlauf.make_plan(texts, lambda prev, nxt: asked.append(1) or (True, 0.9, "neu"), duplex=True)
    assert len(asked) == 1 and scanlauf.parts_of(plan) == [[0, 1], [2]] and scanlauf.questions(plan) == []


def test_parts_are_written_as_single_documents(tmp_path):
    files = scanlauf.write_parts(stack(tmp_path, [10, 120, 230]), [[0, 1], [2]], "2026-12-01 Lauf 7")
    assert [name for name, _ in files] == ["Scan 2026-12-01 Lauf 7 Teil 01.pdf", "Scan 2026-12-01 Lauf 7 Teil 02.pdf"]
    assert [len(PdfReader(io.BytesIO(data)).pages) for _, data in files] == [2, 1]


# ---- Die Trennung pruefen: verbinden, trennen, Seiten weglassen -----------------------------

def _plan():
    texts = [LETTER + " A", LETTER + " A2", "", LETTER + " B", LETTER + " C"]
    answers = iter([(False, 0.9, "geht weiter"), (True, 0.95, "neuer Briefkopf"), (True, 0.95, "neuer Briefkopf")])
    return scanlauf.make_plan(texts, lambda prev, nxt: next(answers), duplex=False)


def test_review_lists_every_page_with_the_ai_verdict():
    pages = scanlauf.review(_plan(), 5)
    assert [(p["seite"], p["leer"], p["neu"]) for p in pages] == [(1, False, True), (2, False, False), (3, True, False), (4, False, True), (5, False, True)]
    assert pages[0]["ki"] is None and pages[3]["ki"] == {"neu": True, "sicherheit": 0.95, "grund": "neuer Briefkopf"}


def test_your_arrangement_replaces_the_ai_cuts():
    plan = scanlauf.arrange(_plan(), cuts={1}, dropped=set(), kept_blank=set())      # nur vor Seite 2 trennen
    assert scanlauf.parts_of(plan) == [[0], [1, 3, 4]] and scanlauf.questions(plan) == []
    plan = scanlauf.arrange(_plan(), cuts=set(), dropped=set(), kept_blank=set())    # alles ist ein Dokument
    assert scanlauf.parts_of(plan) == [[0, 1, 3, 4]]


def test_dropped_pages_stay_out_and_a_kept_blank_page_joins_the_document_before():
    plan = scanlauf.arrange(_plan(), cuts={3, 4}, dropped={3}, kept_blank={2})
    assert plan["leer"] == [] and scanlauf.parts_of(plan) == [[0, 1, 2], [4]]          # Seite 4 fehlt; ihr Schnitt gilt fuer die naechste
    plan = scanlauf.arrange(_plan(), cuts={3}, dropped={0}, kept_blank=set())
    assert scanlauf.parts_of(plan) == [[1], [3, 4]]                                    # ohne die erste Seite beginnt das Dokument mit der zweiten
    assert [p["weg"] for p in scanlauf.review(plan, 5)] == [True, False, False, False, False]


def test_arrangement_rejects_unknown_pages_and_an_empty_result():
    import pytest
    with pytest.raises(ValueError, match="Seite 10"):
        scanlauf.arrange(_plan(), cuts={9}, dropped=set(), kept_blank=set())
    with pytest.raises(ValueError, match="keine Seite"):
        scanlauf.arrange(_plan(), cuts=set(), dropped={0, 1, 3, 4}, kept_blank=set())


def test_pages_without_a_single_common_word_are_flagged_not_removed():
    texts = [LETTER + " vorne", "nanotilsmeotni woes arena aria metallia irre spats eoe tnie", LETTER + " neu"]
    plan = scanlauf.make_plan(texts, lambda prev, nxt: (True, 0.95, "neu"), duplex=True)
    assert plan["unlesbar"] == [1] and plan["inhalt"] == [0, 1, 2]
    assert [p["unlesbar"] for p in scanlauf.review(plan, 3)] == [False, True, False] and scanlauf.review(plan, 3)[1]["rueckseite"]
