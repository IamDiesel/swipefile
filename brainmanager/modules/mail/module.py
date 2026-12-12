"""Modul Mail: liest neue E-Mails per IMAP und liefert sie als Eintraege an den Kern."""

from __future__ import annotations

from collections.abc import Iterable

from ...core import anhaenge, einstellungen, konten
from ...core.models import Attachment, Entry, Retry
from ...core.modules import Module
from ..kalender import google
from . import gmail, imap, senden

APP_PASSWORD = ("Kein Hauptpasswort eintragen, sondern ein App-Passwort bzw. anwendungsspezifisches "
                "Passwort des Anbieters. Im Postfach selbst liest BrainManager nur: Es markiert, "
                "verschiebt und löscht nichts. Gesendet wird nur, wenn du einen SMTP-Server "
                "einträgst UND das Versenden in den Einstellungen freigibst.")


class Plugin(Module):
    errors: dict[str, str] = {}   # Postfach -> Fehler beim letzten Abruf
    rejected: set = set()         # Zugaenge, deren Anmeldung abgelehnt wurde (bis zur Aenderung pausiert)

    @staticmethod
    def _key(account) -> tuple:
        return (account.host, account.port, account.user, account.password)

    @staticmethod
    def google_accounts() -> list[str]:
        """Google-Konten, die bei der Anmeldung fuer Mail freigegeben wurden."""
        return google.accounts_for("mail") if google.GoogleConfig.from_env().ready else []

    def status(self) -> dict[str, str]:
        accounts = imap.all_accounts()
        names = [a.name for a in accounts] + [f"{n} (Google)" for n in self.google_accounts()]
        if not names:
            return {"zustand": "nicht eingerichtet",
                    "hinweis": "Postfach in der Oberfläche unter „Konten“ anlegen"}
        status = {"zustand": "bereit", "konten": ", ".join(names),
                  "zeitraum": f"letzte {gmail._settings()[0]} Tage"}
        if self.errors:
            status["fehler"] = "; ".join(f"{name}: {text}" for name, text in self.errors.items())
        return status

    def backlog(self) -> list[dict]:
        """Postfaecher, deren Rueckblick noch laeuft: Name, Mails im Zeitraum, schon geholt."""
        names = {account.name for account in imap.all_accounts()}
        return [{"name": name, "gesamt": state["gesamt"], "geholt": state["gesamt"] - state["offen"], "offen": state["offen"]}
                for name, state in imap.progress.items() if name in names and state["offen"] > 0]

    def sync(self, known: frozenset[str] = frozenset()) -> Iterable[Entry]:
        """Ruft alle Postfaecher nacheinander ab. Faellt eines aus, laufen die anderen weiter."""
        entries: list[Entry] = []
        self.errors = {}
        for account in imap.all_accounts():
            if self._key(account) in self.rejected:
                # nicht alle zehn Minuten mit denselben abgelehnten Daten anklopfen: Anbieter sperren sonst
                self.errors[account.name] = ("Anmeldung abgelehnt. Der automatische Abruf pausiert, bis du das "
                                             "Konto unter „Konten“ änderst oder erfolgreich prüfst.")
                continue
            try:
                entries.extend(imap.sync(account, known))
            except imap.LoginRejected as exc:
                self.rejected.add(self._key(account))
                self.errors[account.name] = imap.rejection_help(account, str(exc))[:300]
            except Exception as exc:  # Server nicht erreichbar
                self.errors[account.name] = f"{type(exc).__name__}: {exc}"[:150]
        for label in self.google_accounts():
            try:
                entries.extend(gmail.fetch_new(label, known))
            except Exception as exc:
                self.errors[f"{label} (Google)"] = f"{type(exc).__name__}: {exc}"[:150]
        return entries

    def fetch_from(self, senders: tuple[str, ...], since, before, known: frozenset[str] = frozenset(),
                   limit: int = 600) -> tuple[list[Entry], dict[str, str]]:
        """Holt aus allen Postfaechern gezielt aeltere Mails bestimmter Absender (nur lesend, ohne Karte).
        Gibt die Eintraege zurueck und je Postfach, was nicht ging."""
        entries: list[Entry] = []
        errors: dict[str, str] = {}
        for account in imap.all_accounts():
            if self._key(account) in self.rejected:
                errors[account.name] = "Anmeldung zuletzt abgelehnt."
                continue
            try:
                entries.extend(imap.sync_from(account, senders, since, before, known, limit))
            except imap.LoginRejected as exc:
                self.rejected.add(self._key(account))
                errors[account.name] = imap.rejection_help(account, str(exc))[:200]
            except Exception as exc:
                errors[account.name] = f"{type(exc).__name__}: {exc}"[:150]
        for label in self.google_accounts():
            try:
                entries.extend(gmail.fetch_from(label, senders, since, before, known, limit))
            except Exception as exc:
                errors[f"{label} (Google)"] = f"{type(exc).__name__}: {exc}"[:150]
        return entries, errors

    def files_for(self, external_ids: list[str]) -> dict[str, list[Attachment] | str]:
        """Holt die Anhaenge schon gespeicherter Mails nach, je Postfach mit einer Anmeldung.
        Je Mail kommt die Liste der Anhaenge zurueck oder ein Satz, warum es nicht ging."""
        out: dict[str, list[Attachment] | str] = {}
        left = list(dict.fromkeys(external_ids))
        google_ids: dict[str, list[str]] = {}
        for external_id in [i for i in left if i.startswith("gmail/")]:
            label, _, message_id = external_id[len("gmail/"):].rpartition("/")
            google_ids.setdefault(label, []).append(message_id)
            left.remove(external_id)
        for label, ids in google_ids.items():
            try:
                found = gmail.fetch_files(label, ids) if label in self.google_accounts() else {}
            except Exception as exc:
                found = {i: Retry(f"Abruf fehlgeschlagen: {exc}"[:160]) for i in ids}
            for message_id in ids:
                out[f"gmail/{label}/{message_id}"] = found.get(message_id, Retry("Dieses Google-Konto ist nicht mehr für Mail verbunden."))
        for account in imap.all_accounts():
            mine = [i for i in left if i.startswith(f"{account.user}/{account.folder}/")]
            if not mine:
                continue
            left = [i for i in left if i not in mine]
            if self._key(account) in self.rejected:
                out.update({i: Retry("Die Anmeldung an diesem Postfach wurde zuletzt abgelehnt.") for i in mine})
                continue
            try:
                out.update(imap.fetch_files(account, mine))
            except imap.LoginRejected as exc:
                self.rejected.add(self._key(account))
                out.update({i: Retry(imap.rejection_help(account, str(exc))[:200]) for i in mine})
            except Exception as exc:
                out.update({i: Retry(f"Postfach nicht erreichbar: {exc}"[:160]) for i in mine})
        out.update({i: Retry("Das Postfach dieser Mail ist nicht mehr eingerichtet.") for i in left})
        return out

    def account_types(self) -> list[dict]:
        return [konten.account_type(imap.ACCOUNT_TYPE, "E-Mail-Postfach (IMAP)", [
            konten.field("name", "Anzeigename", required=False, hint="z. B. GMX oder Google privat"),
            konten.field("host", "IMAP-Server"),
            konten.field("port", "Port", "number", default="993"),
            konten.field("user", "Benutzername", hint="meist die vollständige Mailadresse"),
            konten.field("password", "App-Passwort", "password"),
            konten.field("folder", "Ordner", default="INBOX"),
            konten.field("tage", "Rückblick in Tagen", "number", required=False, default="14",
                         hint="so weit zurück werden Mails übernommen; 365 = ein Jahr, 730 = zwei Jahre"),
            konten.field("karten_tage", "Karten nur für Mails der letzten … Tage", "number", required=False,
                         default="14", hint="ältere Mails werden nur archiviert: durchsuchbar, aber ohne Karte im Eingang"),
            konten.field("smtp_host", "SMTP-Server (nur zum Senden)", required=False,
                         hint="leer lassen: dieses Postfach sendet nie"),
            konten.field("smtp_port", "SMTP-Port", "number", required=False, default="587"),
            konten.field("absender", "Absenderadresse", required=False,
                         hint="leer: der Benutzername"),
        ], hint=APP_PASSWORD, templates=[
            {"name": "GMX", "werte": {"host": "imap.gmx.net", "port": "993",
                                      "smtp_host": "", "smtp_port": "587"},
             "hinweis": "Vorher in den GMX-Einstellungen unter „POP3/IMAP Abruf“ den Zugriff "
                        "erlauben. Mit Zwei-Faktor-Anmeldung ein anwendungsspezifisches Passwort "
                        "erzeugen (Login & Sicherheit). Nur falls dieses Postfach senden "
                        "soll: SMTP-Server mail.gmx.net, Port 587."},
            {"name": "Gmail (lieber über „Verbundene Google-Konten“)",
             "werte": {"host": "imap.gmail.com", "port": "993"},
             "hinweis": "Einfacher und mit reinem Leserecht: unten bei den Google-Konten "
                        "verbinden und „Mail“ ankreuzen. Dieser Weg hier braucht "
                        "Zwei-Faktor-Anmeldung und ein App-Passwort aus dem Google-Konto."},
            {"name": "Anderer Anbieter", "werte": {}, "hinweis": ""},
        ])]

    def settings(self) -> list[dict]:
        return [einstellungen.setting(
            senden.SETTING, "E-Mails aus BrainManager versenden",
            "Aus: Antworten öffnen sich nur als Entwurf in deinem Mailprogramm. An: Du kannst eine "
            "vorbereitete Mail direkt senden. Jede Mail zeigst du dir vorher an und bestätigst sie "
            "einzeln; die KI sendet nie von sich aus. Senden können nur Konten mit eingetragenem "
            "SMTP-Server oder Google-Konten mit der Freigabe „Mail senden“."),
            einstellungen.setting(
                anhaenge.TO_PAPERLESS, "PDF-Anhänge aus Mails an Paperless geben",
                "An: Ein PDF, das an einer Mail hängt, wird zusätzlich in Paperless eingelesen und ist dann wie ein "
                "Brief durchsuchbar; eine eigene Karte bekommt es nicht, die Mail hat ja schon eine. Aus: Anhänge "
                "liegen nur bei der Mail. Rundschreiben und Newsletter sind immer ausgenommen.", default=True)]

    def fixed_accounts(self) -> list[dict]:
        return [{"typ": imap.ACCOUNT_TYPE, "name": config.name,
                 "info": f"{config.user} auf {config.host}"}
                for config in imap.accounts_from_env()]

    def test_account(self, kind: str, values: dict) -> str:
        config = imap.from_values(values)
        message = imap.check(config)
        self.rejected.discard(self._key(config))   # klappt wieder: der automatische Abruf laeuft weiter
        return message
