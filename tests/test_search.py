from brainmanager.core.search import fuse, query_terms


def test_fuse_prefers_items_found_by_both():
    scores = fuse([[1, 2, 3], [3, 4]])
    assert max(scores, key=scores.get) == 3
    assert scores[1] > scores[2] > 0


def test_fuse_empty():
    assert fuse([[], []]) == {}


def test_query_terms_keep_content_words():
    assert query_terms("Was kostet meine Haftpflicht?") == ["haftpflicht"]
    assert query_terms("Kundennummer 4711-0815 Stadtwerke") == ["kundennummer", "4711-0815",
                                                               "stadtwerke"]
