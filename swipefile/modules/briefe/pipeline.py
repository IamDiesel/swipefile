"""Vom Stapel-PDF zu Einzeldokumenten.

Ordner unter BM_DATA_DIR:
  scan-eingang/           Stapel-PDFs (vom Scan oder hineinkopiert)
  stapel/<name>/          Original-Stapel, Bericht, alle Teile
  pruefen/                Teile mit unsicherem Schnitt (warten auf dich)
  paperless/consume/      sichere Teile; Paperless-ngx archiviert sie
Das Original bleibt immer erhalten.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from ...ai.base import DataClass
from ...ai.router import AIRouter
from .ocr import ocr_pages
from .paperless import consume_now
from .splitter import ai_decider, plan_parts, write_parts


def process_stack(stack_pdf: Path, *, data_dir: Path, compose_dir: Path, router: AIRouter,
                  deliver: bool = True, threshold: float = 0.75,
                  duplex: bool = True) -> dict:
    name = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    job_dir = data_dir / "stapel" / name
    job_dir.mkdir(parents=True, exist_ok=True)
    original = job_dir / "original.pdf"
    shutil.copyfile(stack_pdf, original)

    texts = ocr_pages(original, data_dir / "work", compose_dir)

    def extract(text, schema, *, instruction):
        # Briefe sind "nur lokal": Diese Entscheidung faellt nie in der Cloud.
        return router.extract(text, schema, instruction=instruction,
                              data_class=DataClass.LOCAL_ONLY, source=f"briefe/stapel/{name}")

    parts, boundaries, blank = plan_parts(texts, ai_decider(extract), threshold, duplex=duplex)
    write_parts(original, parts, job_dir / "teile", prefix=name)

    for part in parts:
        if not deliver or part.file is None:
            continue
        target = data_dir / ("pruefen" if part.needs_review else "paperless/consume")
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(part.file, target / part.file.name)

    if deliver and any(not part.needs_review for part in parts):
        consume_now(compose_dir)

    report = {
        "stapel": name,
        "seiten": len(texts),
        "duplex": duplex,
        "leerseiten": [i + 1 for i in blank],
        "dokumente": [{"datei": p.file.name if p.file else None,
                       "seiten": [i + 1 for i in p.pages],
                       "pruefen": p.needs_review, "hinweise": p.notes} for p in parts],
        "grenzen": [{**asdict(b), "page": b.page + 1} for b in boundaries],
    }
    (job_dir / "bericht.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
