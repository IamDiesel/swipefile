"""Tabellen werden einmal je Start angelegt; fehlen sie spaeter, wieder (core/tabellen.py)."""
from types import SimpleNamespace

from brainmanager.core import tabellen


class Conn:
    def __init__(self, there=True, name="a"):
        self.info, self.there, self.asked = SimpleNamespace(host="h", port=1, dbname=name), there, 0

    def execute(self, sql, params=None):
        self.asked += 1
        return SimpleNamespace(fetchone=lambda: (self.there,))


def make():
    calls = []

    @tabellen.once("eins", "zwei")
    def ensure_schema(conn):
        calls.append(conn.info.dbname)
    return ensure_schema, calls


def test_runs_once_per_database_then_only_checks():
    tabellen.forget()
    ensure, calls = make()
    conn = Conn()
    ensure(conn); ensure(conn); ensure(conn)
    assert calls == ["a"] and conn.asked == 2          # zwei billige Nachfragen, kein zweites Anlegen
    ensure(Conn(name="b"))
    assert calls == ["a", "b"]                         # eine andere Datenbank ist ein eigener Fall


def test_missing_table_or_force_creates_again():
    tabellen.forget()
    ensure, calls = make()
    conn = Conn()
    ensure(conn)
    conn.there = False                                 # z. B. nach einer Wiederherstellung
    ensure(conn)
    conn.there = True
    ensure(conn, force=True)
    assert calls == ["a", "a", "a"]


def test_fake_connection_without_info_always_runs():
    tabellen.forget()
    seen = []

    @tabellen.once("eins")
    def ensure_schema(conn):
        seen.append(1)
    ensure_schema(object()); ensure_schema(object())
    assert seen == [1, 1]
