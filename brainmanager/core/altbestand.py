"""Altbestand: vorhandene Unterlagen aus Ordnern ins Archiv uebernehmen.

Die Dateien werden KOPIERT, die Quelle bleibt unveraendert. Jede Kopie bekommt einen Namen, an
dem BrainManager sie spaeter als Altbestand erkennt:

    altbestand__<hinweis>__<jahr>__<pruefsumme>__<urspruenglicher name>.pdf

- hinweis: aus welchem Ordner sie stammt (z. B. "steuer"); legt bei Bedarf die Kategorie fest.
- jahr: ein Jahresordner im Pfad ("2019"), sonst 0000. Nur Rueckfall, wenn im Dokument kein
  Datum steht.
- pruefsumme: erkennt dieselbe Datei wieder, auch unter anderem Namen oder in einem zweiten Ordner.

Altbestand vor dem Stichjahr wird nur archiviert (Steckbrief, Suche, Vertragserkennung) und
erzeugt keine Karte im Eingang. Alles ab dem Stichjahr wird wie ein neuer Brief behandelt.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PREFIX = "altbestand"
SUFFIXES = (".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff")
CARDS_FROM_YEAR = 2026
# Ordner-Hinweis -> feste Kategorie. Ohne Eintrag entscheidet die KI anhand des Inhalts.
HINT_CATEGORY = {"steuer": "Steuer", "versicherung": "Versicherung"}
NAME = re.compile(rf"^{PREFIX}__(?P<hint>[a-z0-9]+)__(?P<year>\d{{4}})__(?P<digest>[0-9a-f]{{12}})__")
YEAR = re.compile(r"^(19|20)\d{2}$")


@dataclass(frozen=True)
class Item:
    source: Path
    hint: str
    year: int
    digest: str

    @property
    def target_name(self) -> str:
        stem = re.sub(r"[^A-Za-z0-9ÄÖÜäöüß._ -]+", "_", self.source.stem).strip(" ._")[:80] or "dokument"
        return f"{PREFIX}__{self.hint}__{self.year:04d}__{self.digest}__{stem}{self.source.suffix.lower()}"


def parse(filename: str | None) -> dict | None:
    """Liest Hinweis, Jahr und Pruefsumme aus dem Namen einer Altbestand-Kopie."""
    match = NAME.match(filename or "")
    if not match:
        return None
    return {"hint": match["hint"], "year": int(match["year"]), "digest": match["digest"]}


def digest_of(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()[:12]


def year_from(path: Path, root: Path) -> int:
    """Der innerste Jahresordner zwischen Quelle und Datei, sonst 0."""
    for part in reversed(path.relative_to(root).parts[:-1]):
        if YEAR.match(part):
            return int(part)
    return 0


def collect(roots: list[tuple[Path, str]], skip_folders: set[str] = frozenset()) -> tuple[list[Item], dict]:
    """Alle uebernehmbaren Dateien, jede nur einmal. Dazu eine Zaehlung dessen, was wegfaellt."""
    skip = {name.lower() for name in skip_folders}
    items: dict[str, Item] = {}
    left_out = {"ausgelassene_ordner": 0, "andere_dateitypen": {}, "doppelt": 0, "leer": 0}
    for root, hint in roots:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if skip & {part.lower() for part in path.relative_to(root).parts[:-1]}:
                left_out["ausgelassene_ordner"] += 1
                continue
            suffix = path.suffix.lower()
            if suffix not in SUFFIXES:
                kinds = left_out["andere_dateitypen"]
                kinds[suffix or "(ohne)"] = kinds.get(suffix or "(ohne)", 0) + 1
                continue
            try:
                if path.stat().st_size == 0:
                    left_out["leer"] += 1
                    continue
                digest = digest_of(path)
            except OSError:   # z. B. eine Datei, die nur in der Cloud liegt und sich nicht laden laesst
                left_out["nicht_lesbar"] = left_out.get("nicht_lesbar", 0) + 1
                continue
            if digest in items:
                left_out["doppelt"] += 1
                continue
            items[digest] = Item(path, hint, year_from(path, root), digest)
    return list(items.values()), left_out


def category_for(filename: str | None) -> str | None:
    """Feste Kategorie aus dem Ordner-Hinweis, falls es eine gibt."""
    info = parse(filename)
    return HINT_CATEGORY.get(info["hint"]) if info else None


def archive_only(filename: str | None, document_date: date | None,
                 cards_from_year: int = CARDS_FROM_YEAR) -> bool:
    """Ob ein Dokument nur archiviert wird. Gilt fuer Altbestand vor dem Stichjahr; ohne Datum
    im Dokument zaehlt der Jahresordner, und ohne beides gilt es als alt."""
    info = parse(filename)
    if not info:
        return False
    year = document_date.year if document_date else info["year"]
    return year < cards_from_year
