"""Einmalige Uebernahme des Claude-API-Schluessels aus einer Ablagedatei.

Du legst den Schluessel einmal in eine Textdatei im Ablageordner (z. B. in der Dropbox).
BrainManager liest ihn, speichert ihn lokal ausserhalb der Dropbox und ueberschreibt die
Ablagedatei, damit der Schluessel dort nicht liegen bleibt. Der Schluessel wird nie
protokolliert oder angezeigt.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")
DONE_NOTE = ("Der Schluessel wurde von BrainManager uebernommen und liegt jetzt nur noch lokal.\n"
             "Diese Datei kann geloescht werden.\n")


def drop_dir() -> Path:
    return Path(os.environ.get("BM_KEY_DROP", "/keydrop"))


def store_file() -> Path:
    return Path(os.environ.get("BM_SECRET_STORE", "/secrets/anthropic_api_key"))


def import_dropped_key() -> bool:
    """Uebernimmt einen abgelegten Schluessel. True, wenn einer uebernommen wurde."""
    folder = drop_dir()
    if not folder.is_dir():
        return False
    for candidate in sorted(folder.glob("*.txt")):
        try:
            match = KEY.search(candidate.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if not match:
            continue
        target = store_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(match.group(0), encoding="utf-8")
        try:
            target.chmod(0o600)
        except OSError:
            pass
        try:  # Schluessel aus der Ablage entfernen; loeschen kann der Besitzer danach selbst
            candidate.write_text(DONE_NOTE, encoding="utf-8")
        except OSError:
            pass
        return True
    return False


def stored_key() -> str:
    try:
        return store_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
