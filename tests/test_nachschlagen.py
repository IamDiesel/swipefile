"""Nachschlagen auf Wunsch des Modells: Anfrage lesen, Runden begrenzen, Schema nur solange erlaubt."""
from datetime import date

from brainmanager.core import auftrag, nachschlagen


def test_wanted_cleans_and_skips_done():
    raw = {"nachschlagen": {"suche": ["Kinderzulage", "Kinderzulage", "ab", 5], "lesen": ["Brief:412", "brief:412#3", "vertrag:1", "mail:7", "brief:0"]}}
    assert nachschlagen.wanted(raw) == {"suche": ["Kinderzulage"], "lesen": ["brief:412", "brief:412#3", "mail:7"]}
    assert nachschlagen.wanted(raw, {"suche:kinderzulage", "brief:412", "brief:412#3", "mail:7"}) is None
    assert nachschlagen.wanted({"nachschlagen": {"suche": [], "lesen": []}}) is None
    assert nachschlagen.wanted({"antwort": "x"}) is None


def test_with_field_keeps_schema():
    schema = {"type": "object", "properties": {"antwort": {"type": "string"}}, "required": ["antwort"]}
    out = nachschlagen.with_field(schema)
    assert "nachschlagen" in out["properties"] and out["required"] == ["antwort", "nachschlagen"]
    assert "nachschlagen" not in schema["properties"]


def _chat(replies, lookup):
    calls = []
    def converse(text, schema, *, instruction, images):
        calls.append({"text": text, "field": "nachschlagen" in schema["properties"], "instruction": instruction})
        return replies[len(calls) - 1]
    out = auftrag.chat(converse, [], "Was schreibt die WWK zur Kinderzulage?", "", date(2026, 12, 8), lookup=lookup)
    return out, calls


def test_chat_looks_up_then_answers():
    got = []
    def lookup(request):
        got.append(request)
        return "Suche „Kinderzulage“: 1 Treffer\n- brief:5#2 | 2025-01-01 | WWK | Standmitteilung\n  „Geburtsurkunde fehlt“"
    out, calls = _chat([{"antwort": "", "nachschlagen": {"suche": ["Kinderzulage"], "lesen": []}},
                        {"antwort": "Laut brief:5 fehlt die Geburtsurkunde.", "nachschlagen": {"suche": [], "lesen": []}}], lookup)
    assert got == [{"suche": ["Kinderzulage"], "lesen": []}]
    assert len(calls) == 2 and calls[0]["field"] and calls[1]["field"]
    assert "NACHGESCHLAGEN" in calls[1]["text"] and "Geburtsurkunde fehlt" in calls[1]["text"]
    assert out["antwort"].startswith("Laut brief:5") and out["nachgeschlagen"] == ["„Kinderzulage“"]


def test_chat_stops_after_two_rounds_and_never_repeats():
    got = []
    ask = {"antwort": "", "nachschlagen": {"suche": ["Kinder"], "lesen": ["brief:5"]}}
    again = {"antwort": "", "nachschlagen": {"suche": ["Kinder", "Zulage"], "lesen": ["brief:5", "brief:5#3"]}}
    out, calls = _chat([ask, again, {"antwort": "Fertig."}], lambda request: got.append(request) or "Text")
    assert got[1] == {"suche": ["Zulage"], "lesen": ["brief:5#3"]}   # schon Gelesenes wird nicht noch einmal geholt
    assert len(calls) == 3 and not calls[2]["field"] and "nachschlagen geht nicht mehr" in calls[2]["text"]
    assert calls[0]["instruction"] == calls[2]["instruction"]   # gleiche Anweisung: Der Server kann den Anfang wiederverwenden
    assert calls[1]["text"].startswith(calls[0]["text"].split("NUTZER:")[0])   # Anfang bleibt gleich, Neues am Ende
    assert out["antwort"] == "Fertig."


def test_chat_without_lookup_offers_no_field():
    out, calls = _chat([{"antwort": "Hallo.", "nachschlagen": {"suche": ["x y z"], "lesen": []}}], None)
    assert len(calls) == 1 and not calls[0]["field"] and "NACHSCHLAGEN" not in calls[0]["instruction"]
    assert out["nachgeschlagen"] == []


def _pdf(pages=2):
    import io
    from PIL import Image, ImageDraw
    sheets = []
    for n in range(pages):
        sheet = Image.new("RGB", (595, 842), "white")
        ImageDraw.Draw(sheet).text((60, 60), f"Seite {n + 1}", fill="black")
        sheets.append(sheet)
    out = io.BytesIO()
    sheets[0].save(out, "PDF", save_all=True, append_images=sheets[1:])
    return out.getvalue()


def test_render_page_as_image():
    from brainmanager.core import seiten
    import io
    from PIL import Image
    image, count = seiten.render(_pdf(2), 2)
    assert count == 2 and image[:2] == b"\xff\xd8"
    assert max(Image.open(io.BytesIO(image)).size) == seiten.SIDE
    try:
        seiten.render(_pdf(2), 3)
        raise AssertionError("Seite 3 gibt es nicht")
    except ValueError as exc:
        assert "2 Seiten" in str(exc)


def test_pages_requested_limited_and_rendered():
    raw = {"nachschlagen": {"suche": [], "lesen": [], "seiten": ["brief:5@1", "brief:5@2", "brief:5@3", "brief:x@1"]}}
    request = nachschlagen.wanted(raw)
    assert request == {"suche": [], "lesen": [], "seiten": ["brief:5@1", "brief:5@2"]}
    assert nachschlagen.wanted(raw, {"brief:5@1"}) == {"suche": [], "lesen": [], "seiten": ["brief:5@2"]}
    assert nachschlagen.wanted(raw, {"brief:5@1", "brief:9@1"}) is None   # insgesamt hoechstens zwei
    note, images = nachschlagen.pages({"suche": [], "lesen": [], "seiten": ["brief:5@2", "brief:5@4"]}, lambda doc_id: _pdf(2))
    assert len(images) == 1 and images[0][1] == "image/jpeg"
    assert "brief:5@2: Seite 2 von 2" in note and "brief:5@4: Seite 4 gibt es nicht" in note
    assert "Seite 2 von brief:5" in nachschlagen.label({"suche": [], "lesen": [], "seiten": ["brief:5@2"]})


def test_chat_shows_pages_only_to_models_that_see():
    picture = (b"\xff\xd8jpeg", "image/jpeg")
    def lookup(request):
        return "brief:5@2: Seite 2 von 2, als Bild angehaengt.", [picture]
    calls = []
    def converse(text, schema, *, instruction, images):
        calls.append({"images": list(images), "seiten": "seiten" in schema["properties"].get("nachschlagen", {}).get("properties", {})})
        return [{"antwort": "", "nachschlagen": {"suche": [], "lesen": [], "seiten": ["brief:5@2"]}}, {"antwort": "Angekreuzt ist Ja."}][len(calls) - 1]
    out = auftrag.chat(converse, [], "Was ist auf Seite 2 angekreuzt?", "", date(2026, 12, 8), lookup=lookup, pages=True)
    assert calls[0]["seiten"] and calls[0]["images"] == [] and calls[1]["images"] == [picture]
    assert out["antwort"] == "Angekreuzt ist Ja." and out["nachgeschlagen"] == ["Seite 2 von brief:5"]
    calls.clear()
    out = auftrag.chat(converse, [], "Was ist auf Seite 2 angekreuzt?", "", date(2026, 12, 8), lookup=lookup, pages=False)
    assert not calls[0]["seiten"] and len(calls) == 1   # ohne Augen keine Seiten, also kein Nachschlagen


def test_sizes_follow_the_window():
    small, wide = nachschlagen.sizes(8192), nachschlagen.sizes(16384)
    assert small == nachschlagen.sizes(0) and small["whole"] == nachschlagen.WHOLE
    assert all(wide[key] > small[key] for key in small)


def test_chat_uses_more_room_with_a_wide_window():
    calls = []
    def converse(text, schema, *, instruction, images):
        calls.append(text)
        return {"antwort": "ok"}
    letter = "GEOEFFNET-ANFANG " + "x" * 11000 + " GEOEFFNET-ENDE"
    auftrag.chat(converse, [], "Was steht drin?", "", date(2026, 12, 8), opened=letter)
    assert "GEOEFFNET-ENDE" not in calls[-1]
    auftrag.chat(converse, [], "Was steht drin?", "", date(2026, 12, 8), opened=letter, sizes=nachschlagen.sizes(16384))
    assert "GEOEFFNET-ENDE" in calls[-1]
