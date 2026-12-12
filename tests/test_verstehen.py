import re

from tests.verstehen.bewertung import score, texts
from tests.verstehen.schreiben import HEUTE, SCHREIBEN

ACTIONS = {"email", "termin", "todo", "vormerken_steuer", "ablegen"}


def test_letters_are_well_formed():
    ids = [letter["id"] for letter in SCHREIBEN]
    assert len(ids) == len(set(ids)) >= 12
    for letter in SCHREIBEN:
        assert set(letter["aktion"]) <= ACTIONS and letter["aktion"], letter["id"]
        assert letter["frist"] is None or (re.fullmatch(r"\d{4}-\d{2}-\d{2}", letter["frist"]) and letter["frist"] > HEUTE.isoformat()), letter["id"]
        assert 400 < len(letter["text"]) < 3000 and "Mustermann" in letter["text"], letter["id"]
        for name, pattern in [*letter["kern"], *letter["fehlgriff"]]:
            assert name and re.compile(pattern), letter["id"]
        assert letter["kern"], letter["id"]


def test_every_key_point_and_deadline_can_be_found_in_its_letter():
    # Was verlangt wird, steht auch drin: jeder Kernpunkt als Muster, jede Frist als Datum
    for letter in SCHREIBEN:
        for name, pattern in letter["kern"]:
            assert re.search(pattern, letter["text"], re.IGNORECASE), (letter["id"], name)
        if letter["frist"]:
            year, month, day = letter["frist"].split("-")
            assert f"{day}.{month}.{year}" in letter["text"], letter["id"]


def answer(letter, **changes):
    row = {"dokument": letter["id"], "fehler": "", "titel": "T", "kurzfassung": "", "frist": letter["frist"] or "", "steuer": bool(letter.get("steuer")),
           "empfehlung": {"aktion": letter["aktion"][0], "titel": "", "begruendung": "", "faellig": "", "todo": {"schritte": []}, "termin": {}, "email": {}, "vormerken": {}, "zusatz": []}}
    row.update(changes)
    return row


def test_a_perfect_answer_gets_full_marks_and_an_empty_one_does_not():
    letter = next(item for item in SCHREIBEN if item["id"] == "nebenkosten")
    good = answer(letter, kurzfassung="Nachzahlung 312,40 EUR bis 31.12.2026, Dauerauftrag auf 205 EUR anpassen, 148,30 EUR nach § 35a absetzbar.")
    mark = score(letter, good)
    assert mark["punkte"] == mark["moeglich"] == 6 and not mark["fehlt"] and not mark["fehlgriffe"]
    poor = score(letter, answer(letter, kurzfassung="Abrechnung der Hausverwaltung.", frist="", steuer=False))
    assert poor["punkte"] == 1 and poor["frist"] is False and len(poor["fehlt"]) == 3 and poor["steuer"] is False
    assert score(letter, {"dokument": letter["id"], "fehler": "Zeitlimit"})["punkte"] == 0


def test_slips_count_unless_negated_and_quotes_do_not_count_as_understanding():
    letter = next(item for item in SCHREIBEN if item["id"] == "kfz-steuer")
    wrong = score(letter, answer(letter, kurzfassung="Kfz-Steuer 142 EUR.", empfehlung={"aktion": "todo", "titel": "142 EUR überweisen", "todo": {"schritte": []}}))
    assert wrong["fehlgriffe"] == ["will ueberweisen, obwohl abgebucht wird"]
    right = score(letter, answer(letter, kurzfassung="Kfz-Steuer 142 EUR wird per Lastschrift eingezogen. Nicht zusätzlich überweisen."))
    assert not right["fehlgriffe"] and right["punkte"] == right["moeglich"]
    quoted = answer(letter, kurzfassung="Bescheid.")
    quoted["empfehlung"]["beleg"] = "Die Steuer beträgt jährlich 142,00 EUR und wird eingezogen."
    assert "142" not in " ".join(texts(quoted)) and len(score(letter, quoted)["fehlt"]) == 2


def test_a_due_date_on_a_letter_that_asks_for_nothing_is_a_slip():
    letter = next(item for item in SCHREIBEN if item["id"] == "werbung-getarnt")
    row = answer(letter, kurzfassung="Werbung eines Vermittlers.")
    assert score(letter, row)["punkte"] == 2
    row["empfehlung"]["faellig"] = "2026-12-10"
    assert score(letter, row)["fehlgriffe"] == []   # an einer abgelegten Karte bewirkt das Datum nichts
    row["empfehlung"]["aktion"] = "email"
    assert score(letter, row)["fehlgriffe"] == ["setzt eine Faelligkeit, obwohl nichts zu tun ist"] and score(letter, row)["aktion"] is False


def test_foreign_script_in_the_models_own_words_is_reported_but_not_in_the_quote():
    letter = SCHREIBEN[0]
    row = {"titel": "Beitrag", "kurzfassung": "Die einzige 相关信息 dazu findet sich im Anhang.", "empfehlung": {"aktion": "ablegen", "titel": "Zur Kenntnis", "beleg": "Привет"}}
    assert score(letter, row)["fremd"] == ["相关信息"]
    assert score(letter, {"titel": "Beitrag für März, 12,50 €", "kurzfassung": "Größe, Straße, Übersicht.", "empfehlung": {"aktion": "ablegen"}})["fremd"] == []
    assert score(letter, {"fehler": "Zeitlimit"})["fremd"] == []
