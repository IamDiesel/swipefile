"""Regeln aus dem Wischen: wann eine Regel greift und was als Antwort gilt."""

import pytest

from brainmanager.core import regeln


class FakeConn:
    """Kennt genau eine Regel und merkt sich, was geschrieben wird."""

    def __init__(self, rules: dict[str, str]):
        self.rules, self.written = rules, []

    def execute(self, sql, params=()):
        self.written.append((" ".join(sql.split())[:40], params))
        key = params[0] if params else ""
        if sql.lstrip().startswith("DELETE"):
            self.rules.pop(key, None)
        elif sql.lstrip().startswith("INSERT"):
            self.rules[key] = params[2]
        return self

    def fetchone(self):
        key = self.written[-1][1][0]
        return (self.rules[key],) if key in self.rules else None

    def commit(self):
        pass


def test_rule_files_unseen_unless_the_subject_warns():
    conn = FakeConn({"@wohnlich": regeln.FILE, "@teileshop": regeln.CARD, "@sv": regeln.QUIET})
    assert regeln.files_unseen(conn, "Herbstkatalog", "Möbelhaus Wohnlich", "info@wohnlich.example")
    assert not regeln.files_unseen(conn, "Letzte Mahnung", "Möbelhaus Wohnlich", "info@wohnlich.example")
    assert not regeln.files_unseen(conn, "Zahlung fehlgeschlagen", "Möbelhaus Wohnlich", "info@wohnlich.example")
    assert not regeln.files_unseen(conn, "Herbstkatalog", "Autohaus", "service@flott.example")
    assert regeln.rule_for(conn, "Teileshop", "versand@teileshop.example") == regeln.CARD
    assert regeln.rule_for(conn, "Sportverein", "vorstand@sv.example") == ""       # "nicht fragen" ist keine Regel fuers Ablegen
    assert regeln.rule_for(conn, "", "") == ""


def test_answers_are_stored_and_nonsense_is_refused():
    conn = FakeConn({})
    regeln.put(conn, " @wohnlich ", "Möbelhaus Wohnlich", regeln.FILE)
    assert conn.rules == {"@wohnlich": regeln.FILE}
    regeln.put(conn, "@wohnlich", "", "aufheben")
    assert conn.rules == {}
    for key, rule in (("", regeln.FILE), ("@x", "quatsch"), ("@x", regeln.COUNT)):
        with pytest.raises(ValueError):
            regeln.put(conn, key, "", rule)
