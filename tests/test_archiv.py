from datetime import datetime, timezone

from brainmanager.core import archiv


def test_window_shows_where_the_words_are():
    text = "Einleitung ohne Belang. " * 30 + "Die Nachzahlung beträgt 148,60 EUR und ist bis zum 15.12. fällig. " + "Schlussformel. " * 30
    cut = archiv.window(text, ["nachzahlung"], 200)
    assert "Nachzahlung beträgt 148,60 EUR" in cut and cut.startswith("… ") and cut.endswith(" …") and len(cut) <= 204
    assert archiv.window("kurzer Text", ["x"], 200) == "kurzer Text"
    assert archiv.window(text, ["gibtsnicht"], 100).startswith("Einleitung")     # ohne Treffer: der Anfang


def test_mail_gets_a_head_line_and_limited_chunks():
    chunks = archiv.mail_chunks("Ihr Abschlagsplan", "Stadtwerke", datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc), "Absatz eins.\n\n" + "\n\n".join("x" * 1100 for _ in range(20)))
    assert chunks[0] == "E-Mail von Stadtwerke vom 27.11.2026. Betreff: Ihr Abschlagsplan"
    assert len(chunks) == 1 + archiv.MAX_MAIL_CHUNKS
    assert archiv.mail_chunks("Betreff", "", None, "")[0] == "E-Mail von unbekannt. Betreff: Betreff"
