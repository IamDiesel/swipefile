"""Stapel scannen und trennen.

  .venv\\Scripts\\python scripts\\scan_stack.py                 scannt vom Einzug
  .venv\\Scripts\\python scripts\\scan_stack.py datei.pdf       nimmt ein vorhandenes PDF
  ... --trocken     trennt nur, uebergibt nichts an Paperless
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from brainmanager.ai.ollama import OllamaProvider
from brainmanager.ai.router import AIRouter
from brainmanager.config import Settings
from brainmanager.modules.briefe.escl import EsclScanner
from brainmanager.modules.briefe.pipeline import process_stack


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs="?", type=Path)
    parser.add_argument("--trocken", action="store_true")
    parser.add_argument("--einseitig", action="store_true")
    args = parser.parse_args()

    s = Settings.load()
    repo = Path(__file__).resolve().parent.parent
    stack = args.pdf
    if stack is None:
        stack = s.data_dir / "scan-eingang" / f"stapel_{datetime.now():%Y-%m-%d_%H%M%S}.pdf"
        pages = EsclScanner(s.scanner_host).scan_stack(stack, duplex=not args.einseitig)
        print(f"Gescannt: {pages} Seiten -> {stack}")

    router = AIRouter(local=OllamaProvider(s.ollama_url, s.ollama_chat_model,
                                           s.ollama_embed_model))
    report = process_stack(stack, data_dir=s.data_dir, compose_dir=repo, router=router,
                           deliver=not args.trocken, duplex=not args.einseitig)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
