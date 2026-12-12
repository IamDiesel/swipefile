"""Ortszeit: In welcher Zeitzone BrainManager Uhrzeiten zeigt (BM_TIMEZONE, sonst Europe/Berlin).

Kalender und Datenbank liefern Zeitpunkte oft in UTC. Angezeigt wird immer die Zeit am Ort des Nutzers.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone, tzinfo
from zoneinfo import ZoneInfo

DEFAULT = "Europe/Berlin"


def local_zone() -> tzinfo:
    name = os.environ.get("BM_TIMEZONE", "").strip() or DEFAULT
    for wanted in (name, DEFAULT):
        try:
            return ZoneInfo(wanted)
        except Exception:   # unbekannter Name oder keine Zeitzonendaten auf dem Rechner
            continue
    return timezone.utc


def to_local(stamp: datetime) -> str:
    """Ein Zeitpunkt mit Zeitzone als Ortszeit (ISO-Text bis zur Minute, ohne Zonenangabe)."""
    return stamp.astimezone(local_zone()).replace(tzinfo=None).isoformat(timespec="minutes")
