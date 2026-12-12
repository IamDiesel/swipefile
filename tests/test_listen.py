from datetime import date

from brainmanager.core import listen

TODAY = date(2026, 12, 7)
CATS = ["Versicherung", "Rente", "Steuer", "Gesundheit", "Bank", "Wohnen", "Fahrzeug", "Arbeit", "Familie", "Verein", "Behoerde", "Sonstiges"]


def detect(text):
    return listen.detect(text, TODAY, CATS)


def test_list_questions_name_a_topic_the_index_knows():
    assert detect("Liste mir bitte alle meine Rentenversicherungen auf.") == {"jahr": None, "kategorie": None, "sparte": "rente", "worte": []}
    assert detect("Welche Schreiben habe ich zur Rente?") == {"jahr": None, "kategorie": "Rente", "sparte": "", "worte": []}
    assert detect("Zeig mir alle Steuerbescheide aus 2025") == {"jahr": 2025, "kategorie": "Steuer", "sparte": "", "worte": ["bescheid"]}
    assert detect("Welche Versicherungsscheine habe ich?") == {"jahr": None, "kategorie": "Versicherung", "sparte": "", "worte": ["schein"]}
    assert detect("Liste alle Mahnungen auf") == {"jahr": None, "kategorie": None, "sparte": "", "worte": ["mahnung"]}
    assert detect("Zeig mir alle Schreiben vom Finanzamt aus 2025") == {"jahr": 2025, "kategorie": None, "sparte": "", "worte": ["finanzamt"]}
    assert detect("Welche Unterlagen gibt es zur Haftpflichtversicherung?") == {"jahr": None, "kategorie": None, "sparte": "haftpflicht", "worte": []}
    assert detect("Übersicht aller Briefe der Kategorie Steuer vom letzten Jahr") == {"jahr": 2025, "kategorie": "Steuer", "sparte": "", "worte": []}
    assert detect("Alle Rechnungen der Stadtwerke, bitte als Liste der Briefe") == {"jahr": None, "kategorie": None, "sparte": "", "worte": ["rechnung", "stadtwerk"]}
    assert detect("Habe ich Unterlagen zum Strom?")["sparte"] == "energie"
    assert detect("Welche Versicherungen habe ich?") == {"jahr": None, "kategorie": "Versicherung", "sparte": "", "worte": []}


def test_ordinary_talk_is_not_a_list_question():
    for text in ("Was steht diese Woche an?", "Welche Aufgaben sind offen?", "Zeig mir alle Verträge", "Welche Abos habe ich?",
                 "Wie hoch war die Nachzahlung der Stadtwerke?", "Die Rentenversicherung hat geschrieben, was muss ich tun?",
                 "Schreib mir bitte einen Brief an die Hausverwaltung", "", "alle " * 80):
        assert detect(text) is None, text


def test_the_topic_is_named_in_words():
    assert listen.label({"sparte": "rente", "kategorie": None, "worte": []}) == "Rentenversicherung"
    assert listen.label({"sparte": "", "kategorie": "Steuer", "worte": ["finanzamt"]}) == "Steuer finanzamt"
    assert listen.label({"sparte": "", "kategorie": None, "worte": []}) == "alle Schreiben"


def test_the_model_gets_the_count_the_senders_and_the_newest_letters():
    posten = [{"quelle": "brief", "dokument_id": n, "eintrag_id": None, "adresse": f"brief:{n}", "titel": f"Standmitteilung {2020 + n}", "absender": "Alpha Leben", "datum": f"{2020 + n}-03-01",
               "kategorie": "Rente", "art": "Standmitteilung", "vertrag_id": 72} for n in range(6, 0, -1)]
    result = {"jahr": None, "thema": "Rentenversicherung", "sparte": "rente", "alle_worte": True, "anzahl": 9, "briefe": 9, "mails": 0, "mit_mails": True,
              "mehr": False, "posten": posten,
              "absender": [{"name": "Alpha Leben", "anzahl": 6, "von": "2021-03-01", "bis": "2026-03-01", "beispiel": "Standmitteilung 2026", "vertraege": [72]},
                           {"name": "Deutsche Rentenversicherung", "anzahl": 3, "von": "2024-05-01", "bis": "2024-09-01", "beispiel": "Renteninformation", "vertraege": []}]}
    text = listen.block(result)
    assert text.startswith("LISTE DER APP: 9 Briefe zu „Rentenversicherung“ liegen in der Ablage.") and "vollstaendig" in text
    assert "dass dazu 9 Briefe von 2 Absendern in der Ablage liegen" in text and "kein Vertrag erfasst ist" in text
    assert "- Alpha Leben: 6, 2021 bis 2026, z. B. „Standmitteilung 2026“; gehoert zu vertrag:72" in text
    assert "- Deutsche Rentenversicherung: 3, 2024, z. B. „Renteninformation“; dazu ist kein Vertrag erfasst" in text
    assert "- brief:6 | 2026-03-01 | Alpha Leben | Standmitteilung 2026" in text and len(text) < 2900
    nothing = listen.block({**result, "anzahl": 0, "posten": [], "absender": [], "jahr": 2025})
    assert "liegt kein Schreiben in der Ablage" in nothing and "aus dem Jahr 2025" in nothing
    mixed = listen.block({**result, "anzahl": 11, "briefe": 9, "mails": 2})
    assert mixed.startswith("LISTE DER APP: 11 Schreiben (9 Briefe, 2 Mails) zu „Rentenversicherung“") and "dass dazu 11 Schreiben (9 Briefe, 2 Mails) von 2 Absendern" in mixed
    # ohne Sparte und ohne verknuepfte Vertraege (z. B. Steuer) steht nichts von Vertraegen da
    plain = listen.block({**result, "sparte": "", "absender": [{**group, "vertraege": []} for group in result["absender"]]})
    assert "Vertrag" not in plain


def test_a_short_follow_up_keeps_the_topic_of_the_question_before():
    before = "Zeig mir alle Steuerbescheide aus 2025"
    assert listen.detect_follow_up("und aus 2024?", before, TODAY, CATS) == {"jahr": 2024, "kategorie": "Steuer", "sparte": "", "worte": ["bescheid"]}
    assert listen.detect_follow_up("2023", before, TODAY, CATS)["jahr"] == 2023
    assert listen.detect_follow_up("nur vom Finanzamt Musterstadt", before, TODAY, CATS)["worte"][:2] == ["finanzamt", "musterstadt"]
    assert listen.detect_follow_up("und aus 2024?", "Was steht diese Woche an?", TODAY, CATS) is None   # davor war keine Listenfrage
    assert listen.detect_follow_up("Danke, das reicht.", before, TODAY, CATS) is None
    assert listen.detect_follow_up("und " + "sehr " * 30 + "lange Nachfrage", before, TODAY, CATS) is None
