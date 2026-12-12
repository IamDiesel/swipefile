from brainmanager.core import suchsprache as s


def test_plain_words_stay_plain():
    q = s.parse("Kündigung WWK")
    assert q.groups == [["Kündigung"], ["WWK"]] and not q.special and q.plain == "Kündigung WWK"


def test_phrase_exclude_or_wildcard():
    q = s.parse('"Kündigung zum" -Werbung -"Gewinn spiel" Hausrat ODER Haftpflicht | Glas versich*')
    assert q.groups == [["Kündigung zum"], ["Hausrat", "Haftpflicht", "Glas"], ["versich*"]]
    assert q.exclude == ["Werbung", "Gewinn spiel"] and q.special


def test_filters():
    q = s.parse('absender:"Deutsche Rente" von:WWK jahr:2024-2022 kategorie:Steuer art:Bescheid Nr:12')
    assert q.sender == ["Deutsche Rente", "WWK"] and q.years == (2022, 2024)
    assert q.category == ["Steuer"] and q.kind == ["Bescheid"] and q.groups == [["Nr:12"]] and q.filtered
    assert s.parse("jahr:2024").years == (2024, 2024)


def test_label_round_trip():
    text = '"a b" ODER cc -dd absender:"X Y" jahr:2022-2024'
    assert s.parse(s.parse(text).label()).label() == s.parse(text).label()


def test_pattern():
    assert s.pattern("Kündigung zum") == r"Kündigung\s+zum"
    assert s.pattern("versich*bed") == r"versich\w*bed"
    assert s.pattern("1.000,00") == r"1\.000,00"


def test_like_and_filters():
    q = s.parse("a1 ODER b2 -c3 jahr:2024 kategorie:Steuer")
    text, params = s.like("x", q)
    assert text == "((x) ~* %s OR (x) ~* %s) AND NOT coalesce((x) ~* %s, false)" and params == ["a1", "b2", "c3"]
    assert s.filters(q, year="d.datum") is None   # kategorie: kennt dieser Bereich nicht
    sql, params = s.filters(q, year="d.datum", category="d.kategorie")
    assert "extract(year FROM d.datum) BETWEEN %s AND %s" in sql and params == ["Steuer", 2024, 2024]
    assert s.like("x", s.parse("")) == ("true", [])
