"""Kontenverwaltung: Zugaenge der Module, in der Oberflaeche gepflegt statt in der .env.

Jedes Modul meldet seine Kontotypen (siehe Module.account_types): welche Felder ein Zugang
braucht, welche davon geheim sind, und Vorlagen fuer bekannte Anbieter. Die Oberflaeche baut
daraus die Formulare; ein neues Modul bringt seine Kontotypen einfach mit.

Gespeichert wird lokal in einer Datei im Geheimnis-Ordner (nicht in der Dropbox, nicht im
Repository). Geheime Felder verlassen den Server nie wieder: Die Oberflaeche erfaehrt nur, dass
ein Passwort gesetzt ist. Zugaenge aus der .env gelten weiterhin und werden mit angezeigt.

Steht in der .env ein BM_KONTEN_SCHLUESSEL, liegt die Datei verschluesselt auf der Platte. Das
schuetzt vor einem versehentlich kopierten oder gesicherten Datenordner (der Schluessel liegt
woanders), nicht vor jemandem mit Zugriff auf den Rechner.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
from pathlib import Path
from typing import Any

FIELD_KINDS = ("text", "password", "number", "url")
KEY_ENV = "BM_KONTEN_SCHLUESSEL"
MARK = b"BMK1:"       # so beginnt die verschluesselte Datei
MIN_KEY = 24          # kuerzere Schluessel waeren zu erraten
_lock = threading.Lock()
log = logging.getLogger(__name__)


class AccountError(ValueError):
    """Die Eingabe passt nicht zum Kontotyp."""


def store_file() -> Path:
    return Path(os.environ.get("BM_KONTEN_DATEI", "/secrets/konten.json"))


def field(name: str, label: str, kind: str = "text", *, required: bool = True,
          default: str = "", hint: str = "") -> dict[str, Any]:
    if kind not in FIELD_KINDS:
        raise ValueError(f"Unbekannte Feldart: {kind}")
    return {"name": name, "label": label, "art": kind, "pflicht": required, "standard": default,
            "hinweis": hint}


def account_type(key: str, title: str, fields: list[dict], *, hint: str = "",
                 templates: list[dict] | None = None, single: bool = False,
                 login: dict | None = None, testable: bool = True) -> dict[str, Any]:
    """Beschreibung eines Kontotyps. `single`: davon gibt es hoechstens einen Zugang.
    `login` beschreibt eine Anmeldung im Browser (z. B. OAuth), die auf diesem Zugang aufbaut:
    {"titel": ..., "start": Adresse + Kontoname, "trennen": Adresse + Kontoname, "hinweis": ...}.
    Welche Konten so verbunden sind, meldet das Modul ueber Module.connected()."""
    return {"typ": key, "titel": title, "felder": fields, "hinweis": hint,
            "vorlagen": templates or [], "einmalig": single, "anmeldung": login,
            "pruefbar": testable}


# ---- Ablage ------------------------------------------------------------------------------

def _cipher():
    """Die Verschluesselung fuer die Datei, oder None: kein (brauchbarer) Schluessel in der .env,
    oder die Bibliothek fehlt. Aus dem Schluessel wird der eigentliche Schluessel abgeleitet; so
    geht jede lange Zufallsfolge."""
    raw = os.environ.get(KEY_ENV, "").strip()
    if len(raw) < MIN_KEY:
        return None
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        return None
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest()))


def _library() -> bool:
    try:
        import cryptography.fernet  # noqa: F401
    except ImportError:
        return False
    return True


def _load() -> tuple[list[dict], str]:
    """Liest die Datei. Zweiter Wert: "" (lesbar), "fehlt" (keine Datei) oder "gesperrt" (die
    Datei ist verschluesselt, der Schluessel fehlt aber oder passt nicht)."""
    try:
        raw = store_file().read_bytes()
    except OSError:
        return [], "fehlt"
    encrypted = raw.startswith(MARK)
    if encrypted:
        cipher = _cipher()
        if cipher is None:
            return [], "gesperrt"
        try:
            raw = cipher.decrypt(raw[len(MARK):])
        except Exception:   # falscher Schluessel oder beschaedigte Datei
            return [], "gesperrt"
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return [], "gesperrt" if encrypted else ""
    return [entry for entry in data if isinstance(entry, dict) and entry.get("id")], ""


def secure() -> bool:
    """Schreibt eine bisher offene Datei einmal verschluesselt neu, sobald es einen Schluessel gibt
    (beim Start des Dienstes). Gibt zurueck, ob dabei etwas umgeschrieben wurde."""
    with _lock:
        try:
            if _cipher() is None or store_file().read_bytes().startswith(MARK):
                return False
        except OSError:
            return False
        found, problem = _load()
        if problem or not found:
            return False
        _write(found)
        return True


def _read(strict: bool = False) -> list[dict]:
    """strict: vor dem Schreiben. Eine Datei, die sich nicht entschluesseln laesst, darf nicht mit
    einer leeren Liste ueberschrieben werden; sonst waeren alle Zugaenge verloren."""
    found, problem = _load()
    if problem == "gesperrt":
        if strict:
            raise AccountError("Die Zugangsdaten sind verschlüsselt, aber der Schlüssel fehlt oder passt nicht. "
                               f"Bitte {KEY_ENV} in der .env prüfen; bis dahin wird nichts überschrieben.")
        log.warning("Zugangsdaten nicht lesbar: verschluesselt, aber %s fehlt oder passt nicht", KEY_ENV)
    return found


def _write(accounts: list[dict]) -> None:
    path = store_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    data = json.dumps(accounts, ensure_ascii=False, indent=1).encode("utf-8")
    cipher = _cipher()
    if cipher is not None:
        data = MARK + cipher.encrypt(data)
        if cipher.decrypt(data[len(MARK):]) != json.dumps(accounts, ensure_ascii=False, indent=1).encode("utf-8"):
            raise OSError("Verschluesselung nicht pruefbar")   # nie eine Datei schreiben, die sich nicht zuruecklesen laesst
    temp.write_bytes(data)
    try:
        temp.chmod(0o600)
    except OSError:
        pass
    temp.replace(path)


def protection() -> dict[str, Any]:
    """Fuer die Einstellungen: liegt die Datei verschluesselt da, und wenn nicht, woran es haengt."""
    raw = os.environ.get(KEY_ENV, "").strip()
    try:
        encrypted = store_file().read_bytes()[:len(MARK)] == MARK
        exists = True
    except OSError:
        encrypted, exists = False, False
    _, problem = _load()
    return {"verschluesselt": encrypted, "datei": exists, "schluessel": len(raw) >= MIN_KEY, "schluessel_zu_kurz": 0 < len(raw) < MIN_KEY,
            "bibliothek": _library(), "gesperrt": problem == "gesperrt"}


def accounts(kind: str | None = None) -> list[dict]:
    """Gespeicherte Zugaenge MIT geheimen Werten; nur fuer die Module, nie fuer die Oberflaeche."""
    return [entry for entry in _read() if kind is None or entry.get("typ") == kind]


def get(account_id: str) -> dict:
    for entry in _read():
        if entry["id"] == account_id:
            return entry
    raise LookupError(f"Konto {account_id} nicht gefunden")


# ---- Pruefen und Speichern ---------------------------------------------------------------

def clean(spec: dict, values: dict[str, Any], previous: dict[str, Any] | None = None) -> dict:
    """Prueft die Eingabe gegen den Kontotyp. Ein leeres geheimes Feld behaelt beim Aendern den
    bisherigen Wert, damit du das Passwort nicht jedes Mal neu eingeben musst."""
    result: dict[str, Any] = {}
    for item in spec["felder"]:
        name, kind = item["name"], item["art"]
        value = values.get(name)
        # auch Passwoerter ohne Rand-Leerzeichen: beim Einfuegen haengt oft ein Leerzeichen oder Zeilenumbruch an
        value = "" if value is None else str(value).strip()
        if kind == "password" and not value and previous:
            value = previous.get(name, "")
        if not value:
            value = str(item["standard"] or "")
        if not value and item["pflicht"]:
            raise AccountError(f"„{item['label']}“ fehlt")
        if value and kind == "number":
            if not value.isdigit() or not 0 < int(value) < 65536:
                raise AccountError(f"„{item['label']}“ muss eine Zahl sein")
        if value and kind == "url":
            local = value.startswith(("http://localhost", "http://127.0.0.1"))
            if not (value.startswith("https://") or local):
                raise AccountError(f"„{item['label']}“ muss mit https:// beginnen")
        if len(value) > 2000:
            raise AccountError(f"„{item['label']}“ ist zu lang")
        result[name] = value
    return result


def save(spec: dict, values: dict[str, Any], account_id: str | None = None) -> dict:
    """Legt einen Zugang an oder aendert ihn. Gibt den gespeicherten Eintrag zurueck."""
    with _lock:
        stored = _read(strict=True)
        if account_id:
            entry = next((e for e in stored if e["id"] == account_id), None)
            if entry is None or entry.get("typ") != spec["typ"]:
                raise LookupError(f"Konto {account_id} nicht gefunden")
            entry["werte"] = clean(spec, values, entry.get("werte"))
        else:
            if spec["einmalig"] and any(e.get("typ") == spec["typ"] for e in stored):
                raise AccountError(f"„{spec['titel']}“ gibt es schon; bitte den vorhandenen ändern")
            entry = {"id": secrets.token_hex(4), "typ": spec["typ"],
                     "werte": clean(spec, values)}
            stored.append(entry)
        _write(stored)
        return entry


def delete(account_id: str) -> dict:
    with _lock:
        stored = _read(strict=True)
        entry = next((e for e in stored if e["id"] == account_id), None)
        if entry is None:
            raise LookupError(f"Konto {account_id} nicht gefunden")
        _write([e for e in stored if e["id"] != account_id])
        return entry


# ---- Sicht fuer die Oberflaeche ----------------------------------------------------------

def public(entry: dict, spec: dict) -> dict:
    """Ein Zugang ohne geheime Werte. `gesetzt` nennt die geheimen Felder, die belegt sind."""
    values = entry.get("werte", {})
    secret = {item["name"] for item in spec["felder"] if item["art"] == "password"}
    shown = {name: value for name, value in values.items() if name not in secret}
    return {"id": entry["id"], "typ": entry["typ"], "quelle": "oberflaeche",
            "name": shown.get("name") or shown.get("user") or shown.get("url") or spec["titel"],
            "werte": shown, "gesetzt": sorted(name for name in secret if values.get(name))}
