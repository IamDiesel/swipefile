"""Kategorien fuer Dokumente und Vorgaenge: die mitgelieferten und deine eigenen.

Eigene Kategorien legst du in der Oberflaeche an. Die Beschreibung ist wichtig: Sie steht
woertlich in der Anweisung an die KI und entscheidet, welche Schreiben dort landen.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

BUILTIN: dict[str, str] = {
    "Versicherung": "private Versicherer, auch Kranken-, Kfz-, Hausratversicherung",
    "Rente": "gesetzliche Rentenversicherung, Renteninformation, Altersvorsorge",
    "Steuer": "Finanzamt, Steuerbescheide, Steuererklaerung",
    "Gesundheit": "Arztpraxen, Kliniken, Befunde, medizinische Merkblaetter",
    "Bank": "Banken, Konten, Kredite, Depots",
    "Wohnen": "Miete, Nebenkosten, Strom, Gas, Wasser, Grundstueck",
    "Fahrzeug": "Kfz-Zulassung, Werkstatt, Bussgeld",
    "Arbeit": "Arbeitgeber, Gehalt, Bewerbung",
    "Familie": "Kinder, Kita, Schule, Kindergeld, Elterngeld, Unterhalt, Heirat, Angehoerige",
    "Verein": "Vereine, Verbaende, Ehrenamt, Spenden",
    "Behoerde": "Stadt, Gemeinde, Aemter ausser dem Finanzamt",
}
FALLBACK = "Sonstiges"
MAX_CUSTOM = 30
NAME = re.compile(r"^[A-Za-zÄÖÜäöüß0-9][A-Za-zÄÖÜäöüß0-9 &/-]{1,29}$")
_lock = threading.Lock()


def store_file() -> Path:
    return Path(os.environ.get("BM_KATEGORIEN_DATEI", "/secrets/kategorien.json"))


def custom() -> list[dict]:
    try:
        data = json.loads(store_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{"name": str(item["name"]), "beschreibung": str(item.get("beschreibung", ""))}
            for item in data if isinstance(item, dict) and item.get("name")]


def described() -> list[tuple[str, str]]:
    """(Name, Beschreibung) aller Kategorien; 'Sonstiges' steht immer am Ende."""
    return [*BUILTIN.items(), *((c["name"], c["beschreibung"]) for c in custom()),
            (FALLBACK, "nur wenn nichts davon passt")]


def all_names() -> list[str]:
    return [name for name, _ in described()]


def custom_names() -> set[str]:
    return {item["name"] for item in custom()}


def _save(items: list[dict]) -> None:
    path = store_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)


def add(name: str, description: str = "") -> dict:
    name = re.sub(r"\s+", " ", name or "").strip()
    description = re.sub(r"\s+", " ", description or "").strip()[:200]
    if not NAME.match(name):
        raise ValueError("Der Name braucht 2 bis 30 Zeichen: Buchstaben, Ziffern, Leerzeichen, & / -")
    with _lock:
        items = custom()
        if name.lower() in {existing.lower() for existing in all_names()}:
            raise ValueError(f"Die Kategorie „{name}“ gibt es schon")
        if len(items) >= MAX_CUSTOM:
            raise ValueError(f"Mehr als {MAX_CUSTOM} eigene Kategorien sind nicht vorgesehen")
        entry = {"name": name, "beschreibung": description}
        _save([*items, entry])
    return entry


def remove(name: str) -> None:
    """Entfernt eine eigene Kategorie. Mitgelieferte lassen sich nicht entfernen."""
    with _lock:
        items = custom()
        if name not in {item["name"] for item in items}:
            raise LookupError(f"„{name}“ ist keine eigene Kategorie")
        _save([item for item in items if item["name"] != name])
