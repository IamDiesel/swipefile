"""Sicherung: alles, was BrainManager selbst weiss, in eine Datei, und zurueck.

Gesichert werden die Datenbank von BrainManager (Karten, Vorgaenge, Vertraege, Zuordnungen, Kommentare, Termine,
Wissen, Regeln, Zahlungen und Splitwise-Karten ... - jede Tabelle, auch kuenftige), die Einstellungen (auch die fuer
Splitwise) und eigenen Kategorien und auf Wunsch die Mail-Anhaenge sowie die Zugaenge (Postfaecher, Kalender, Google,
Splitwise-Schluessel). Die Dokumente selbst liegen in Paperless und dessen Archivordner; die sichert
Paperless mit seinem eigenen Export.

Eine Sicherung ist eine ZIP-Datei im Sicherungsordner (BM_SICHERUNG_DIR, im Container /sicherung). Sie enthaelt je
Tabelle eine CSV-Datei mit Spaltenkopf und ein Verzeichnis (manifest.json). Beim Wiederherstellen werden nur Spalten
uebernommen, die es noch gibt; so passt eine Sicherung auch nach einem Update der App.

Wiederherstellen ersetzt den ganzen Stand. Vorher entsteht deshalb immer eine Sicherung des jetzigen Stands.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg

from .zeit import local_zone

FORMAT = 1
AUTO_SETTING = "sicherung.taeglich"
KEEP_AUTO = 14            # so viele automatische Sicherungen bleiben liegen
NAME = re.compile(r"^brainmanager-sicherung-\d{4}-\d{2}-\d{2}_\d{6}(-[a-z]+)?(-\d+)?\.zip$")


def folder() -> Path:
    return Path(os.environ.get("BM_SICHERUNG_DIR", "/sicherung"))


def host_folder() -> str:
    """Wie der Sicherungsordner auf deinem Rechner heisst (nur zur Anzeige)."""
    return os.environ.get("BM_SICHERUNG_HOST", "") or str(folder())


def _files() -> dict[str, Path]:
    """Einzelne Dateien neben der Datenbank: Einstellungen und eigene Kategorien."""
    return {"einstellungen.json": Path(os.environ.get("BM_EINSTELLUNGEN_DATEI", "/secrets/einstellungen.json")),
            "kategorien.json": Path(os.environ.get("BM_KATEGORIEN_DATEI", "/secrets/kategorien.json"))}


def _secrets() -> dict[str, Path]:
    """Zugaenge: nur auf ausdruecklichen Wunsch in der Sicherung (Passwoerter, Erneuerungs-Token)."""
    return {"konten.json": Path(os.environ.get("BM_KONTEN_DATEI", "/secrets/konten.json")),
            "google": Path(os.environ.get("BM_GOOGLE_TOKEN_DIR", "/secrets/google"))}


def _attachments() -> Path:
    return Path(os.environ.get("BM_ANHANG_DIR", "/secrets/anhaenge"))


def tables(conn: psycopg.Connection) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name").fetchall()]


def _columns(conn: psycopg.Connection, table: str) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position", (table,)).fetchall()]


def _quote(name: str) -> str:
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise ValueError(f"Unerwarteter Name: {name!r}")
    return f'"{name}"'


def _add_tree(archive: zipfile.ZipFile, root: Path, prefix: str) -> int:
    count = 0
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, f"{prefix}/{path.relative_to(root).as_posix()}")
                count += 1
    elif root.is_file():
        archive.write(root, prefix)
        count = 1
    return count


def create(conn: psycopg.Connection, *, accounts: bool = False, attachments: bool = True, kind: str = "",
           now: datetime | None = None) -> dict[str, Any]:
    """Schreibt eine Sicherung in den Sicherungsordner und gibt ihre Beschreibung zurueck.
    kind: leer (von Hand), "auto" (taeglich) oder "vorher" (vor einer Wiederherstellung)."""
    stamp = (now or datetime.now(timezone.utc)).astimezone(local_zone())   # Ortszeit, nicht die Zeit des Containers
    base = f"brainmanager-sicherung-{stamp:%Y-%m-%d_%H%M%S}" + (f"-{kind}" if kind else "")
    target = folder()
    target.mkdir(parents=True, exist_ok=True)
    name, number = base + ".zip", 1
    while (target / name).exists():   # zwei Sicherungen in derselben Sekunde: keine ueberschreibt die andere
        number += 1
        name = f"{base}-{number}.zip"
    temp = target / (name + ".teil")
    counts: dict[str, int] = {}
    files = []
    conn.commit()   # die Lesetransaktion unten muss frisch beginnen
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")   # ein Stand fuer alle Tabellen
                for table in tables(conn):
                    with archive.open(f"db/{table}.csv", "w") as out, conn.cursor().copy(
                            f"COPY {_quote(table)} TO STDOUT WITH (FORMAT csv, HEADER true, NULL '\\N')") as copy:
                        for chunk in copy:
                            out.write(bytes(chunk))
                    counts[table] = conn.execute(f"SELECT count(*) FROM {_quote(table)}").fetchone()[0]
            for label, path in _files().items():
                if path.is_file():
                    archive.write(path, f"dateien/{label}")
                    files.append(label)
            attached = _add_tree(archive, _attachments(), "anhaenge") if attachments else 0
            secret = []
            if accounts:
                for label, path in _secrets().items():
                    if _add_tree(archive, path, f"zugaenge/{label}"):
                        secret.append(label)
            manifest = {"format": FORMAT, "erstellt": stamp.isoformat(timespec="seconds"), "art": kind or "hand", "tabellen": counts,
                        "dateien": files, "anhaenge": attached, "zugaenge": secret}
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        temp.replace(target / name)
    finally:
        if temp.exists():
            temp.unlink()
    if kind == "auto":
        prune()
    return describe(target / name)


def describe(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        manifest = {}
    return {"name": path.name, "groesse": path.stat().st_size, "erstellt": manifest.get("erstellt"), "art": manifest.get("art", "?"),
            "zeilen": sum((manifest.get("tabellen") or {}).values()), "tabellen": len(manifest.get("tabellen") or {}),
            "zahlungen": (manifest.get("tabellen") or {}).get("zahlung", 0), "karten": (manifest.get("tabellen") or {}).get("splitwise_karte", 0),
            "anhaenge": manifest.get("anhaenge", 0), "zugaenge": bool(manifest.get("zugaenge")), "lesbar": bool(manifest)}


def listing() -> list[dict[str, Any]]:
    """Die Sicherungen im Ordner, neueste zuerst."""
    if not folder().is_dir():
        return []
    return [describe(path) for path in sorted(folder().glob("brainmanager-sicherung-*.zip"), reverse=True) if NAME.match(path.name)]


def prune(keep: int = KEEP_AUTO) -> int:
    """Loescht die aeltesten automatischen Sicherungen, bis keep uebrig sind. Von Hand angelegte bleiben."""
    auto = sorted((path for path in folder().glob("brainmanager-sicherung-*-auto*.zip") if NAME.match(path.name)), reverse=True)
    for path in auto[keep:]:
        path.unlink()
    return max(0, len(auto) - keep)


def last_auto() -> datetime | None:
    found = sorted((path for path in folder().glob("brainmanager-sicherung-*-auto*.zip") if NAME.match(path.name)), reverse=True) if folder().is_dir() else []
    return datetime.fromtimestamp(found[0].stat().st_mtime, timezone.utc) if found else None


def auto_due(now: datetime | None = None) -> bool:
    last = last_auto()
    return last is None or (now or datetime.now(timezone.utc)) - last > timedelta(hours=20)


def _path(name: str) -> Path:
    if not NAME.match(name):
        raise ValueError("Unbekannte Sicherung.")
    path = folder() / name
    if not path.is_file():
        raise LookupError("Diese Sicherung gibt es nicht (mehr).")
    return path


def restore(conn: psycopg.Connection, name: str, *, accounts: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Ersetzt den ganzen Stand durch den der Sicherung. Vorher wird der jetzige Stand gesichert (Name in "vorher").
    Zugaenge werden nur zurueckgeholt, wenn die Sicherung sie enthaelt und accounts gesetzt ist."""
    path = _path(name)
    with zipfile.ZipFile(path) as archive:
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except KeyError as exc:
            raise ValueError("Diese Datei ist keine Sicherung von BrainManager.") from exc
        if manifest.get("format") != FORMAT:
            raise ValueError("Diese Sicherung stammt aus einer anderen Version und lässt sich hier nicht einspielen.")
        safety = create(conn, accounts=True, attachments=True, kind="vorher", now=now)
        present = set(tables(conn))
        loaded, skipped = {}, []
        with conn.transaction():
            conn.execute("SET LOCAL session_replication_role = replica")   # Fremdschluessel erst am Ende pruefen, Reihenfolge egal
            if present:
                conn.execute("TRUNCATE " + ", ".join(_quote(table) for table in sorted(present)) + " RESTART IDENTITY CASCADE")
            for entry in archive.namelist():
                match = re.fullmatch(r"db/([a-z_][a-z0-9_]*)\.csv", entry)
                if not match:
                    continue
                table = match.group(1)
                if table not in present:
                    skipped.append(table)
                    continue
                current = _columns(conn, table)
                header = next(csv.reader(io.TextIOWrapper(archive.open(entry), encoding="utf-8", newline="")), None)
                if not header:
                    continue
                options = "FORMAT csv, NULL '\\N'"
                if all(column in current for column in header):
                    # der Normalfall: die Datei unveraendert in die Tabelle (NULL und leerer Text bleiben unterscheidbar)
                    with archive.open(entry) as raw, conn.cursor().copy(
                            f"COPY {_quote(table)} ({', '.join(_quote(c) for c in header)}) FROM STDIN WITH ({options}, HEADER true)") as copy:
                        while chunk := raw.read(1 << 20):
                            copy.write(chunk)
                    rows = conn.execute(f"SELECT count(*) FROM {_quote(table)}").fetchone()[0]
                else:
                    # eine Spalte gibt es nicht mehr: nur die uebrigen uebernehmen
                    keep = [index for index, column in enumerate(header) if column in current]
                    reader = csv.reader(io.TextIOWrapper(archive.open(entry), encoding="utf-8", newline=""))
                    next(reader)
                    rows = 0
                    with conn.cursor().copy(f"COPY {_quote(table)} ({', '.join(_quote(header[i]) for i in keep)}) FROM STDIN WITH ({options})") as copy:
                        buffer = io.StringIO()
                        writer = csv.writer(buffer, lineterminator="\n")
                        for row in reader:
                            writer.writerow([row[index] for index in keep])
                            rows += 1
                            if buffer.tell() > 1 << 20:
                                copy.write(buffer.getvalue())
                                buffer.seek(0)
                                buffer.truncate()
                        copy.write(buffer.getvalue())
                loaded[table] = rows
            for table in present:   # Zaehler der Nummern hinter den hoechsten Wert setzen
                for (column,) in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s "
                                              "AND column_default LIKE 'nextval(%%'", (table,)).fetchall():
                    conn.execute(f"SELECT setval(pg_get_serial_sequence(%s, %s), coalesce((SELECT max({_quote(column)}) FROM {_quote(table)}), 1), "
                                 f"(SELECT max({_quote(column)}) FROM {_quote(table)}) IS NOT NULL)", (table, column))
        restored_files = []
        for label, path_out in _files().items():
            if f"dateien/{label}" in archive.namelist():
                path_out.parent.mkdir(parents=True, exist_ok=True)
                path_out.write_bytes(archive.read(f"dateien/{label}"))
                restored_files.append(label)
        attached = 0
        root = _attachments()
        for entry in archive.namelist():
            if entry.startswith("anhaenge/") and not entry.endswith("/"):
                out = (root / entry[len("anhaenge/"):]).resolve()
                if root.resolve() not in out.parents:
                    continue   # nichts ausserhalb des Anhangordners schreiben
                out.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, open(out, "wb") as sink:
                    shutil.copyfileobj(source, sink)
                attached += 1
        secret = []
        if accounts:
            for label, path_out in _secrets().items():
                members = [entry for entry in archive.namelist() if entry == f"zugaenge/{label}" or entry.startswith(f"zugaenge/{label}/")]
                for entry in members:
                    out = path_out if entry == f"zugaenge/{label}" else path_out / entry[len(f"zugaenge/{label}/"):]
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(archive.read(entry))
                if members:
                    secret.append(label)
    return {"tabellen": loaded, "zeilen": sum(loaded.values()), "uebersprungen": skipped, "dateien": restored_files, "anhaenge": attached,
            "zugaenge": secret, "vorher": safety["name"], "erstellt": manifest.get("erstellt")}
