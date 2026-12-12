"""Waehlt den KI-Anbieter: Umschalter lokal/Cloud plus Regeln je Datenklasse.

Reihenfolge der Entscheidung:
1. LOCAL_ONLY bleibt lokal, egal wie der Schalter steht.
2. CLOUD_ASK geht nur mit ausdruecklicher Freigabe (cloud_approved=True) in die Cloud.
3. Sonst gilt der Schalter (global oder je Aufruf ueber prefer=...).
Jede Entscheidung wird protokolliert.
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .base import AIProvider, DataClass

log = logging.getLogger("brainmanager.ai")

MODES = ("local", "cloud")


class CloudNotAllowed(PermissionError):
    """Der Inhalt darf laut Datenklasse nicht an die Cloud-KI gehen."""


@dataclass
class Decision:
    when: str
    provider: str
    data_class: str
    task: str
    source: str | None


@dataclass
class AIRouter:
    local: AIProvider
    cloud: AIProvider | None = None
    mode: str = "local"
    journal: list[Decision] = field(default_factory=list)
    # Welches lokale Modell eine Aufgabe ("briefe", "mails", "vertraege", ...) uebernimmt und mit welcher
    # Denkstufe: liefert (Anbieter, Modellname, Stufe) oder None fuer das Standardmodell ohne Nachdenken.
    # Gilt nur, wo ohnehin lokal gerechnet wird.
    reader: Any = None
    # Sorgt dafuer, dass waehrend einer lokalen Anfrage nur dieses Modell die Grafikkarte belegt:
    # exclusive(Anbieter, Modell) liefert einen Kontext (siehe ai/grafikkarte.py).
    exclusive: Any = None

    def switch(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"Unbekannter Modus: {mode!r}. Erlaubt: {MODES}")
        self.mode = mode

    def pick(
        self,
        data_class: DataClass,
        *,
        prefer: str | None = None,
        cloud_approved: bool = False,
    ) -> AIProvider:
        wanted = prefer or self.mode
        if wanted not in MODES:
            raise ValueError(f"Unbekannter Modus: {wanted!r}")
        if wanted == "local" or self.cloud is None:
            return self.local
        if data_class is DataClass.LOCAL_ONLY:
            if prefer == "cloud":
                raise CloudNotAllowed("Datenklasse 'nur lokal': Cloud nicht erlaubt.")
            return self.local  # Schalter steht auf Cloud, Regel geht vor
        if data_class is DataClass.CLOUD_ASK and not cloud_approved:
            if prefer == "cloud":
                raise CloudNotAllowed("Cloud nur nach Freigabe im Einzelfall.")
            return self.local
        return self.cloud

    def _note(self, provider: AIProvider, data_class: DataClass, task: str, source: str | None):
        decision = Decision(datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            provider.name, data_class.value, task, source)
        self.journal.append(decision)
        log.info("KI-Aufruf %s", decision)

    def chat(self, prompt: str, *, data_class: DataClass, system: str | None = None,
             source: str | None = None, **route: Any) -> str:
        provider = self.pick(data_class, **route)
        self._note(provider, data_class, "chat", source)
        return provider.chat(prompt, system=system)

    def extract(self, text: str, schema: dict[str, Any], *, instruction: str,
                data_class: DataClass, source: str | None = None, task: str = "",
                **route: Any) -> dict[str, Any]:
        provider = self.pick(data_class, **route)
        if provider is not self.local:
            self._note(provider, data_class, "extract", source)
            return provider.extract(text, schema, instruction=instruction)
        chosen = self.reader(task) if self.reader is not None else None
        provider, model, effort = (*chosen, "")[:3] if chosen else (self.local, None, "")
        self._note(provider, data_class, "extract", source)
        more = {key: value for key, value in (("model", model), ("effort", effort)) if value}
        with self.exclusive(provider, model) if self.exclusive is not None else nullcontext():
            return provider.extract(text, schema, instruction=instruction, **more)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embeddings sind immer lokal, damit der Suchindex nie die Cloud braucht."""
        return self.local.embed(texts)
