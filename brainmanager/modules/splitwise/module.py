"""Modul Splitwise: Zahlungen, die du teilen willst, landen als Ausgabe in Splitwise."""

from __future__ import annotations

from ...core import einstellungen, konten
from ...core.modules import Module
from . import splitwise


class Plugin(Module):
    def status(self) -> dict[str, str]:
        if not splitwise.config().ready:
            return {"zustand": "nicht eingerichtet",
                    "hinweis": "API-Schlüssel unter „Konten“ eintragen. Bis dahin merkt sich BrainManager, was du teilen willst."}
        if not einstellungen.get(splitwise.SETTING):
            return {"zustand": "bereit", "hinweis": "Übertragen ist in den Einstellungen aus"}
        return {"zustand": "bereit"}

    def settings(self) -> list[dict]:
        return [einstellungen.setting(
            splitwise.SETTING, "Zahlungen an Splitwise übertragen",
            "Aus: Was du im Reiter „Splitwise“ zum Teilen nach rechts wischst, wird nur vorgemerkt. An: Es wird sofort als "
            "Ausgabe in Splitwise angelegt, mit Betrag, Datum, deiner Beschreibung und der Aufteilung; Verwendungszweck "
            "und Kontodaten gehen nicht mit. Schon Vorgemerktes überträgst du danach im Reiter „Splitwise“ mit einem Klick. "
            "Vorher prüft BrainManager, ob Splitwise schon eine Ausgabe mit gleichem Betrag hat, datiert von 4 Tagen vor bis "
            "3 Monate nach der Buchung. Claude überträgt nur, wenn du zusätzlich „Claude darf Splitwise-Karten erledigen“ "
            "einschaltest.", group="Zahlungen")]

    def account_types(self) -> list[dict]:
        return [konten.account_type(splitwise.ACCOUNT_TYPE, "Splitwise", [
            konten.field("api_key", "API-Schlüssel", "password",
                         hint="unter secure.splitwise.com/apps eine App registrieren (Name beliebig) und dort den API-Schlüssel kopieren"),
        ], hint="Damit trägt BrainManager Ausgaben ein, die du unter „Zahlungen“ zum Teilen freigibst, und prüft, ob es sie "
                "schon gibt. Ohne den Schalter in den Einstellungen wird nichts übertragen.", single=True)]

    def test_account(self, kind: str, values: dict) -> str:
        if kind == splitwise.ACCOUNT_TYPE:
            return splitwise.check(splitwise.from_values(values))
        return super().test_account(kind, values)
