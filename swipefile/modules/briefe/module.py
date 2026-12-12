"""Modul Briefe: Stapel-Scan, Trennung, Archiv in Paperless. Meldet ausserdem, was eine
Cloud-KI (Claude ueber MCP oder die Online-Weitergabe einer Karte) sehen darf."""

from __future__ import annotations

from ...core import einstellungen, policy
from ...core.modules import Module


class Plugin(Module):
    def status(self) -> dict[str, str]:
        return {"zustand": "bereit", "nur_lokal": ", ".join(sorted(policy.local_only_categories()))}

    def settings(self) -> list[dict]:
        locked = policy.locked_by_default()
        items = [einstellungen.setting(
            policy.RELEASE + category, category,
            "Ohne Haken: Claude sieht aus dieser Kategorie nur, dass es ein Dokument gibt, nie den "
            "Inhalt, und Karten daraus lassen sich nicht online weitergeben."
            if category in locked else "", default=category not in locked,
            group=policy.GROUP_CATEGORIES)
            for category in sorted(policy.all_categories(), key=lambda c: (c not in locked, c))]
        items.append(einstellungen.setting(
            "cloud.vorgaenge", "Claude darf Vorgänge und offene Aufgaben lesen",
            "Claude sieht Namen und Zeitleisten deiner Vorgänge, geschwärzt und ohne gesperrte "
            "Kategorien.", default=True, group=policy.GROUP_MCP))
        items.append(einstellungen.setting(
            "cloud.vertraege", "Claude darf Verträge und Abos lesen",
            "Claude sieht Namen, Anbieter, Kosten und Kündigungsfristen deiner Verträge.",
            default=False, group=policy.GROUP_MCP))
        return items
