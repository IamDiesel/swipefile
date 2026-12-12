"""Texterkennung je Seite.

Nutzt OCRmyPDF/Tesseract aus dem Paperless-Container, damit unter Windows nichts
zusaetzlich installiert werden muss. Der Arbeitsordner ist als /work eingebunden.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from pypdf import PdfReader


class OcrError(RuntimeError):
    pass


def ocr_pages(pdf: Path, work_dir: Path, compose_dir: Path, languages: str = "deu+eng") -> list[str]:
    """Gibt den erkannten Text je Seite zurueck (Liste so lang wie das PDF)."""
    job = work_dir / "ocr"
    job.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(pdf, job / "in.pdf")
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "paperless", "ocrmypdf",
         "-l", languages, "--force-ocr", "--output-type", "pdf",
         # Rueckseiten kommen beim Duplex-Scan teils kopfueber an
         "--rotate-pages", "--rotate-pages-threshold", "2",
         "--sidecar", "/work/ocr/out.txt", "/work/ocr/in.pdf", "/work/ocr/out.pdf"],
        cwd=compose_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise OcrError(f"Texterkennung fehlgeschlagen: {result.stderr[-500:]}")
    pages = (job / "out.txt").read_text(encoding="utf-8", errors="replace").split("\f")
    count = len(PdfReader(pdf).pages)
    return (pages + [""] * count)[:count]
