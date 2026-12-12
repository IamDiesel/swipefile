"""Verdichtungsstufen: was automatisch gilt, und was Stufe 1, 2 und 3 im Gespraech bewirken."""
from datetime import date

from brainmanager.core import auftrag, nachschlagen, verdichtung


def test_automatic_level():
    eff = verdichtung.effective
    assert eff("auto", condensed=False, question="Wann endet die Frist der WWK?") == "1"   # alles passt: nichts zu verdichten
    assert eff("auto", condensed=True, question="Wann endet die Frist der WWK?") == "2"
    assert eff("auto", condensed=True, question="Was soll ich hier tun?") == "3"          # vage Frage zu verdichteten Unterlagen
    assert eff("auto", condensed=True, question="Wann endet die Frist der WWK?", effort="high") == "3"
    assert eff("auto", condensed=False, question="Wann endet die Frist?", effort="high") == "2"
    assert eff("1", condensed=True, question="Was soll ich tun?", effort="high") == "1"     # feste Wahl gilt
    assert verdichtung.chosen("quatsch", "chat") in verdichtung.LEVELS
    assert not verdichtung.condenses("aus") and verdichtung.condenses("auto")
    assert [l["wert"] for l in verdichtung.levels()] == list(verdichtung.LEVELS) and all(l["erklaerung"] for l in verdichtung.levels())


def test_vague_questions():
    assert verdichtung.vague("Was soll ich tun?") and verdichtung.vague("Fasse das zusammen") and verdichtung.vague("Und?")
    assert not verdichtung.vague("Wie hoch ist der neue Beitrag der Hausratversicherung?")


def test_focus_only_where_allowed():
    schema = {"type": "object", "properties": {"antwort": {"type": "string"}}, "required": ["antwort"]}
    without = nachschlagen.with_field(schema, focus=False)["properties"]["nachschlagen"]
    assert "fokus" not in without["properties"] and "fokus" not in without["required"]
    assert "fokus" in nachschlagen.with_field(schema)["properties"]["nachschlagen"]["properties"]
    assert "fokus" not in nachschlagen.instruction(focus=False) and "fokus" in nachschlagen.instruction()
    raw = {"nachschlagen": {"suche": [], "lesen": ["brief:5"], "fokus": "Fristen"}}
    assert nachschlagen.wanted(raw, {"brief:5"}, focus=False) is None          # ohne Fokus kein zweites Lesen desselben Briefs
    assert nachschlagen.wanted(raw, {"brief:5"})["fokus"] == "Fristen"


def test_level_three_asks_for_focus_first():
    calls, got = [], []
    def converse(text, schema, *, instruction, images):
        calls.append({"text": text, "schema": list(schema["properties"]), "instruction": instruction})
        if schema is nachschlagen.FOCUS_SCHEMA:
            return {"fokus": "Fristen, Beträge"}
        return {"antwort": "Die Frist endet am 31.12."}
    def lookup(request):
        got.append(request)
        return "brief:5 (verdichtet …) Frist bis 31.12."
    out = auftrag.chat(converse, [], "Was soll ich tun?", "", date(2026, 12, 8), opened="brief:5 (verdichtet …)",
                       lookup=lookup, focus_first=["brief:5"])
    assert calls[0]["schema"] == ["fokus"] and "ERSTER SCHRITT" in calls[0]["text"]
    assert got == [{"suche": [], "lesen": ["brief:5"], "fokus": "Fristen, Beträge"}]
    assert "NACHGESCHLAGEN" in calls[1]["text"] and calls[0]["instruction"] == calls[1]["instruction"]   # gleiche Anweisung: Cache
    assert out["antwort"].startswith("Die Frist") and out["nachgeschlagen"] == ["brief:5", "Fokus „Fristen, Beträge“"]
    # ohne verdichtete Briefe (oder ohne Nachschlagen) gibt es keinen Vorlauf
    calls.clear()
    auftrag.chat(converse, [], "Was soll ich tun?", "", date(2026, 12, 8), lookup=None, focus_first=["brief:5"])
    assert len(calls) == 1 and "fokus" not in calls[0]["schema"]
