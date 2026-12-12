"""Legt alle Tabellen an. Fuer eine frische Testinstanz, bevor es Dokumente gibt.

  docker compose exec -T brainmanager python scripts/schema_anlegen.py
"""

from brainmanager.config import Settings
from brainmanager.core import absender, aufgaben, vertraege
from brainmanager.core.db import connect, ensure_schema


def main() -> None:
    Settings.load()
    with connect() as conn:
        ensure_schema(conn)
        absender.ensure_schema(conn)
        aufgaben.ensure_schema(conn)
        vertraege.ensure_schema(conn)
    print("Tabellen angelegt.")


if __name__ == "__main__":
    main()
