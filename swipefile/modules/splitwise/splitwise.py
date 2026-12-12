"""Splitwise ueber die oeffentliche Schnittstelle (v3.0) mit dem API-Schluessel deiner registrierten App.

Gelesen werden dein Konto, deine Gruppen, deine Freunde und Ausgaben (fuer die Pruefung auf Doppelte). Geschrieben wird nur
eine neue Ausgabe, und nur fuer eine Zahlung, die du nach rechts gewischt hast, wenn der Schalter in den
Einstellungen an ist. Nach Splitwise gehen dabei Betrag, Datum, deine Beschreibung und die Aufteilung,
nie der Verwendungszweck oder Kontodaten.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx

from ...core import konten

ACCOUNT_TYPE = "splitwise.api"
BASE = os.environ.get("BM_SPLITWISE_URL", "https://secure.splitwise.com/api/v3.0/")   # anders nur fuer Tests
SETTING = "splitwise.uebertragen"   # Schalter: Ausgaben in Splitwise anlegen
TARGET = "splitwise.ziel"           # wohin geteilt wird: gruppe:<id> oder freund:<id>
TARGET_NAME = "splitwise.ziel_name"
MEMBERS = "splitwise.mitglieder"    # wer dort mitteilt, als JSON [{id, name}], ich zuerst; zum Anzeigen zwischengespeichert
ME = "splitwise.ich"                # meine Splitwise-Kennung
BEFORE = 4                          # Pruefung auf Doppelte: so viele Tage vor der Buchung ...
AFTER = 92                          # ... und so viele danach; in Splitwise wird oft erst Wochen spaeter eingetragen
PAGE = 200                          # Ausgaben je Abfrage; mehr Seiten, wenn es mehr gibt
MAX_PAGES = 10


class SplitwiseError(RuntimeError):
    """Splitwise ist nicht erreichbar, der Schluessel stimmt nicht oder die Ausgabe wurde abgelehnt."""


@dataclass
class Config:
    api_key: str = ""

    @property
    def ready(self) -> bool:
        return bool(self.api_key)


def from_values(values: dict) -> Config:
    return Config(api_key=str(values.get("api_key") or "").strip())


def config() -> Config:
    for entry in konten.accounts(ACCOUNT_TYPE):
        found = from_values(entry.get("werte", {}))
        if found.ready:
            return found
    return Config()


class Client:
    def __init__(self, cfg: Config, transport: httpx.BaseTransport | None = None, timeout: float = 20.0):
        if not cfg.ready:
            raise SplitwiseError("Splitwise ist noch nicht eingerichtet: API-Schlüssel unter „Konten“ eintragen.")
        self._http = httpx.Client(base_url=BASE, timeout=timeout, transport=transport,
                                  headers={"Authorization": f"Bearer {cfg.api_key}", "Accept": "application/json"})

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _call(self, method: str, path: str, **kwargs: Any) -> dict:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise SplitwiseError("Splitwise ist gerade nicht erreichbar.") from exc
        if response.status_code == 401:
            raise SplitwiseError("Splitwise lehnt den API-Schlüssel ab. Bitte unter „Konten“ prüfen.")
        if response.status_code == 429:
            raise SplitwiseError("Splitwise bremst gerade (zu viele Anfragen). Bitte in einer Minute noch einmal.")
        if response.status_code >= 400:
            raise SplitwiseError(f"Splitwise antwortet mit Fehler {response.status_code}.")
        try:
            data = response.json()
        except ValueError as exc:
            raise SplitwiseError("Splitwise hat unverständlich geantwortet.") from exc
        return data if isinstance(data, dict) else {}

    def me(self) -> dict:
        user = self._call("GET", "get_current_user").get("user") or {}
        if not user.get("id"):
            raise SplitwiseError("Splitwise nennt kein Konto zu diesem Schlüssel.")
        return {"id": int(user["id"]), "name": _name(user)}

    def friends(self) -> list[dict]:
        found = [{"id": int(f["id"]), "name": _name(f)} for f in self._call("GET", "get_friends").get("friends") or [] if f.get("id")]
        return sorted(found, key=lambda f: f["name"].lower())

    def groups(self) -> list[dict]:
        """Deine Gruppen mit ihren Mitgliedern. Gruppe 0 (Ausgaben ohne Gruppe) zaehlt nicht."""
        found = []
        for item in self._call("GET", "get_groups").get("groups") or []:
            if item.get("id"):
                found.append(_group(item))
        return sorted(found, key=lambda g: g["name"].lower())

    def group(self, group_id: int) -> dict:
        item = self._call("GET", f"get_group/{int(group_id)}").get("group") or {}
        if not item.get("id"):
            raise SplitwiseError("Diese Gruppe gibt es in Splitwise nicht (mehr).")
        return _group(item)

    def expenses_near(self, day: date, friend_id: int | None = None, before: int = BEFORE, after: int = AFTER,
                      group_id: int | None = None) -> list[dict]:
        """Ausgaben (nicht geloescht, keine Rueckzahlungen) von `before` Tagen vor bis `after` Tage nach `day`."""
        return self.expenses_between(day - timedelta(days=before), day + timedelta(days=after), friend_id=friend_id, group_id=group_id)

    def expenses_between(self, first: date, last: date, friend_id: int | None = None, group_id: int | None = None) -> list[dict]:
        """Ausgaben (nicht geloescht, keine Rueckzahlungen) mit Datum von `first` bis einschliesslich `last`."""
        params: dict[str, Any] = {"dated_after": first.isoformat(), "dated_before": (last + timedelta(days=1)).isoformat(), "limit": PAGE}
        if group_id:
            params["group_id"] = group_id
        elif friend_id:
            params["friend_id"] = friend_id
        out = []
        for page in range(MAX_PAGES):
            items = self._call("GET", "get_expenses", params={**params, "offset": page * PAGE}).get("expenses") or []
            for item in items:
                if item.get("deleted_at") or item.get("payment"):   # geloescht oder eine Rueckzahlung, keine Ausgabe
                    continue
                out.append({"id": item.get("id"), "betrag": str(item.get("cost") or "0"), "beschreibung": item.get("description") or "",
                            "datum": str(item.get("date") or "")[:10], "waehrung": item.get("currency_code") or ""})
            if len(items) < PAGE:
                break
        return out

    def create(self, *, cost: Decimal, description: str, day: date, shares: list[dict], group_id: int = 0,
               currency: str = "EUR") -> dict:
        """`shares`: je Beteiligtem {"id", "bezahlt", "schuldet"}; beide Spalten ergeben zusammen den Betrag."""
        if sum(Decimal(str(x["bezahlt"])) for x in shares) != cost or sum(Decimal(str(x["schuldet"])) for x in shares) != cost:
            raise SplitwiseError("Die Aufteilung ergibt nicht den Betrag.")
        body: dict[str, Any] = {"cost": f"{cost:.2f}", "description": description[:200], "date": f"{day.isoformat()}T12:00:00Z",
                                "currency_code": currency, "group_id": int(group_id or 0)}
        for index, share in enumerate(shares):
            body[f"users__{index}__user_id"] = int(share["id"])
            body[f"users__{index}__paid_share"] = f"{Decimal(str(share['bezahlt'])):.2f}"
            body[f"users__{index}__owed_share"] = f"{Decimal(str(share['schuldet'])):.2f}"
        data = self._call("POST", "create_expense", json=body)
        errors = data.get("errors") or {}
        problems = [str(text) for value in (errors.values() if isinstance(errors, dict) else [errors]) for text in (value if isinstance(value, list) else [value]) if text]
        expenses = data.get("expenses") or []
        if problems or not expenses:
            raise SplitwiseError("Splitwise hat die Ausgabe nicht angelegt" + (": " + "; ".join(problems) if problems else "."))
        return {"id": expenses[0].get("id")}


def _group(item: dict) -> dict:
    return {"id": int(item["id"]), "name": item.get("name") or f"Gruppe {item['id']}",
            "mitglieder": [{"id": int(m["id"]), "name": _name(m)} for m in item.get("members") or [] if m.get("id")]}


def _name(user: dict) -> str:
    return " ".join(part for part in (user.get("first_name"), user.get("last_name")) if part).strip() or user.get("email") or f"#{user.get('id')}"


def check(cfg: Config, transport: httpx.BaseTransport | None = None) -> str:
    with Client(cfg, transport) as client:
        me = client.me()
        friends = client.friends()
        groups = client.groups()
    count = lambda n, one, many: f"{n} {one if n == 1 else many}"   # noqa: E731
    return f"Verbunden als {me['name']}, {count(len(groups), 'Gruppe', 'Gruppen')} und {count(len(friends), 'Freund', 'Freunde')} in Splitwise."
