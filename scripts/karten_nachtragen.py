"""Kartenregeln rueckwirkend anwenden (Beitragserhoehung mit Sonderkuendigungsrecht, angefragtes Angebot).

Aufruf im Container: python scripts/karten_nachtragen.py          (nur zaehlen)
                     python scripts/karten_nachtragen.py --anlegen (Karten in den Eingang legen)
Gibt nur Adressen, Regel und Daten aus, nie Inhalte der Schreiben."""
from __future__ import annotations

import sys
from collections import Counter

from brainmanager.core import aufgaben, db


def main() -> None:
    apply = "--anlegen" in sys.argv
    with db.connect() as conn:
        found = aufgaben.backfill_notices(conn, apply=apply)
    for item in found:
        print(f"aufgabe {item['aufgabe']} brief:{item['dokument']} {item['regel']} {item['status']} "
              f"vom {item['datum']} frist {item['frist'] or '-'}")
    print(dict(Counter(item["regel"] for item in found)), "angelegt" if apply else "nur gezaehlt")


if __name__ == "__main__":
    main()
