"""Verdichten statt abschneiden: die passenden Saetze im Wortlaut, feste Angaben bleiben, Reihenfolge bleibt."""
from brainmanager.core import verdichten

FILLER = "Wir danken Ihnen fuer Ihr Vertrauen und stehen Ihnen gerne zur Verfuegung."
LETTER = ("Muster Versicherung AG. Beitragsanpassung Ihrer Hausratversicherung. "
          + " ".join([FILLER] * 30)
          + " Ihr Beitrag steigt ab dem 01.01.2027 auf 15,40 EUR im Monat. "
          + " ".join([FILLER] * 30)
          + " Sie koennen innerhalb eines Monats kuendigen. "
          + " ".join([FILLER] * 30)
          + " Die Kinderzulage wird gesondert ausgewiesen.")


def fake_embed(texts):
    """Ein Vektor je Text: wie oft "kinder" und "beitrag" darin vorkommen (statt bge-m3)."""
    return [[t.lower().count("kinder") + 0.01, t.lower().count("beitrag") + 0.01] for t in texts]


def test_short_text_stays():
    assert verdichten.condense("Kurz.", "egal", 100) == ("Kurz.", 1, 1)


def test_condense_keeps_facts_order_and_start():
    out, kept, total = verdichten.condense(LETTER, "Wie hoch ist der neue Beitrag?", 400)
    assert len(out) <= 400 and kept < total
    assert out.startswith("Muster Versicherung AG. Beitragsanpassung")           # Anfang bleibt
    assert "15,40 EUR" in out and "innerhalb eines Monats" in out                # feste Angaben bleiben im Wortlaut
    assert out.index("15,40 EUR") < out.index("innerhalb eines Monats")          # Reihenfolge des Briefs
    assert "…" in out and out.count(FILLER) < 3                                  # Fuellsaetze fallen weg


def test_condense_follows_the_question_with_embeddings():
    out, _, _ = verdichten.condense(LETTER, "Was ist mit der Kinderzulage?", 300, fake_embed)
    assert "Kinderzulage" in out


def test_embedding_failure_falls_back():
    def broken(texts):
        raise RuntimeError("Ollama weg")
    out, kept, _ = verdichten.condense(LETTER, "Beitrag", 300, broken)
    assert kept > 0 and "15,40 EUR" in out


def test_sections_are_marked():
    sections = [(1, "Muster Versicherung AG. Beitragsanpassung."), (2, " ".join([FILLER] * 20)),
                (3, "Ihr Beitrag steigt ab dem 01.01.2027 auf 15,40 EUR. " + FILLER), (4, " ".join([FILLER] * 20))]
    out, kept, total, shown = verdichten.condense_sections(sections, "neuer Beitrag", 260)
    assert shown >= {1, 3} and "#3:" in out and "15,40 EUR" in out and kept < total
    assert out.index("#1:") < out.index("#3:")
