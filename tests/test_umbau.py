"""Abgelegten Scan nachtraeglich anders trennen: was bleibt, was ersetzt wird, wohin die Aufgaben gehen."""
from brainmanager.core import umbau


def _old(*parts):
    return [{"seiten": list(pages), "datei": 100 + n, "paperless_id": 9000 + n, "status": "ausgewertet", "name": f"Teil {n}"}
            for n, pages in enumerate(parts, start=1)]


def _task(status, title="Aufgabe"):
    return {"id": 1, "status": status, "titel": title, "faellig": None, "entschieden": True}


def _art(task=None, tags=(), threads=()):
    return {"titel": "", "aufgabe": task, "schlagworte": list(tags), "vorgaenge": list(threads), "vorgang_ids": [], "vertrag": None, "steuer": []}


def test_unchanged_documents_are_kept_and_only_changed_ones_replaced():
    diff = umbau.change(_old([0, 1], [2], [3], [4]), [[0, 1], [2, 3], [4]])
    assert [item["paperless_id"] for item in diff["kept"]] == [9001, 9004]
    assert [item["paperless_id"] for item in diff["removed"]] == [9002, 9003]
    assert [(part["seiten"], [a["paperless_id"] for a in part["vorfahren"]]) for part in diff["created"]] == [([2, 3], [9002, 9003])]


def test_splitting_names_the_same_ancestor_for_both_parts():
    diff = umbau.change(_old([0, 1, 2]), [[0], [1, 2]])
    assert [item["paperless_id"] for item in diff["removed"]] == [9001] and diff["kept"] == []
    assert [[a["paperless_id"] for a in part["vorfahren"]] for part in diff["created"]] == [[9001], [9001]]


def test_dropping_every_page_of_a_document_removes_it_without_a_successor():
    diff = umbau.change(_old([0], [1], [2]), [[0], [2]])
    assert [item["paperless_id"] for item in diff["removed"]] == [9002] and diff["created"] == []


def test_ancestors_follow_the_page_order_not_the_filing_order():
    old = _old([2], [0])   # nach einem frueheren Umbau liegen die Dateien nicht mehr in Seitenfolge
    diff = umbau.change(old, [[0, 2]])
    assert [a["paperless_id"] for a in diff["created"][0]["vorfahren"]] == [9002, 9001]


def test_an_accepted_task_wins_over_a_postponed_and_a_finished_one():
    diff = umbau.change(_old([0], [1], [2]), [[0, 1, 2]])
    arts = {9001: _art(_task("erledigt")), 9002: _art(_task("spaeter")), 9003: _art(_task("angenommen"))}
    assert umbau._carriers(diff["created"], arts) == {0: 9003}
    arts[9003] = _art(_task("offen"))     # eine unentschiedene Karte wird nie uebernommen
    assert umbau._carriers(diff["created"], arts) == {0: 9002}
    assert umbau._carriers(diff["created"], {9001: _art(), 9002: _art(_task("abgelegt")), 9003: _art(_task("verworfen"))}) == {}


def test_a_task_goes_to_one_new_document_only():
    diff = umbau.change(_old([0, 1, 2]), [[0], [1, 2]])
    assert umbau._carriers(diff["created"], {9001: _art(_task("angenommen"))}) == {0: 9001}   # der Teil mit der ersten Seite
    diff = umbau.change(_old([0], [1]), [[0, 1]])
    assert umbau._carriers(diff["created"], {9001: _art(_task("angenommen")), 9002: _art(_task("angenommen"))}) == {0: 9001}
