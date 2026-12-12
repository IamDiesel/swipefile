"""Import-Dienst: Unterlagen kommen ueber die Oberflaeche ins Archiv.

Drei Wege, ein Ablauf:
  ordner   Ordner auf dem Rechner (unter der Importwurzel) uebernehmen, mit Vorschau
  upload   Dateien oder Fotos im Browser hochladen, auch vom Handy
  geteilt  Inhalte, die das Handy ueber "Teilen" schickt
  nachzug  Dokumente, die schon in Paperless liegen, aber noch keinen Steckbrief haben
  skript   ein Lauf von scripts/altbestand_import.py; die App zeigt seinen Fortschritt und
           uebernimmt die Auswertung

Jeder Weg legt einen Lauf (import_lauf) mit Dateien (import_datei) an. Ein Hintergrundlauf
arbeitet sie ab: an Paperless uebergeben -> warten, bis Paperless eingelesen hat -> Steckbrief
und Suchindex mit der lokalen KI. Der Stand steht in der Datenbank; nach einem Neustart geht es
dort weiter. Die Quelle bleibt immer unveraendert.

Stand einer Datei:
  vorschau     gefunden, wartet auf deine Bestaetigung (nur Ordner auf dem Server)
  extern       ein Skript uebergibt sie an Paperless; die App wartet, bis sie dort auftaucht
  wartet       wird als Naechstes an Paperless uebergeben
  uebergeben   liegt bei Paperless, Texterkennung laeuft
  eingelesen   im Archiv, Steckbrief fehlt noch
  ausgewertet  fertig
  doppelt      war schon im Archiv
  abgelehnt    nicht lesbar oder von Paperless abgewiesen (Grund steht dabei)
  unausgewertet im Archiv, aber die KI hat keinen Steckbrief geliefert
  abgebrochen  von dir gestoppt, bevor sie uebergeben wurde
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import time
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

import psycopg

from . import altbestand

SCHEMA = """
CREATE TABLE IF NOT EXISTS import_lauf (
    id         serial PRIMARY KEY,
    art        text NOT NULL,
    titel      text NOT NULL,
    status     text NOT NULL DEFAULT 'laeuft',
    optionen   jsonb NOT NULL DEFAULT '{}',
    ergebnis   jsonb NOT NULL DEFAULT '{}',
    meldung    text NOT NULL DEFAULT '',
    gestartet  timestamptz NOT NULL DEFAULT now(),
    beendet    timestamptz
);
CREATE TABLE IF NOT EXISTS import_datei (
    id            serial PRIMARY KEY,
    lauf_id       integer NOT NULL REFERENCES import_lauf ON DELETE CASCADE,
    quelle        text NOT NULL,
    name          text NOT NULL,
    digest        text NOT NULL DEFAULT '',
    groesse       bigint NOT NULL DEFAULT 0,
    status        text NOT NULL DEFAULT 'wartet',
    grund         text NOT NULL DEFAULT '',
    task_id       text,
    paperless_id  integer,
    karte         text NOT NULL DEFAULT 'immer',
    karten_ab     integer,
    kategorie     text,
    versuche      integer NOT NULL DEFAULT 0,
    geaendert     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS import_datei_lauf ON import_datei (lauf_id, status);
CREATE INDEX IF NOT EXISTS import_datei_dokument ON import_datei (paperless_id);
"""

KINDS = {"ordner": "Ordner", "upload": "Hochgeladen", "geteilt": "Geteilt", "nachzug": "Nachträglich ausgewertet",
         "scan": "Gescannt", "mail": "Aus Mails",
         "skript": "Per Skript"}
CARD_RULES = ("immer", "ab", "nie", "name")   # name: es gilt die Regel aus dem Dateinamen (Altbestand)
ACTIVE = ("extern", "wartet", "uebergeben", "eingelesen")
READ = ("eingelesen", "ausgewertet", "unausgewertet")   # liegt als Dokument im Archiv
RUNNING = ("prueft", "empfaengt", "laeuft")             # Lauf ist noch nicht abgeschlossen
RECEIVE_MINUTES = 20   # so lange darf zwischen zwei Lieferungen des Browsers Pause sein
EXTERN_HOURS = 3       # so lange darf ein Skript ohne Lebenszeichen bleiben
DONE_GOOD = ("ausgewertet",)
WINDOW = 6            # so viele Dateien liegen gleichzeitig bei Paperless
STALE_MINUTES = 60    # so lange darf Paperless fuer eine Datei brauchen
MAX_TRIES = 3         # so oft versucht die KI einen Steckbrief
UPLOAD_SUFFIXES = altbestand.SUFFIXES
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".tif", ".tiff")
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class ImportProblem(ValueError):
    """Eine Eingabe passt nicht; der Text ist fuer die Oberflaeche gedacht."""


class NotNow(RuntimeError):
    """Die Auswertung geht gerade nicht (lokale KI nicht erreichbar); spaeter wieder versuchen."""


_schema_ready = False


def ensure_schema(conn: psycopg.Connection, force: bool = False) -> None:
    global _schema_ready
    if _schema_ready and not force:
        return
    conn.execute(SCHEMA)
    conn.commit()
    _schema_ready = True


# ---- Ordner auf dem Rechner ---------------------------------------------------------------

def root() -> Path | None:
    """Die Importwurzel: der Ordner, den der Betreiber fuer Importe freigegeben hat."""
    path = Path(os.environ.get("BM_IMPORT_ROOT", "/import"))
    return path if path.is_dir() else None


def resolve(base: Path, relative: str) -> Path:
    """Pfad unterhalb der Importwurzel. Alles, was hinausfuehren wuerde, wird abgewiesen."""
    parts = [part for part in PurePosixPath((relative or "").replace("\\", "/")).parts if part not in ("/", ".")]
    if any(part == ".." for part in parts):
        raise ImportProblem("Der Pfad führt aus dem Importordner hinaus.")
    target = base.joinpath(*parts)
    if not target.resolve().is_relative_to(base.resolve()):
        raise ImportProblem("Der Pfad führt aus dem Importordner hinaus.")
    if not target.is_dir():
        raise ImportProblem(f"Den Ordner „{relative}“ gibt es nicht.")
    return target


def browse(base: Path, relative: str = "") -> dict:
    """Unterordner und Zahl der uebernehmbaren Dateien direkt in einem Ordner."""
    here = resolve(base, relative)
    prefix = "/".join(here.relative_to(base).parts)
    folders, files = [], 0
    try:
        entries = sorted(here.iterdir(), key=lambda entry: entry.name.lower())
    except OSError as exc:
        raise ImportProblem(f"Der Ordner ist nicht lesbar: {exc}") from exc
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            folders.append({"name": entry.name, "pfad": f"{prefix}/{entry.name}".strip("/")})
        elif entry.suffix.lower() in altbestand.SUFFIXES:
            files += 1
    return {"pfad": prefix, "ordner": folders, "dateien": files}


def slug(text: str | None) -> str:
    """Kurzes Wort fuer den Dateinamen (nur a-z und 0-9)."""
    swapped = (text or "").lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    return re.sub(r"[^a-z0-9]+", "", swapped)[:20] or "import"


def card_rule(cards: str, year: int | None) -> tuple[str, int | None]:
    if cards not in ("immer", "ab", "nie"):
        raise ImportProblem("Unbekannte Regel für Karten.")
    if cards == "ab":
        if not year or not 1990 <= int(year) <= 2100:
            raise ImportProblem("Bitte ein Jahr angeben, ab dem Karten entstehen sollen.")
        return "ab", int(year)
    return cards, None


def new_run(conn: psycopg.Connection, kind: str, title: str, options: dict | None = None,
            status: str = "laeuft") -> int:
    row = conn.execute("INSERT INTO import_lauf (art, titel, status, optionen) VALUES (%s, %s, %s, %s) RETURNING id",
                       (kind, title[:200], status, json.dumps(options or {}, ensure_ascii=False))).fetchone()
    conn.commit()
    return row[0]


def daily_run(conn: psycopg.Connection, kind: str, title: str, options: dict | None = None) -> int:
    """Ein Lauf je Tag fuer das, was tropfenweise kommt (Anhaenge aus Mails): Der heutige wird
    weiterverwendet und wieder geoeffnet, sonst entsteht ein neuer."""
    row = conn.execute("SELECT id FROM import_lauf WHERE art = %s AND gestartet::date = current_date "
                       "AND status IN ('laeuft', 'fertig') ORDER BY id DESC LIMIT 1", (kind,)).fetchone()
    if not row:
        return new_run(conn, kind, title, options)
    conn.execute("UPDATE import_lauf SET status = 'laeuft', beendet = NULL WHERE id = %s", (row[0],))
    conn.commit()
    return row[0]


def start_scan(conn: psycopg.Connection, base: Path, sources: list[dict], skip: list[str],
               cards: str, year: int | None) -> int:
    """Legt einen Ordner-Lauf an. Er wird erst geprueft (Vorschau) und kopiert nichts, bis du
    ihn bestaetigst."""
    if not sources:
        raise ImportProblem("Bitte mindestens einen Ordner auswählen.")
    rule, from_year = card_rule(cards, year)
    cleaned = []
    for source in sources:
        folder = resolve(base, str(source.get("pfad") or ""))
        cleaned.append({"pfad": "/".join(folder.relative_to(base).parts),
                        "kategorie": (source.get("kategorie") or "").strip() or None})
    names = [PurePosixPath(source["pfad"]).name or "Importordner" for source in cleaned]
    options = {"quellen": cleaned, "auslassen": [name.strip() for name in skip if name.strip()],
               "karte": rule, "karten_ab": from_year}
    return new_run(conn, "ordner", "Ordner " + ", ".join(names), options, status="prueft")


def known_digests(conn: psycopg.Connection, paperless_names: Iterable[str] = ()) -> set[str]:
    """Pruefsummen von allem, was schon uebernommen wurde: ueber die App oder das Skript."""
    known = {row[0] for row in conn.execute(
        "SELECT digest FROM import_datei WHERE status NOT IN ('vorschau', 'abgelehnt', 'abgebrochen', 'ersetzt') AND digest <> ''")}
    for name in paperless_names:
        if info := altbestand.parse(name):
            known.add(info["digest"])
    return known


def scan(conn: psycopg.Connection, run_id: int, base: Path, paperless_names: Iterable[str] = ()) -> dict:
    """Durchsucht die Ordner eines Laufs und legt die Vorschau an."""
    options = conn.execute("SELECT optionen FROM import_lauf WHERE id = %s", (run_id,)).fetchone()[0]
    conn.commit()
    roots, category_of = [], {}
    for source in options["quellen"]:
        hint = slug(source["kategorie"])
        category_of[hint] = source["kategorie"]
        roots.append((resolve(base, source["pfad"]), hint))
    items, left_out = altbestand.collect(roots, set(options["auslassen"]))
    known = known_digests(conn, paperless_names)
    new = [item for item in items if item.digest not in known]
    years: dict[str, int] = {}
    size = 0
    for item in new:
        bytes_ = item.source.stat().st_size
        size += bytes_
        years[str(item.year or "ohne")] = years.get(str(item.year or "ohne"), 0) + 1
        conn.execute(
            "INSERT INTO import_datei (lauf_id, quelle, name, digest, groesse, status, karte, karten_ab, kategorie) "
            "VALUES (%s, %s, %s, %s, %s, 'vorschau', %s, %s, %s)",
            (run_id, "/".join(item.source.relative_to(base).parts), item.target_name, item.digest, bytes_,
             options["karte"], options["karten_ab"], category_of.get(item.hint)))
    result = {"gefunden": len(items), "neu": len(new), "schon_da": len(items) - len(new),
              "mb": round(size / 1e6, 1), "jahre": dict(sorted(years.items())), "weggelassen": left_out}
    conn.execute("UPDATE import_lauf SET status = %s, ergebnis = %s, beendet = %s WHERE id = %s AND status = 'prueft'",
                 ("vorschau" if new else "fertig", json.dumps(result, ensure_ascii=False),
                  None if new else datetime.now().astimezone(), run_id))
    conn.commit()
    return result


def confirm(conn: psycopg.Connection, run_id: int) -> None:
    done = conn.execute("UPDATE import_lauf SET status = 'laeuft', gestartet = now() WHERE id = %s AND status = 'vorschau' "
                        "RETURNING id", (run_id,)).fetchone()
    if not done:
        raise ImportProblem("Dieser Lauf wartet nicht auf eine Bestätigung.")
    conn.execute("UPDATE import_datei SET status = 'wartet', geaendert = now() WHERE lauf_id = %s AND status = 'vorschau'",
                 (run_id,))
    conn.commit()


def cancel(conn: psycopg.Connection, run_id: int) -> int:
    """Stoppt einen Lauf. Was schon bei Paperless liegt, wird noch fertig archiviert und
    ausgewertet; nur der Rest entfaellt. Gibt zurueck, wie viele Dateien entfallen."""
    done = conn.execute("UPDATE import_lauf SET status = 'abgebrochen', beendet = now() WHERE id = %s "
                        "AND status IN ('prueft', 'vorschau', 'empfaengt', 'laeuft') RETURNING id", (run_id,)).fetchone()
    if not done:
        raise ImportProblem("Dieser Lauf ist schon beendet.")
    dropped = conn.execute("UPDATE import_datei SET status = 'abgebrochen', geaendert = now() WHERE lauf_id = %s "
                           "AND status IN ('vorschau', 'wartet', 'extern')", (run_id,)).rowcount
    conn.commit()
    return dropped


# ---- Hochladen und Teilen -----------------------------------------------------------------

def safe_filename(name: str) -> str:
    base = PurePosixPath((name or "").replace("\\", "/")).name
    stem, dot, suffix = base.rpartition(".")
    if not dot:
        stem, suffix = base, ""
    stem = re.sub(r"[^A-Za-z0-9ÄÖÜäöüß._ -]+", "_", stem).strip(" ._")[:80] or "dokument"
    return f"{stem}.{suffix.lower()}" if suffix else stem


def images_to_pdf(blobs: list[bytes]) -> bytes:
    """Mehrere Fotos werden ein Dokument: jede Aufnahme eine Seite, aufrecht gedreht."""
    from PIL import Image, ImageOps

    pages = []
    for blob in blobs:
        try:
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert("RGB")
        except Exception as exc:
            raise ImportProblem("Eines der Bilder ließ sich nicht lesen.") from exc
        image.thumbnail((2600, 2600))   # reicht fuer die Texterkennung, haelt die Datei klein
        pages.append(image)
    if not pages:
        raise ImportProblem("Kein Bild erhalten.")
    out = io.BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:], resolution=200.0)
    return out.getvalue()


def folder_name(relative: str, data: bytes, category: str | None) -> str:
    """Name fuer eine Datei aus einem gewaehlten Ordner. Er traegt wie beim Skript die Herkunft,
    einen Jahresordner aus dem Pfad und die Pruefsumme, damit dieselbe Datei wiedererkannt wird."""
    path = PurePosixPath((relative or "").replace("\\", "/"))
    year = next((int(part) for part in reversed(path.parts[:-1]) if altbestand.YEAR.match(part)), 0)
    return altbestand.Item(Path(safe_filename(path.name)), slug(category), year,
                           hashlib.sha256(data).hexdigest()[:12]).target_name


def add_upload(conn: psycopg.Connection, upload: Callable[[str, bytes], str], run_id: int, name: str,
               data: bytes, *, cards: str = "immer", year: int | None = None,
               category: str | None = None, source: str | None = None) -> dict:
    """Nimmt eine hochgeladene Datei an und uebergibt sie sofort an Paperless. source ist der
    Pfad im gewaehlten Ordner (nur zur Anzeige und zum Wiedererkennen)."""
    rule, from_year = card_rule(cards, year)
    clean = safe_filename(name)
    digest = hashlib.sha256(data).hexdigest()[:12]
    status, reason, task = "uebergeben", "", None
    if not clean.lower().endswith(UPLOAD_SUFFIXES):
        status, reason = "abgelehnt", "Dateityp wird nicht übernommen (nur PDF und Bilder)."
    elif not data:
        status, reason = "abgelehnt", "Die Datei ist leer."
    elif digest in known_digests(conn):
        status, reason = "doppelt", "Diese Datei wurde schon übernommen."
    else:
        try:
            task = upload(clean, data)
        except Exception as exc:   # Paperless nicht erreichbar oder Datei abgewiesen
            status, reason = "abgelehnt", f"Übergabe an Paperless fehlgeschlagen: {exc}"[:300]
    row = conn.execute(
        "INSERT INTO import_datei (lauf_id, quelle, name, digest, groesse, status, grund, task_id, karte, karten_ab, kategorie) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (run_id, (source or name)[:300], clean, digest, len(data), status, reason, task, rule, from_year,
         (category or "").strip() or None)).fetchone()
    conn.commit()
    return {"id": row[0], "name": clean, "quelle": source or name, "status": status, "grund": reason}


def known_sources(conn: psycopg.Connection, files: list[dict]) -> list[int]:
    """Welche Dateien einer Ordnerauswahl schon uebernommen sind, erkannt an Pfad und Groesse
    (ohne sie zu uebertragen). Gibt die Stellen in der Liste zurueck. Der Pfad darf laenger oder
    kuerzer sein als frueher, z. B. wenn diesmal ein Ordner weiter oben gewaehlt wurde."""
    by_size: dict[int, list[str]] = {}
    for source, size in conn.execute(
            "SELECT quelle, groesse FROM import_datei WHERE status NOT IN ('vorschau', 'abgelehnt', 'abgebrochen') AND groesse > 0"):
        by_size.setdefault(size, []).append("/" + source.replace("\\", "/").lstrip("/"))
    conn.commit()
    known = []
    for index, item in enumerate(files):
        path = "/" + str(item.get("pfad") or "").replace("\\", "/").lstrip("/")
        if any(old.endswith(path) or path.endswith(old) for old in by_size.get(int(item.get("groesse") or 0), ())):
            known.append(index)
    return known


def complete(conn: psycopg.Connection, run_id: int) -> None:
    """Der Browser hat alles geliefert: Der Lauf darf abschliessen, sobald nichts mehr offen ist."""
    conn.execute("UPDATE import_lauf SET status = 'laeuft' WHERE id = %s AND status = 'empfaengt'", (run_id,))
    conn.commit()


def register_external(conn: psycopg.Connection, title: str, files: list[tuple[str, str, int]],
                      options: dict | None = None) -> int | None:
    """Meldet einen Lauf an, den ein Skript ausfuehrt: files sind (Quelle, Name in Paperless,
    Groesse). Die App verfolgt, wann die Dateien in Paperless auftauchen, zeigt den Fortschritt
    und wertet sie aus. Gibt die Laufnummer zurueck, None wenn nichts Neues dabei ist."""
    waiting = {row[0] for row in conn.execute("SELECT name FROM import_datei WHERE status IN ('extern', 'eingelesen', 'ausgewertet')")}
    new = [item for item in files if item[1] not in waiting]
    conn.commit()
    if not new:
        return None
    run_id = new_run(conn, "skript", title, {"karte": "name", **(options or {})})
    for source, name, size in new:
        info = altbestand.parse(name) or {}
        conn.execute("INSERT INTO import_datei (lauf_id, quelle, name, digest, groesse, status, karte) "
                     "VALUES (%s, %s, %s, %s, %s, 'extern', 'name')", (run_id, source[:300], name, info.get("digest", ""), size))
    conn.commit()
    return run_id


def add_unindexed(conn: psycopg.Connection, documents: Iterable) -> int | None:
    """Legt einen Lauf fuer Dokumente an, die in Paperless liegen, aber keinen Steckbrief haben
    (z. B. frisch gescannt). Gibt die Laufnummer zurueck, None wenn nichts offen ist."""
    indexed = {row[0] for row in conn.execute("SELECT paperless_id FROM dokument")}
    queued = {row[0] for row in conn.execute(
        "SELECT paperless_id FROM import_datei WHERE paperless_id IS NOT NULL AND status = 'eingelesen'")}
    open_ = [doc for doc in documents if doc.id not in indexed and doc.id not in queued]
    conn.commit()
    if not open_:
        return None
    run_id = new_run(conn, "nachzug", f"{len(open_)} Dokumente aus dem Archiv")
    for doc in open_:
        conn.execute("INSERT INTO import_datei (lauf_id, quelle, name, status, paperless_id, karte) "
                     "VALUES (%s, %s, %s, 'eingelesen', %s, 'name')",
                     (run_id, doc.datei or f"Dokument {doc.id}", doc.datei or f"Dokument {doc.id}", doc.id))
    conn.commit()
    return run_id


# ---- Regel: Karte oder nur Archiv ---------------------------------------------------------

def kind_of(conn: psycopg.Connection, doc_id: int) -> str | None:
    """Die Art des Import-Laufs, ueber den dieses Dokument kam ("scan", "ordner", "mail", ...).
    None: Es kam nicht ueber den Import (z. B. direkt in Paperless abgelegt)."""
    row = conn.execute("SELECT l.art FROM import_datei f JOIN import_lauf l ON l.id = f.lauf_id "
                       "WHERE f.paperless_id = %s ORDER BY f.id DESC LIMIT 1", (doc_id,)).fetchone()
    return row[0] if row else None


def decide(rule: tuple | None, filename: str | None, document_date: date | None) -> bool:
    """Ob ein Dokument nur archiviert wird (keine Karte). rule ist (karte, karten_ab) aus dem
    Import oder None; dann gilt die Regel aus dem Dateinamen (Altbestand per Skript)."""
    if not rule or rule[0] not in ("immer", "ab", "nie"):
        return altbestand.archive_only(filename, document_date)
    if rule[0] == "immer":
        return False
    if rule[0] == "nie":
        return True
    year = document_date.year if document_date else (altbestand.parse(filename) or {}).get("year", 0)
    return year < (rule[1] or altbestand.CARDS_FROM_YEAR)


def archive_only(conn: psycopg.Connection, doc_id: int, filename: str | None, document_date: date | None) -> bool:
    try:
        rule = conn.execute("SELECT karte, karten_ab FROM import_datei WHERE paperless_id = %s ORDER BY id DESC LIMIT 1",
                            (doc_id,)).fetchone()
    except psycopg.errors.UndefinedTable:   # Import-Dienst noch nie benutzt
        conn.rollback()
        rule = None
    return decide(rule, filename, document_date)


# ---- Hintergrundlauf ----------------------------------------------------------------------

_last_names = 0.0   # wann zuletzt bei Paperless nach den Namen gefragt wurde


def _set(conn, file_id: int, status: str, reason: str = "", **more) -> None:
    columns = "".join(f", {key} = %s" for key in more)
    conn.execute(f"UPDATE import_datei SET status = %s, grund = %s, geaendert = now(){columns} WHERE id = %s",
                 (status, reason[:300], *more.values(), file_id))
    conn.commit()


def step(conn: psycopg.Connection, client, base: Path | None, index: Callable[[psycopg.Connection, int, str | None], None],
         try_lock: Callable[[psycopg.Connection], bool], unlock: Callable[[psycopg.Connection], None]) -> str:
    """Ein Arbeitsschritt. Gibt zurueck: "arbeit" (gleich weiter), "wartet" (Paperless oder die
    KI ist am Zug) oder "leer" (nichts mehr zu tun)."""
    busy = False

    # 1. Ordner pruefen (Vorschau)
    pending = conn.execute("SELECT id FROM import_lauf WHERE status = 'prueft' ORDER BY id LIMIT 1").fetchone()
    conn.commit()
    if pending:
        try:
            if base is None:
                raise ImportProblem("Der Importordner ist nicht eingebunden.")
            scan(conn, pending[0], base, [doc.datei for doc in client.documents()])
        except Exception as exc:
            conn.rollback()
            conn.execute("UPDATE import_lauf SET status = 'abgebrochen', meldung = %s, beendet = now() WHERE id = %s",
                         (f"Prüfung fehlgeschlagen: {exc}"[:300], pending[0]))
            conn.commit()
        return "arbeit"

    # 1b. Dateien, die ein Skript uebergibt: nachsehen, ob sie in Paperless angekommen sind
    global _last_names
    extern = conn.execute("SELECT id, name FROM import_datei WHERE status = 'extern'").fetchall()
    conn.commit()
    if extern and time.monotonic() - _last_names > 12:
        _last_names = time.monotonic()
        try:
            names = client.names()
        except Exception:
            names = {}   # Paperless gerade nicht erreichbar: beim naechsten Schritt wieder
        for file_id, name in extern:
            if name in names:
                _set(conn, file_id, "eingelesen", paperless_id=names[name])
                busy = True
        # meldet sich das Skript lange nicht mehr, gilt der Rest als nicht uebergeben
        conn.execute(
            "UPDATE import_datei d SET status = 'abgebrochen', grund = 'Vom Skript nicht übergeben.', geaendert = now() "
            "WHERE d.status = 'extern' AND NOT EXISTS (SELECT 1 FROM import_datei e WHERE e.lauf_id = d.lauf_id "
            "AND e.geaendert > now() - make_interval(hours => %s))", (EXTERN_HOURS,))
        conn.commit()

    # 2. Dateien aus Ordnern an Paperless uebergeben, nie mehr als WINDOW gleichzeitig
    in_flight = conn.execute("SELECT count(*) FROM import_datei WHERE status = 'uebergeben'").fetchone()[0]
    waiting = conn.execute(
        "SELECT d.id, d.quelle, d.name FROM import_datei d JOIN import_lauf l ON l.id = d.lauf_id "
        "WHERE d.status = 'wartet' AND l.status = 'laeuft' ORDER BY d.id LIMIT %s", (max(0, WINDOW - in_flight),)).fetchall()
    conn.commit()
    for file_id, source, name in waiting:
        busy = True
        try:
            if base is None:
                raise ImportProblem("Der Importordner ist nicht eingebunden.")
            data = (base / source).read_bytes()
        except (OSError, ImportProblem) as exc:
            _set(conn, file_id, "abgelehnt", f"Nicht lesbar: {exc}")
            continue
        try:
            _set(conn, file_id, "uebergeben", task_id=client.upload(name, data))
        except Exception as exc:
            _set(conn, file_id, "abgelehnt", f"Übergabe an Paperless fehlgeschlagen: {exc}")

    # 3. Nachfragen, was Paperless aus den uebergebenen Dateien gemacht hat
    handed = conn.execute("SELECT id, task_id, geaendert < now() - make_interval(mins => %s) FROM import_datei "
                          "WHERE status = 'uebergeben' ORDER BY id", (STALE_MINUTES,)).fetchall()
    conn.commit()
    for file_id, task_id, stale in handed:
        try:
            task = client.task(task_id) if task_id else None
        except Exception:
            task = None   # Paperless gerade nicht erreichbar: beim naechsten Schritt wieder
        if task and task["stand"] == "fertig" and task["dokument"]:
            _set(conn, file_id, "eingelesen", paperless_id=task["dokument"])
            busy = True
        elif task and task["stand"] == "fehler":
            if task["doppelt"] is not None:
                _set(conn, file_id, "doppelt", f"Schon im Archiv (Dokument {task['doppelt']})." if task["doppelt"] else "Schon im Archiv.")
            else:
                _set(conn, file_id, "abgelehnt", "Paperless: " + (task["meldung"] or "nicht eingelesen"))
            busy = True
        elif stale:
            _set(conn, file_id, "abgelehnt", "Paperless hat die Datei nicht verarbeitet.")
            busy = True

    # 4. Was eine andere Stelle (das Skript) inzwischen ausgewertet hat, gilt als erledigt.
    #    Danach ein Dokument selbst auswerten (Steckbrief, Suchindex).
    elsewhere = conn.execute(
        "UPDATE import_datei d SET status = 'ausgewertet', grund = '', geaendert = now() WHERE d.status = 'eingelesen' "
        "AND EXISTS (SELECT 1 FROM dokument k WHERE k.paperless_id = d.paperless_id)").rowcount
    conn.commit()
    busy = busy or elsewhere > 0
    ready = conn.execute("SELECT id, paperless_id, kategorie, versuche FROM import_datei WHERE status = 'eingelesen' "
                         "ORDER BY versuche, id LIMIT 1").fetchone()
    conn.commit()
    waits_for_ai = False
    if ready:
        file_id, doc_id, category, tries = ready
        if not try_lock(conn):
            waits_for_ai = True   # ein anderer Lauf (z. B. das Skript) wertet gerade aus
        else:
            try:
                index(conn, doc_id, category)
                _set(conn, file_id, "ausgewertet")
                busy = True
            except NotNow as exc:   # zaehlt nicht als Versuch: sobald die KI wieder da ist, geht es weiter
                conn.rollback()
                _set(conn, file_id, "eingelesen", f"Wartet auf die lokale KI: {exc}")
                waits_for_ai = True
            except Exception as exc:
                conn.rollback()
                final = tries + 1 >= MAX_TRIES
                _set(conn, file_id, "unausgewertet" if final else "eingelesen",
                     f"Auswertung fehlgeschlagen: {exc}", versuche=tries + 1)
                waits_for_ai = not final
            finally:
                unlock(conn)

    # 5. Laeufe abschliessen, in denen nichts mehr offen ist. Liefert ein Browser nichts mehr
    #    nach (Seite geschlossen), wird der Lauf mit dem abgeschlossen, was angekommen ist.
    conn.execute(
        "UPDATE import_lauf l SET status = 'laeuft', meldung = 'Die Übertragung aus dem Browser wurde unterbrochen. "
        "Wähle den Ordner noch einmal, dann wird nur der Rest übertragen.' WHERE l.status = 'empfaengt' "
        "AND l.gestartet < now() - make_interval(mins => %s) AND NOT EXISTS (SELECT 1 FROM import_datei d "
        "WHERE d.lauf_id = l.id AND d.geaendert > now() - make_interval(mins => %s))", (RECEIVE_MINUTES, RECEIVE_MINUTES))
    conn.execute("UPDATE import_lauf l SET status = 'fertig', beendet = now() WHERE l.status = 'laeuft' AND NOT EXISTS "
                 "(SELECT 1 FROM import_datei d WHERE d.lauf_id = l.id AND d.status = ANY(%s))", (list(ACTIVE),))
    conn.commit()
    if busy:
        return "arbeit"
    left = conn.execute("SELECT (SELECT count(*) FROM import_datei WHERE status = ANY(%s)) + "
                        "(SELECT count(*) FROM import_lauf WHERE status = 'empfaengt')", (list(ACTIVE),)).fetchone()[0]
    conn.commit()
    return "wartet" if left or waits_for_ai else "leer"


def has_work(conn: psycopg.Connection) -> bool:
    row = conn.execute("SELECT EXISTS (SELECT 1 FROM import_lauf WHERE status IN ('prueft', 'empfaengt')) OR EXISTS "
                       "(SELECT 1 FROM import_datei WHERE status = ANY(%s))", (list(ACTIVE),)).fetchone()
    conn.commit()
    return bool(row[0])


# ---- Sicht fuer die Oberflaeche -----------------------------------------------------------

STEPS = (("uebergabe", "Übergabe"), ("einlesen", "Einlesen"), ("steckbrief", "Steckbrief"), ("karte", "Karten"))


def file_steps(status: str, handed: bool, card: str | None) -> dict:
    """Stand der vier Schritte fuer eine Datei: ok | laeuft | wartet | fehler | entfaellt.
    handed: die Datei hat Paperless erreicht. card: Status der Aufgabe zum Dokument, falls es
    schon eine gibt ("abgelegt" heisst: nur archiviert, keine Karte)."""
    skip = "entfaellt"
    table = {
        "vorschau": ("wartet", "wartet", "wartet", "wartet"),
        "wartet": ("wartet", "wartet", "wartet", "wartet"),
        "extern": ("laeuft", "wartet", "wartet", "wartet"),
        "uebergeben": ("ok", "laeuft", "wartet", "wartet"),
        "eingelesen": ("ok", "ok", "wartet", "wartet"),
        "ausgewertet": ("ok", "ok", "ok", "ok" if card else "laeuft"),
        "unausgewertet": ("ok", "ok", "fehler", skip),
        "doppelt": ("ok" if handed else skip, skip, skip, skip),
        "abgelehnt": ("ok", "fehler", skip, skip) if handed else ("fehler", skip, skip, skip),
        "abgebrochen": (skip, skip, skip, skip),
    }
    steps = dict(zip((key for key, _ in STEPS), table.get(status, (skip,) * 4)))
    steps["karte_art"] = None if status != "ausgewertet" or not card else ("archiv" if card == "abgelegt" else "karte")
    return steps


def run_steps(status: str, counts: dict, total: int, early: int = 0, cards: tuple[int, int] = (0, 0)) -> list[dict]:
    """Stand der vier Schritte fuer einen Lauf. early: vor Paperless gescheitert. cards:
    (Karten im Eingang, nur archiviert). Jeder Schritt nennt, wie viele Dateien ihn hinter sich
    haben, wie viele er insgesamt bekommt und wie viele an ihm gescheitert sind."""
    n = lambda *states: sum(counts.get(state, 0) for state in states)
    dropped = n("abgebrochen", "ersetzt")   # ersetzt: nach einer neuen Trennung des Scans nicht mehr im Archiv
    late = max(0, n("abgelehnt") - early)
    documents = n("eingelesen", "ausgewertet", "unausgewertet")
    card_total = sum(cards)
    rows = [
        ("uebergabe", total - dropped, n("uebergeben", "doppelt") + documents + late, early, n("extern", "wartet") > 0, ""),
        ("einlesen", total - dropped - early, documents + n("doppelt"), late, n("uebergeben") > 0,
         f"{n('doppelt')} schon im Archiv" if n("doppelt") else ""),
        ("steckbrief", total - dropped - early - late - n("doppelt"), n("ausgewertet"), n("unausgewertet"), n("eingelesen") > 0, ""),
        ("karte", total - dropped - early - late - n("doppelt") - n("unausgewertet"), card_total, 0, n("ausgewertet") > card_total,
         " · ".join(part for part in (f"{cards[0]} im Eingang" if cards[0] else "", f"{cards[1]} nur Archiv" if cards[1] else "") if part)),
    ]
    names, steps = dict(STEPS), []
    open_run = status in RUNNING
    for key, whole, done, failed, working, note in rows:
        whole = max(whole, done + failed)
        if status in ("prueft", "vorschau"):
            state = "wartet"
        elif whole == 0:
            state = "wartet" if open_run else "entfaellt"
        elif done + failed >= whole:
            state = "fertig"
        elif working or done + failed > 0:
            state = "laeuft" if open_run or working else "offen"
        else:
            state = "wartet" if open_run else "offen"
        steps.append({"schritt": key, "name": names[key], "stand": state, "fertig": done, "gesamt": whole,
                      "fehler": failed, "hinweis": note})
    return steps


def _run_dict(row, counts: dict, seconds_per_document: float | None = None, early: int = 0,
              cards: tuple[int, int] = (0, 0)) -> dict:
    run_id, kind, title, status, options, result, message, started, ended = row
    done = sum(n for state, n in counts.items() if state not in ("vorschau", *ACTIVE))
    arrived = sum(counts.values())
    total = max(arrived, int((options or {}).get("erwartet") or 0)) if status == "empfaengt" else arrived
    read = done + counts.get("eingelesen", 0)   # von Paperless eingelesen oder dort abgewiesen
    open_ = total - done
    active = status in RUNNING or any(counts.get(state) for state in ACTIVE)
    return {"id": run_id, "art": kind, "art_name": KINDS.get(kind, kind), "titel": title, "status": status,
            "optionen": options, "ergebnis": result, "meldung": message,
            "gestartet": started.isoformat(timespec="seconds"), "beendet": ended.isoformat(timespec="seconds") if ended else None,
            "zahlen": counts, "gesamt": total, "angekommen": arrived, "eingelesen": read, "erledigt": done,
            "schritte": run_steps(status, counts, total, early, cards),
            "rest_sekunden": round(open_ * seconds_per_document) if active and seconds_per_document and open_ and status != "prueft" else None,
            "aktiv": active}


def pace(conn: psycopg.Connection) -> float | None:
    """Sekunden je ausgewertetem Dokument, gemessen an den letzten Auswertungen. None, solange
    es dafuer zu wenige gibt oder die letzte zu lange her ist."""
    times = [row[0] for row in conn.execute(
        "SELECT geaendert FROM import_datei WHERE status = 'ausgewertet' AND geaendert > now() - interval '30 minutes' "
        "ORDER BY geaendert DESC LIMIT 15")]
    if len(times) < 4:
        return None
    return max(1.0, (times[0] - times[-1]).total_seconds() / (len(times) - 1))


def overview(conn: psycopg.Connection, limit: int = 12) -> list[dict]:
    rows = conn.execute("SELECT id, art, titel, status, optionen, ergebnis, meldung, gestartet, beendet FROM import_lauf "
                        "ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
    counts: dict[int, dict] = {}
    for run_id, state, number in conn.execute(
            "SELECT lauf_id, status, count(*) FROM import_datei WHERE lauf_id = ANY(%s) GROUP BY 1, 2", ([row[0] for row in rows],)):
        counts.setdefault(run_id, {})[state] = number
    early, cards = _extras(conn, [row[0] for row in rows])
    speed = pace(conn)
    conn.commit()
    return [_run_dict(row, counts.get(row[0], {}), speed, early.get(row[0], 0), cards.get(row[0], (0, 0))) for row in rows]


def _extras(conn: psycopg.Connection, run_ids: list[int]) -> tuple[dict, dict]:
    """Je Lauf: wie viele Dateien schon vor Paperless gescheitert sind, und wie viele Dokumente
    eine Karte im Eingang bekommen haben bzw. nur archiviert wurden."""
    early = dict(conn.execute(
        "SELECT lauf_id, count(*) FROM import_datei WHERE lauf_id = ANY(%s) AND status = 'abgelehnt' "
        "AND task_id IS NULL AND paperless_id IS NULL GROUP BY 1", (run_ids,)).fetchall())
    cards = {run_id: (shown, filed) for run_id, shown, filed in conn.execute(
        "SELECT d.lauf_id, count(*) FILTER (WHERE a.status <> 'abgelegt'), count(*) FILTER (WHERE a.status = 'abgelegt') "
        "FROM import_datei d JOIN aufgabe a ON a.paperless_id = d.paperless_id "
        "WHERE d.lauf_id = ANY(%s) AND d.status = 'ausgewertet' GROUP BY 1", (run_ids,))}
    return early, cards


def details(conn: psycopg.Connection, run_id: int, limit: int = 600) -> dict:
    row = conn.execute("SELECT id, art, titel, status, optionen, ergebnis, meldung, gestartet, beendet FROM import_lauf "
                       "WHERE id = %s", (run_id,)).fetchone()
    if not row:
        raise LookupError("Diesen Lauf gibt es nicht.")
    counts = dict(conn.execute("SELECT status, count(*) FROM import_datei WHERE lauf_id = %s GROUP BY 1", (run_id,)).fetchall())
    # Auffaelliges zuerst, damit es auch bei langen Laeufen sichtbar bleibt
    files = conn.execute(
        "SELECT d.id, d.quelle, d.name, d.status, d.grund, d.groesse, d.paperless_id, k.titel, k.kategorie, k.datum, "
        "(d.task_id IS NOT NULL OR d.paperless_id IS NOT NULL), a.status "
        "FROM import_datei d LEFT JOIN dokument k ON k.paperless_id = d.paperless_id "
        "LEFT JOIN aufgabe a ON a.paperless_id = d.paperless_id WHERE d.lauf_id = %s "
        "ORDER BY (d.status IN ('abgelehnt', 'unausgewertet')) DESC, (d.status IN ('doppelt', 'abgebrochen')) DESC, "
        "(d.status IN ('uebergeben', 'eingelesen')) DESC, d.id LIMIT %s",
        (run_id, limit)).fetchall()
    early, cards = _extras(conn, [run_id])
    conn.commit()
    out = _run_dict(row, counts, pace(conn), early.get(run_id, 0), cards.get(run_id, (0, 0)))
    conn.commit()
    out["dateien"] = [{"id": f[0], "quelle": f[1], "name": f[2], "status": f[3], "grund": f[4], "groesse": f[5],
                       "paperless_id": f[6], "titel": f[7], "kategorie": f[8], "datum": f[9].isoformat() if f[9] else None,
                       "schritte": file_steps(f[3], bool(f[10]), f[11])}
                      for f in files]
    return out
