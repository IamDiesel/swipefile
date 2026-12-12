"""Tabellen werden beim Start des Dienstes angelegt, nicht waehrend einer Anfrage.

Jedes Modul bringt seine Tabellen mit (SCHEMA) und eine Funktion ensure_schema(conn), die sie anlegt oder um neue
Spalten ergaenzt. Frueher lief das bei jeder Anfrage erneut. Das kostet nicht nur Zeit: Zwei gleichzeitige Anfragen,
die Tabellen aendern, koennen sich gegenseitig blockieren (Deadlock), und die Seite meldet dann einen Serverfehler.

@once macht daraus: einmal je Start des Dienstes und Datenbank. Danach prueft ein Aufruf nur noch mit einer billigen
Abfrage, ob die Tabelle da ist. Fehlt sie (nach einer Wiederherstellung oder in Tests, die Tabellen wegwerfen), wird
neu angelegt. force=True legt in jedem Fall neu an. Der Dienst ruft beim Start alle Module einmal auf (api._all_schemas).
"""

from __future__ import annotations

import functools
import threading
from typing import Callable

_done: set[tuple[str, str]] = set()
_lock = threading.RLock()   # ein Modul darf beim Anlegen ein anderes rufen (Gespraeche brauchen Vorgaenge)


def _database(conn) -> str | None:
    info = getattr(conn, "info", None)
    try:
        return f"{info.host}:{info.port}/{info.dbname}" if info is not None else None
    except Exception:   # eine Attrappe in Tests: dann ohne Merken
        return None


def once(*tables: str) -> Callable:
    """tables: die Tabellen des Moduls; an ihnen wird erkannt, ob das Schema noch da ist."""
    def wrap(create: Callable) -> Callable:
        @functools.wraps(create)
        def ensure_schema(conn, *args, force: bool = False, **kwargs) -> None:
            key = (_database(conn) or "", create.__module__)
            if key[0] and not force and key in _done and conn.execute(
                    "SELECT bool_and(to_regclass(name) IS NOT NULL) FROM unnest(%s::text[]) AS name", (list(tables),)).fetchone()[0]:
                return
            with _lock:
                create(conn, *args, **kwargs)
                if key[0]:
                    _done.add(key)
        return ensure_schema
    return wrap


def forget() -> None:
    """Vergisst, was schon angelegt wurde (fuer Tests)."""
    _done.clear()
