"""Scanlauf: ein Stapel aus dem Einzug wird zu einzelnen Dokumenten im Archiv.

Ablauf: scannen (oder ein Stapel-PDF hochladen) -> Text je Seite erkennen -> die lokale KI
bestimmt, wo ein neues Dokument beginnt -> bei unsicheren Stellen fragst du nach, sonst geht es
gleich weiter -> jedes Dokument wird an Paperless uebergeben und laeuft als Importlauf durch
(Einlesen, Steckbrief, Karte).

Alles bleibt auf diesem Rechner. Der Stapel und kleine Vorschaubilder der Seiten liegen unter
BM_SCAN_DIR (Vorgabe: der lokale Geheimnisspeicher), bis der Lauf uebergeben oder verworfen ist;
das Original-PDF des Stapels bleibt danach als Sicherung liegen.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import psycopg
from PIL import Image
from pypdf import PdfReader, PdfWriter

from ..modules.briefe import splitter
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS scanlauf (
    id          serial PRIMARY KEY,
    erstellt    timestamptz NOT NULL DEFAULT now(),
    quelle      text NOT NULL,                      -- scanner | datei
    status      text NOT NULL DEFAULT 'scannt',     -- scannt, liest, trennt, pruefen, uebergibt, fertig, fehler, verworfen
    duplex      boolean NOT NULL DEFAULT true,
    karten      text NOT NULL DEFAULT 'immer',
    seiten      integer NOT NULL DEFAULT 0,
    gelesen     integer NOT NULL DEFAULT 0,
    plan        jsonb NOT NULL DEFAULT '{}',
    fehler      text NOT NULL DEFAULT '',
    import_lauf integer
);
"""
ACTIVE = ("scannt", "liest", "trennt", "uebergibt")
TURNED_FILE = "gedreht.json"
THRESHOLD = 0.75      # darunter fragt der Lauf nach, statt selbst zu schneiden
MAX_PAGES = 200


class ScanProblem(RuntimeError):
    """Etwas, das du beheben kannst (kein Papier, kein Text, Datei unlesbar)."""


@tabellen.once("scanlauf")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


def base() -> Path:
    return Path(os.environ.get("BM_SCAN_DIR", "/secrets/scan"))


def folder(run_id: int) -> Path:
    return base() / f"{run_id:05d}"


# ---- Seiten lesen -------------------------------------------------------------------------------

def _tesseract(image: bytes, run: Callable = subprocess.run) -> str:
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "seite.jpg"
        path.write_bytes(image)
        try:
            done = run(["tesseract", str(path), "stdout", "-l", "deu+eng", "--psm", "3"],
                       capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ScanProblem(f"Die Texterkennung ist fehlgeschlagen: {exc}") from exc
    return done.stdout if done.returncode == 0 else ""


def _words(text: str) -> int:
    return len(splitter.WORD.findall(text))


COMMON = frozenset("""der die das und ist von mit für den dem des ein eine einer eines im in zu zur zum auf
an als auch bei bis nicht oder sie ihre ihr ihnen wir uns sich es am aus nach vom wird werden wurde
sind hat haben dass über unter per seite the and of to for is on with your you this that page""".split())


def readable(text: str) -> int:
    """Wie viele gaengige Woerter im Text stehen. Eine kopfueber gelesene Seite liefert zwar
    Buchstaben, aber keine Woerter: Daran ist sie zu erkennen."""
    return sum(word in COMMON for word in text.lower().split())


def page_text(image: bytes, ocr: Callable[[bytes], str] = _tesseract) -> tuple[str, bool]:
    """Text einer gescannten Seite und ob sie kopfueber lag. Rueckseiten kommen beim beidseitigen
    Scan teils kopfueber an. Liest die Erkennung keine gaengigen Woerter, wird die Seite gedreht
    noch einmal gelesen und die bessere Lesung genommen; so verschwindet eine bedruckte Rueckseite
    nicht als Leerseite und liefert keinen Buchstabensalat."""
    text = ocr(image)
    if readable(text) >= 3:
        return text, False
    turned = io.BytesIO()
    Image.open(io.BytesIO(image)).rotate(180).save(turned, "JPEG", quality=85)
    other = ocr(turned.getvalue())
    better = (readable(other), _words(other)) > (readable(text), _words(text))
    return (other, True) if better else (text, False)


def _thumbnail(image: bytes, upside_down: bool) -> bytes:
    picture = Image.open(io.BytesIO(image))
    if upside_down:
        picture = picture.rotate(180)
    picture.thumbnail((900, 900))
    out = io.BytesIO()
    picture.convert("L").save(out, "JPEG", quality=60)
    return out.getvalue()


def _page_image(page) -> bytes | None:
    """Das Bild einer gescannten Seite (das groesste auf der Seite), als JPEG."""
    try:
        images = sorted(page.images, key=lambda item: len(item.data), reverse=True)
    except Exception:   # beschaedigte oder ungewoehnliche Seite: dann eben ohne Bild
        return None
    if not images:
        return None
    data = images[0].data
    if data[:2] == b"\xff\xd8":
        return data
    out = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("L").save(out, "JPEG", quality=85)
    return out.getvalue()


def read_pages(pdf: Path, target: Path, *, ocr: Callable[[bytes], str] = _tesseract,
               progress: Callable[[int, int], None] | None = None) -> list[str]:
    """Text je Seite des Stapels. Seiten mit eingebettetem Text werden direkt gelesen, gescannte
    ueber die lokale Texterkennung. Legt zu jeder Seite ein kleines Vorschaubild ab."""
    try:
        reader = PdfReader(pdf)
        pages = list(reader.pages)
    except Exception as exc:
        raise ScanProblem("Die Datei ist kein lesbares PDF.") from exc
    if not pages:
        raise ScanProblem("Das PDF hat keine Seiten.")
    if len(pages) > MAX_PAGES:
        raise ScanProblem(f"Der Stapel hat {len(pages)} Seiten; mehr als {MAX_PAGES} auf einmal gehen nicht.")
    target.mkdir(parents=True, exist_ok=True)
    texts, turned_pages = [], []
    for number, page in enumerate(pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        image, turned = _page_image(page), False
        if readable(text) < 3 and image:   # kein eingebetteter Text: gescannte Seite
            text, turned = page_text(image, ocr)
        if image:
            try:
                (target / f"seite-{number + 1:03d}.jpg").write_bytes(_thumbnail(image, turned))
            except Exception:
                pass   # ohne Vorschau geht es auch
        texts.append(text)
        if turned:
            turned_pages.append(number)
        if progress:
            progress(number + 1, len(pages))
    try:   # fuer spaetere Vorschaubilder (Trennung nachtraeglich aendern): welche Seiten kopfueber lagen
        (target / TURNED_FILE).write_text(json.dumps(turned_pages), encoding="utf-8")
    except OSError:
        pass
    return texts


def previews(run_id: int) -> int:
    """Stellt die Vorschaubilder eines Laufs aus dem aufbewahrten Stapel wieder her (sie werden nach
    dem Ablegen weggeraeumt). Ohne Texterkennung, also schnell. Gibt die Zahl der Seiten zurueck."""
    path = folder(run_id)
    original = path / "stapel.pdf"
    if not original.is_file():
        raise ScanProblem("Der gescannte Stapel ist nicht mehr da.")
    try:
        pages = list(PdfReader(original).pages)
    except Exception as exc:
        raise ScanProblem("Der gescannte Stapel ist nicht lesbar.") from exc
    try:
        turned = set(json.loads((path / TURNED_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        turned = set()
    for number, page in enumerate(pages):
        file = path / f"seite-{number + 1:03d}.jpg"
        if file.is_file():
            continue
        image = _page_image(page)
        if image:
            try:
                file.write_bytes(_thumbnail(image, number in turned))
            except Exception:
                pass
    return len(pages)


# ---- Plan: wo beginnt ein neues Dokument --------------------------------------------------------

def make_plan(texts: list[str], decide: splitter.Decider, duplex: bool) -> dict[str, Any]:
    """Der Vorschlag der KI: Leerseiten, Seiten mit Inhalt und jede Stelle zwischen zwei Seiten mit
    Urteil und Sicherheit. Unsichere Stellen bekommen keine Entscheidung; die triffst du."""
    _, boundaries, blank = splitter.plan_parts(texts, decide, THRESHOLD, duplex=duplex)
    content = [n for n in range(len(texts)) if n not in blank]
    previous = dict(zip(content[1:], content))
    # Seiten, auf denen die Texterkennung Buchstaben, aber kein einziges gaengiges Wort fand: oft eine
    # leere Rueckseite, auf der die Vorderseite durchscheint. Sie bleiben drin; du siehst sie markiert.
    unreadable = [n for n in content if readable(texts[n]) == 0]
    return {"leer": blank, "inhalt": content, "duplex": duplex, "unlesbar": unreadable,
            "anfang": {str(n): " ".join(texts[n].split())[:160] for n in content},
            "grenzen": [{"seite": b.page, "davor": previous[b.page], "neu": b.new_document,
                         "sicherheit": round(b.confidence, 2), "grund": b.reason[:200],
                         "entscheidung": None} for b in boundaries]}


def questions(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Stellen, an denen die KI unsicher war und du noch nicht entschieden hast."""
    return [b for b in plan.get("grenzen", [])
            if b["sicherheit"] < THRESHOLD and b["entscheidung"] is None]


def decide(plan: dict[str, Any], answers: dict[int, bool]) -> dict[str, Any]:
    """Traegt deine Entscheidungen ein: Seite -> beginnt dort ein neues Dokument?"""
    for boundary in plan.get("grenzen", []):
        if boundary["seite"] in answers:
            boundary["entscheidung"] = bool(answers[boundary["seite"]])
    return plan


def arrange(plan: dict[str, Any], cuts: set[int], dropped: set[int], kept_blank: set[int]) -> dict[str, Any]:
    """Deine Trennung aus der Pruefung, vollstaendig: vor welchen Seiten ein neues Dokument beginnt,
    welche Seiten wegbleiben und welche als leer erkannten Seiten doch dazugehoeren (alles 0-basiert).
    Danach ist keine Stelle mehr offen."""
    blank = set(plan.get("leer") or [])
    content = sorted(set(plan.get("inhalt") or []) | (kept_blank & blank))
    unknown = (cuts | dropped) - set(content) | (kept_blank - blank - set(content))
    if unknown:
        raise ValueError(f"Seite {min(unknown) + 1} gehört nicht zu diesem Stapel.")
    if not set(content) - dropped:
        raise ValueError("Es bleibt keine Seite übrig.")
    plan["inhalt"], plan["leer"] = content, sorted(blank - kept_blank)
    plan["weg"], plan["schnitte"] = sorted(dropped), sorted(cuts)
    for boundary in plan.get("grenzen", []):
        boundary["entscheidung"] = boundary["seite"] in cuts
    return plan


def parts_of(plan: dict[str, Any]) -> list[list[int]]:
    """Die Dokumente als Seitenlisten. Hast du die Trennung geprueft, gilt genau sie; sonst an jeder
    Stelle deine Entscheidung und, wo du keine getroffen hast, das Urteil der KI. Eine weggelassene
    Seite fehlt; begann mit ihr ein Dokument, beginnt es mit der naechsten."""
    content = plan.get("inhalt") or []
    if "schnitte" in plan:
        cut = set(plan["schnitte"])
    else:
        cut = {b["seite"] for b in plan.get("grenzen", [])
               if (b["entscheidung"] if b["entscheidung"] is not None else b["neu"])}
    dropped = set(plan.get("weg") or [])
    parts: list[list[int]] = []
    fresh = True
    for index, page in enumerate(content):
        if index and page in cut:
            fresh = True
        if page in dropped:
            continue
        if fresh:
            parts.append([page])
            fresh = False
        else:
            parts[-1].append(page)
    return parts


def review(plan: dict[str, Any], pages: int) -> list[dict[str, Any]]:
    """Jede Seite des Stapels fuer die Pruefung, in ihrer Reihenfolge: ob sie leer ist, wegbleibt, ein
    Dokument beginnt, und was die KI an dieser Stelle meinte (Seitenzahlen wie angezeigt, ab 1)."""
    content, dropped = set(plan.get("inhalt") or []), set(plan.get("weg") or [])
    starts = {part[0] for part in parts_of({**plan, "weg": []})}
    judged = {b["seite"]: b for b in plan.get("grenzen", [])}
    unreadable, duplex = set(plan.get("unlesbar") or []), bool(plan.get("duplex"))
    total = max([pages, *(n + 1 for n in content), *(n + 1 for n in plan.get("leer") or [])])
    out = []
    for n in range(total):
        b = judged.get(n)
        out.append({"seite": n + 1, "leer": n not in content, "weg": n in dropped, "neu": n in starts,
                    "rueckseite": duplex and n % 2 == 1, "unlesbar": n in unreadable,
                    "anfang": plan.get("anfang", {}).get(str(n), ""),
                    "ki": {"neu": b["neu"], "sicherheit": b["sicherheit"], "grund": b["grund"]} if b else None})
    return out


def write_parts(pdf: Path, parts: list[list[int]], label: str, stamp: str = "") -> list[tuple[str, bytes]]:
    """Schneidet den Stapel in Einzeldokumente. Gibt Dateiname und Inhalt je Dokument zurueck.
    stamp: ein Vermerk in den Angaben der Datei. Er macht sie unterscheidbar von einer frueheren
    Fassung mit denselben Seiten; sonst hielte das Archiv sie fuer ein schon bekanntes Dokument."""
    reader = PdfReader(pdf)
    files = []
    for number, pages in enumerate(parts, start=1):
        writer = PdfWriter()
        for index in pages:
            writer.add_page(reader.pages[index])
        if stamp:
            writer.add_metadata({"/Subject": stamp})
        out = io.BytesIO()
        writer.write(out)
        files.append((f"Scan {label} Teil {number:02d}.pdf", out.getvalue()))
    return files


# ---- Laeufe in der Datenbank --------------------------------------------------------------------

def create(conn: psycopg.Connection, source: str, duplex: bool, cards: str) -> int:
    status = "scannt" if source == "scanner" else "liest"
    row = conn.execute("INSERT INTO scanlauf (quelle, status, duplex, karten) VALUES (%s, %s, %s, %s) "
                       "RETURNING id", (source, status, duplex, cards)).fetchone()
    conn.commit()
    return row[0]


def update(conn: psycopg.Connection, run_id: int, **fields: Any) -> None:
    if "plan" in fields:
        fields["plan"] = json.dumps(fields["plan"], ensure_ascii=False)
    if "fehler" in fields:
        fields["fehler"] = str(fields["fehler"])[:400]
    columns = ", ".join(f"{name} = %s" for name in fields)
    conn.execute(f"UPDATE scanlauf SET {columns} WHERE id = %s", (*fields.values(), run_id))
    conn.commit()


COLUMNS = ["id", "erstellt", "quelle", "status", "duplex", "karten", "seiten", "gelesen", "plan",
           "fehler", "import_lauf"]


def _view(row: tuple) -> dict[str, Any]:
    run = dict(zip(COLUMNS, row))
    plan = run.pop("plan") or {}
    parts = parts_of(plan)
    run["erstellt"] = run["erstellt"].isoformat(timespec="seconds")
    run["aktiv"] = run["status"] in ACTIVE
    run["leerseiten"] = [n + 1 for n in plan.get("leer", [])]
    run["dokumente"] = [{"seiten": [n + 1 for n in pages], "anfang": plan.get("anfang", {}).get(str(pages[0]), "")}
                        for pages in parts]
    run["fragen"] = [{"seite": b["seite"] + 1, "davor": b["davor"] + 1, "vorschlag_neu": b["neu"],
                      "grund": b["grund"]} for b in questions(plan)]
    # die ganze Trennung zum Pruefen, solange der Lauf auf dich wartet
    run["trennung"] = review(plan, run["seiten"]) if run["status"] == "pruefen" and plan.get("inhalt") else []
    return run


def get(conn: psycopg.Connection, run_id: int) -> dict[str, Any]:
    row = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM scanlauf WHERE id = %s", (run_id,)).fetchone()
    if not row:
        raise LookupError(f"Scanlauf {run_id} nicht gefunden")
    return _view(row)


def plan_of(conn: psycopg.Connection, run_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT plan FROM scanlauf WHERE id = %s", (run_id,)).fetchone()
    if not row:
        raise LookupError(f"Scanlauf {run_id} nicht gefunden")
    return row[0] or {}


def recent(conn: psycopg.Connection, limit: int = 6) -> list[dict[str, Any]]:
    """Die letzten Laeufe; was noch laeuft oder auf dich wartet, zuerst."""
    rows = conn.execute(
        f"SELECT {', '.join(COLUMNS)} FROM scanlauf WHERE status <> 'verworfen' "
        "ORDER BY status IN ('scannt', 'liest', 'trennt', 'pruefen', 'uebergibt') DESC, id DESC LIMIT %s",
        (limit,)).fetchall()
    return [_view(row) for row in rows]


def busy(conn: psycopg.Connection) -> bool:
    return conn.execute("SELECT 1 FROM scanlauf WHERE status = ANY(%s) LIMIT 1", (list(ACTIVE),)).fetchone() is not None


def interrupted(conn: psycopg.Connection) -> int:
    """Nach einem Neustart: Laeufe, die mitten in der Arbeit standen, als unterbrochen markieren."""
    done = conn.execute("UPDATE scanlauf SET status = 'fehler', fehler = 'Durch einen Neustart unterbrochen. "
                        "Der Stapel liegt noch im Scan-Ordner; bitte neu starten.' WHERE status = ANY(%s)",
                        (list(ACTIVE),)).rowcount
    conn.commit()
    return done


def clean_up(run_id: int, keep_original: bool = True) -> None:
    """Raeumt die Vorschaubilder weg; das Original des Stapels bleibt als Sicherung."""
    path = folder(run_id)
    if not path.is_dir():
        return
    if not keep_original:
        shutil.rmtree(path, ignore_errors=True)
        return
    for file in path.glob("seite-*.jpg"):
        file.unlink(missing_ok=True)
