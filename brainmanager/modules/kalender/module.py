"""Modul Kalender: traegt Termine ein und liest kommende Termine (CalDAV und Google)."""

from __future__ import annotations

from ...core import konten
from ...core.modules import Module
from . import google, kalender


class Plugin(Module):
    def status(self) -> dict[str, str]:
        caldav = [config.name for _, config in kalender.caldav_configs()]
        google_ready = google.GoogleConfig.from_env().ready
        accounts = google.accounts_for("kalender") if google_ready else []
        if not caldav and not accounts:
            return {"zustand": "nicht eingerichtet",
                    "hinweis": "Kalender in der Oberfläche unter „Konten“ anlegen. Bis dahin "
                               "gibt es Termine als .ics-Datei"}
        status = {"zustand": "bereit"}
        if caldav:
            status["caldav"] = ", ".join(caldav)
        if accounts:
            status["google"] = ", ".join(accounts)
        elif google_ready:
            status["google"] = "Zugang eingetragen, noch kein Konto verbunden"
        return status

    def settings(self) -> list[dict]:
        from ...core import einstellungen, termine
        return [einstellungen.setting(
            termine.CHANGE_SETTING, "Termine im Kalender anlegen, ändern und löschen",
            "Aus: BrainManager liest deine Termine nur und trägt neue ein, wenn du eine Termin-Karte ausführst. An: In der "
            "Kalenderansicht legst du Termine an (auch wiederkehrende), änderst oder verschiebst sie und löschst einzelne. "
            "Gespeichert wird im Kalender selbst, also auch auf deinen anderen Geräten. Jede Änderung bestätigst du einzeln; die "
            "KI ändert nie von sich aus. Serientermine lassen sich anlegen, aber nicht ändern oder löschen; Termine, die "
            "inzwischen im Kalender geändert wurden, werden nicht überschrieben.", group="Kalender")]

    def account_types(self) -> list[dict]:
        return [
            konten.account_type(kalender.ACCOUNT_TYPE, "Kalender (CalDAV)", [
                konten.field("name", "Anzeigename", required=False, hint="z. B. Familie"),
                konten.field("url", "Adresse des Kalenders", "url",
                             hint="die Adresse EINES Kalenders, nicht die des Kontos"),
                konten.field("user", "Benutzername"),
                konten.field("password", "App-Passwort", "password"),
            ], hint="BrainManager legt nur neue Termine an. Vorhandene Termine werden nie "
                    "geändert oder gelöscht.", templates=[
                {"name": "Nextcloud",
                 "werte": {"url": "https://DEIN-SERVER/remote.php/dav/calendars/BENUTZER/KALENDER/"},
                 "hinweis": "Adresse in der Nextcloud-Kalender-App beim Kalender über „Internen "
                            "Link kopieren“ holen. Ein mit dir geteilter Kalender heißt z. B. "
                            "familie_shared_by_anna. App-Passwort: Einstellungen, Sicherheit."},
                {"name": "GMX",
                 "werte": {"url": "https://caldav.gmx.net/begenda/dav/DEINE-ADRESSE/calendar/"},
                 "hinweis": "DEINE-ADRESSE durch die GMX-Mailadresse ersetzen; sie ist auch der "
                            "Benutzername. Passwort: anwendungsspezifisches Passwort aus den "
                            "GMX-Einstellungen."},
                {"name": "Anderer Anbieter", "werte": {}, "hinweis": ""},
            ]),
            konten.account_type(google.ACCOUNT_TYPE, "Google-Zugang (für Kalender und Mail)", [
                konten.field("client_id", "Client-ID"),
                konten.field("client_secret", "Clientschlüssel", "password"),
            ], hint="Einmalig aus der Google Cloud Console (Typ „Webanwendung“, Weiterleitungs-URI "
                    "http://localhost:8020/api/google/callback). Gilt für alle deine "
                    "Google-Konten; die Konten selbst verbindest du darunter.", single=True,
               testable=False,
               login={"titel": "Verbundene Google-Konten",
                      "start": "/api/google/verbinden?konto=",
                      "trennen": "/api/google/trennen?konto=",
                      "optionen": [{"wert": "kalender", "label": "Kalender", "an": True},
                                   {"wert": "mail", "label": "Mail lesen", "an": True},
                                   {"wert": "senden", "label": "Mail senden", "an": False}],
                      "hinweis": "Verbinden geht nur am Rechner, auf dem BrainManager läuft "
                                 "(http://localhost:8020), weil Google nur dorthin zurückleitet. "
                                 "Je Google-Konto einen eigenen Namen vergeben. Um Dienste zu "
                                 "ändern, das Konto mit demselben Namen neu verbinden."}),
        ]

    def connected(self, kind: str) -> list[dict]:
        if kind != google.ACCOUNT_TYPE:
            return []
        return [{"name": label, "info": ", ".join(google.SERVICE_NAMES[s]
                                                    for s in google.services(label))
                 or "keine Dienste freigegeben"} for label in google.accounts()]

    def fixed_accounts(self) -> list[dict]:
        fixed = [{"typ": kalender.ACCOUNT_TYPE, "name": config.name, "info": config.url}
                 for key, config in kalender.caldav_configs() if not key.startswith("caldav:k")]
        if __import__("os").environ.get("BM_GOOGLE_CLIENT_ID", "").strip():
            fixed.append({"typ": google.ACCOUNT_TYPE, "name": "Google-Zugang",
                          "info": "Client-ID aus der .env"})
        return fixed

    def test_account(self, kind: str, values: dict) -> str:
        if kind == kalender.ACCOUNT_TYPE:
            return kalender.check(kalender.from_values(values))
        return super().test_account(kind, values)
