"""Einstellungen, die du in der Oberflaeche schaltest.

Jedes Modul meldet seine Schalter ueber Module.settings(). Alles, was nach aussen wirkt (z. B.
E-Mails versenden), ist standardmaessig AUS und muss hier ausdruecklich eingeschaltet werden.
Gespeichert wird lokal neben den Konten.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

_lock = threading.Lock()


def store_file() -> Path:
    return Path(os.environ.get("BM_EINSTELLUNGEN_DATEI", "/secrets/einstellungen.json"))


def setting(key: str, title: str, hint: str = "", default: bool = False,
            group: str = "") -> dict[str, Any]:
    """`group` ist der Abschnitt in der Oberflaeche; ohne Angabe steht der Schalter unter dem
    Namen seines Moduls."""
    return {"schluessel": key, "titel": title, "hinweis": hint, "standard": default,
            "gruppe": group}


def _read() -> dict[str, Any]:
    try:
        data = json.loads(store_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get(key: str, default: bool = False) -> bool:
    value = _read().get(key, default)
    return value is True


def get_text(key: str, default: str = "") -> str:
    """Eine Einstellung mit Auswahl statt Schalter (z. B. welches Modell liest)."""
    value = _read().get(key, default)
    return value if isinstance(value, str) else default


def put(key: str, value: bool | str) -> None:
    with _lock:
        data = _read()
        data[key] = value if isinstance(value, str) else bool(value)
        _write(data)


OBSOLETE = ("ki.lesemodell",)   # gibt es nicht mehr (seit 7.12.2026: Modell je Aufgabe, ki.modell.*)


def drop_obsolete() -> list[str]:
    """Entfernt Einstellungen, die keine Wirkung mehr haben. Gibt zurueck, welche es waren."""
    with _lock:
        data = _read()
        gone = [key for key in OBSOLETE if key in data]
        if gone:
            _write({key: value for key, value in data.items() if key not in gone})
    return gone


def _write(data: dict[str, Any]) -> None:
    """Schreibt die Datei ganz neu (erst daneben, dann ersetzen). Aufrufer halten _lock."""
    path = store_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    temp.replace(path)
