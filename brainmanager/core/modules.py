"""Modulvertrag und Laden der Module.

Ein Modul ist ein Ordner unter brainmanager/modules/<name>/ mit
  manifest.json  - Name, Beschreibung, Rechte, Datenklasse
  module.py      - Klasse `Plugin(Module)`
Ein neues Modul braucht keinen Eingriff in bestehenden Code.
"""

from __future__ import annotations

import importlib
import json
from abc import ABC, abstractmethod
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from ..ai.base import DataClass
from .models import Entry

MODULES_DIR = Path(__file__).resolve().parent.parent / "modules"


class ModuleManifest(BaseModel):
    name: str
    title: str
    description: str
    kind: str = "quelle"                 # "quelle" oder "sicherung"
    permissions: list[str] = []          # z. B. ["lesen"]
    data_class: DataClass = DataClass.LOCAL_ONLY
    enabled: bool = True


class Module(ABC):
    def __init__(self, manifest: ModuleManifest):
        self.manifest = manifest

    @abstractmethod
    def status(self) -> dict[str, str]:
        """Kurzer Zustand fuer die Oberflaeche, z. B. {"zustand": "bereit"}."""

    def sync(self, known: frozenset[str] = frozenset()) -> Iterable[Entry]:
        """Neue Eintraege. `known` sind die Kennungen, die der Kern schon gespeichert hat;
        sie muessen nicht noch einmal geholt werden. Sicherungsmodule liefern nichts."""
        return ()

    # ---- Kontenverwaltung (siehe core/konten.py) ----------------------------------------

    def account_types(self) -> list[dict]:
        """Kontotypen, die dieses Modul braucht (mit konten.account_type(...) beschrieben)."""
        return []

    def fixed_accounts(self) -> list[dict]:
        """Zugaenge aus der .env, nur zur Anzeige: [{"typ": ..., "name": ..., "info": ...}]."""
        return []

    def settings(self) -> list[dict]:
        """Schalter dieses Moduls fuer die Oberflaeche (mit einstellungen.setting(...))."""
        return []

    def connected(self, kind: str) -> list[dict]:
        """Konten, die ueber eine Browser-Anmeldung (OAuth) verbunden sind:
        [{"name": ..., "info": ...}]."""
        return []

    def test_account(self, kind: str, values: dict) -> str:
        """Prueft einen Zugang gegen den Dienst und gibt eine kurze Erfolgsmeldung zurueck.
        Bei einem Fehler: Ausnahme mit verstaendlichem Text."""
        raise NotImplementedError("Für diesen Kontotyp gibt es keinen Test")


def load_modules(modules_dir: Path = MODULES_DIR) -> dict[str, Module]:
    loaded: dict[str, Module] = {}
    for manifest_path in sorted(modules_dir.glob("*/manifest.json")):
        manifest = ModuleManifest.model_validate(
            json.loads(manifest_path.read_text(encoding="utf-8")))
        if not manifest.enabled:
            continue
        package = f"brainmanager.modules.{manifest_path.parent.name}.module"
        plugin = importlib.import_module(package).Plugin
        loaded[manifest.name] = plugin(manifest)
    return loaded
