"""Legt alle Tabellen an. Fuer eine frische Testinstanz, bevor es Dokumente gibt.

  docker compose exec -T swipefile python scripts/schema_anlegen.py
"""

from swipefile.config import Settings
from swipefile.core import absender, aufgaben, vertraege
from swipefile.core.db import connect, ensure_schema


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
