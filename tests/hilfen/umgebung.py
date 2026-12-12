"""Die Umgebung fuer Ablauf- und Browsertests.

Diese Tests fahren die echte Schnittstelle gegen eine echte Datenbank. Damit dabei nie echte Daten beruehrt werden,
stellt einrichten() alles um, bevor brainmanager geladen wird: eine eigene Datenbank (ihr Name muss auf _test enden),
eigene Dateien in einem Arbeitsordner, keine Konten, keine Schluessel, keine erreichbare KI, Splitwise als Attrappe.

Wo die Datenbank laeuft, sagen BM_TEST_DB_HOST / BM_TEST_DB_PORT / BM_TEST_DB_PASSWORD. Ohne Angabe gelten die Werte
des Dienstes (im Container: db:5432 mit dem Passwort aus der .env), sonst 127.0.0.1:15432 mit dem Passwort "test".
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(os.environ.get("BM_TEST_DIR") or Path(tempfile.gettempdir()) / "bm-test")
URL = os.environ.get("BM_TEST_URL", "http://127.0.0.1:8021")          # der Testdienst fuer die Browsertests
PORT = int(URL.rsplit(":", 1)[1])
SPLITWISE_PORT = int(os.environ.get("BM_TEST_SPLITWISE_PORT", "8099"))
SPLITWISE_URL = f"http://127.0.0.1:{SPLITWISE_PORT}/api/v3.0/"   # die Attrappe (tests/hilfen/splitwise_attrappe.py)
DB_NAME = os.environ.get("BM_TEST_DB_NAME", "brainmanager_test")
SECRET_KEYS = ("ANTHROPIC_API_KEY", "PAPERLESS_API_TOKEN")
OWN_PREFIXES = ("BM_CALDAV", "BM_MAIL", "BM_GOOGLE_CLIENT", "BM_SPLITWISE", "BM_LOCAL_ONLY", "BM_OWNER", "BM_SICHERUNG", "BM_EXPORT", "BM_IMPORT", "BM_SCAN")


def einrichten(name: str = "ablauf", frisch: bool = True, db: str = "", **extra: object) -> None:
    """Stellt die Umgebung um. name trennt die Einstellungsdateien verschiedener Laeufe; extra setzt weitere Variablen.
    frisch=False laesst Konten und Einstellungen stehen (fuer Helfer, die neben dem laufenden Testdienst arbeiten).
    db: eine eigene Testdatenbank statt der gemeinsamen. Noetig fuer Tests, die die Warteschlange der KI im eigenen
    Prozess abarbeiten: In der gemeinsamen Datenbank griffe sonst auch der Testdienst nach ihren Auftraegen."""
    db = db or DB_NAME
    if not db.endswith("_test"):
        raise SystemExit("Die Testdatenbank muss auf _test enden: Tests laufen nie gegen echte Daten.")
    if not DB_NAME.endswith("_test"):
        raise SystemExit("Die Testdatenbank muss auf _test enden: Tests laufen nie gegen echte Daten.")
    WORK.mkdir(parents=True, exist_ok=True)
    host = os.environ.get("BM_TEST_DB_HOST") or os.environ.get("BM_DB_HOST") or "127.0.0.1"
    port = os.environ.get("BM_TEST_DB_PORT") or os.environ.get("BM_DB_PORT") or "15432"
    password = os.environ.get("BM_TEST_DB_PASSWORD") or os.environ.get("POSTGRES_PASSWORD") or "test"
    for key in list(os.environ):   # nichts vom echten Dienst erben, was nach aussen wirkt
        if key.startswith(OWN_PREFIXES):
            del os.environ[key]
    files = {"BM_KONTEN_DATEI": f"konten-{name}.json", "BM_EINSTELLUNGEN_DATEI": f"einst-{name}.json", "BM_KATEGORIEN_DATEI": "kategorien.json",
             "BM_SECRET_STORE": "geheim/anthropic_api_key", "BM_KEY_DROP": "schluessel-ablage", "BM_GOOGLE_TOKEN_DIR": "google", "BM_ANHANG_DIR": "anhaenge",
             "BM_SICHERUNG_DIR": f"sicherung-{name}", "BM_EXPORT_PATH": "export", "BM_IMPORT_ROOT": "import", "BM_SCAN_DIR": "scan", "BM_DATA_DIR": "daten"}
    os.environ.update({key: str(WORK / value) for key, value in files.items()})
    os.environ.update(BM_DB_NAME=db, BM_DB_HOST=host, BM_DB_PORT=str(port), POSTGRES_PASSWORD=password, BM_AI_MODE="local",
                      OLLAMA_URL="http://127.0.0.1:9", LLAMACPP_URL="http://127.0.0.1:9", PAPERLESS_API_URL="http://127.0.0.1:9",
                      BM_SCANNER_HOST="127.0.0.1:9",   # sonst gilt der voreingestellte Name des echten Scanners im Heimnetz
                      BM_SPLITWISE_URL=SPLITWISE_URL, **{key: "" for key in SECRET_KEYS})
    os.environ.update({key: str(value) for key, value in extra.items()})
    (WORK / "geheim").mkdir(exist_ok=True)
    if frisch:
        Path(os.environ["BM_KONTEN_DATEI"]).write_text("[]", encoding="utf-8")
        Path(os.environ["BM_EINSTELLUNGEN_DATEI"]).write_text("{}", encoding="utf-8")
    os.chdir(WORK)   # Settings.load() liest .env aus dem Arbeitsordner: hier liegt keine
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


def datenbank(neu: bool = False) -> None:
    """Legt die Testdatenbank an, falls es sie nicht gibt; neu=True wirft sie vorher weg. Nach einrichten() aufrufen."""
    import psycopg
    if not os.environ.get("BM_DB_NAME", "").endswith("_test"):
        raise SystemExit("Erst einrichten(): Die Testdatenbank ist nicht gesetzt.")
    name = os.environ["BM_DB_NAME"]
    base = dict(host=os.environ["BM_DB_HOST"], port=int(os.environ["BM_DB_PORT"]), user="brainmanager", password=os.environ["POSTGRES_PASSWORD"])
    with psycopg.connect(dbname="postgres", autocommit=True, **base) as conn:
        there = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if there and neu:
            conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()", (name,))
            conn.execute(f'DROP DATABASE "{name}"')
        if not there or neu:
            conn.execute(f'CREATE DATABASE "{name}"')
    from brainmanager.core import db as core
    with psycopg.connect(dbname=name, autocommit=True, **base) as conn:
        if conn.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone():
            conn.execute(core.SCHEMA)
        elif not conn.execute("SELECT to_regclass('abschnitt')").fetchone()[0]:
            # Ein Postgres ohne pgvector (manche Entwicklungsrechner): Die Vektorspalte wird zu Text, ihr Index entfaellt.
            # Die Tests rechnen keine Vektoren, weil keine KI erreichbar ist; alles andere am Schema bleibt gleich.
            import re
            conn.execute("CREATE DOMAIN vector AS text")   # damit auch andere Tabellen mit einer Vektorspalte entstehen koennen
            schema = core.SCHEMA.replace("CREATE EXTENSION IF NOT EXISTS vector;", "").replace("vector(1024)", "vector")
            conn.execute(re.sub(r"CREATE INDEX IF NOT EXISTS abschnitt_embedding ON abschnitt\s+USING hnsw \([^)]*\);", "", schema))


def dsn() -> str:
    """Verbindungsangabe zur Testdatenbank fuer psycopg.connect(). Nach einrichten() aufrufen."""
    if not os.environ.get("BM_DB_NAME", "").endswith("_test"):
        raise SystemExit("Erst einrichten(): Die Testdatenbank ist nicht gesetzt.")
    return (f"host={os.environ['BM_DB_HOST']} port={os.environ['BM_DB_PORT']} user=brainmanager "
            f"password={os.environ['POSTGRES_PASSWORD']} dbname={os.environ['BM_DB_NAME']}")


def aufgabe(conn, titel: str = "Testaufgabe") -> int:
    """Legt eine offene Aufgabe an (oder nimmt die mit diesem Titel) und gibt ihre Nummer zurueck."""
    from brainmanager.core import aufgaben
    aufgaben.ensure_schema(conn)
    row = conn.execute("SELECT id FROM aufgabe WHERE titel = %s ORDER BY id LIMIT 1", (titel,)).fetchone()
    if not row:   # mit einer Empfehlung in der Form, die der Dienst jeder Karte gibt: Ohne sie kann der Eingang die Karte nicht zeichnen
        import json
        from datetime import date
        from brainmanager.core import empfehlung
        rec = json.dumps(empfehlung.normalize({"aktion": "todo", "todo": {"schritte": ["Ansehen"]}}, date.today()))
        row = conn.execute("INSERT INTO aufgabe (titel, grund, status, empfehlung) VALUES (%s, '', 'offen', %s) RETURNING id", (titel, rec)).fetchone()
        conn.commit()
    return row[0]
