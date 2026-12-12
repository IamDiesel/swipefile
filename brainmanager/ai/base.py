"""Gemeinsame Schnittstelle aller KI-Anbieter.

Module sprechen nie direkt mit einem Modell, sondern nur mit dem AIRouter,
der einen Anbieter mit genau diesen drei Funktionen auswaehlt.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol


class DataClass(str, Enum):
    """Wie vertraulich ein Inhalt ist. Geht dem Umschalter lokal/Cloud vor."""

    LOCAL_ONLY = "local_only"  # darf den Rechner nie verlassen
    CLOUD_ASK = "cloud_ask"    # Cloud nur nach Freigabe im Einzelfall
    CLOUD_OK = "cloud_ok"      # Cloud erlaubt


class ProviderUnavailable(RuntimeError):
    """Der Anbieter ist nicht erreichbar oder nicht konfiguriert."""


class AIProvider(Protocol):
    name: str
    is_cloud: bool

    def available(self) -> bool: ...

    def chat(self, prompt: str, *, system: str | None = None) -> str:
        """Freitext-Antwort."""

    def extract(self, text: str, schema: dict[str, Any], *, instruction: str) -> dict[str, Any]:
        """Strukturierte Daten nach JSON-Schema aus einem Text ziehen. Anbieter nehmen ausserdem
        images=[(Bytes, Medientyp)], model="..." und document=False (der Text ist dann eine
        Nachricht des Nutzers, kein Dokument)."""

    def chat_models(self) -> list[dict[str, Any]]:
        """Modelle fuer das Gespraech, je mit dem, was sie von sich aus koennen:
        {"modell": "...", "sehen": bool, "hoeren": bool, "sprechen": bool}."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Vektoren fuer die semantische Suche."""
