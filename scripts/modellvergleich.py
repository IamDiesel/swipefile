"""Vergleicht lokale Modelle an den Dokumenten im Archiv und schreibt einen Bericht.

  .venv\\Scripts\\python scripts\\modellvergleich.py qwen3.5:4b qwen3.8:27b
  .venv\\Scripts\\python scripts\\modellvergleich.py qwen3.8:27b --dokumente 2 3 6

Archiv, Aufgaben und Suchindex bleiben unveraendert. Fehlende Modelle vorher laden:
  ollama pull qwen3.8:27b
Ein grosses Modell passt kaum auf die 6-GB-Grafikkarte und rechnet dann ueberwiegend im
Arbeitsspeicher; das dauert je Dokument mehrere Minuten. Docker Desktop braucht selbst
Arbeitsspeicher: Wenn es knapp wird, vorher andere Programme schliessen.
"""

import argparse
import json
from datetime import date, datetime
from pathlib import Path

import httpx

from brainmanager.ai.ollama import OllamaProvider
from brainmanager.config import Settings
from brainmanager.core import modelltest
from brainmanager.core.db import connect


def installed_models(url: str) -> set[str]:
    return {model["name"] for model in httpx.get(f"{url}/api/tags", timeout=10).json()["models"]}


def load_documents(only: list[int] | None) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT d.paperless_id, d.titel, d.kategorie, d.absender, d.datum, "
            "string_agg(a.text, E'\\n\\n' ORDER BY a.nr) FILTER (WHERE a.nr > 0) "
            "FROM dokument d JOIN abschnitt a ON a.paperless_id = d.paperless_id "
            "GROUP BY d.paperless_id ORDER BY d.paperless_id").fetchall()
    return [{"id": row[0], "titel": row[1], "kategorie": row[2], "absender": row[3],
             "datum": row[4].isoformat() if row[4] else "", "text": row[5] or ""}
            for row in rows if not only or row[0] in only]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("modelle", nargs="+", help="Ollama-Modellnamen, z. B. qwen3.8:27b")
    parser.add_argument("--dokumente", nargs="*", type=int, help="nur diese Paperless-IDs")
    parser.add_argument("--zeitlimit", type=int, default=1800, help="Sekunden je KI-Aufruf")
    args = parser.parse_args()

    settings = Settings.load()
    available = installed_models(settings.ollama_url)
    missing = [m for m in args.modelle
               if m not in available and f"{m}:latest" not in available]
    if missing:
        raise SystemExit("Diese Modelle sind noch nicht geladen: " + ", ".join(missing)
                         + "\nLaden mit:  " + "  &&  ".join(f"ollama pull {m}" for m in missing))
    documents = load_documents(args.dokumente)
    if not documents:
        raise SystemExit("Keine Dokumente im Index gefunden.")

    def make_extract(model: str):
        return OllamaProvider(settings.ollama_url, model, settings.ollama_embed_model,
                              timeout=args.zeitlimit).extract

    today = date.today()
    print(f"{len(documents)} Dokumente, Modelle: {', '.join(args.modelle)}")
    results = modelltest.run(args.modelle, documents, make_extract, today, progress=print)

    target = settings.data_dir.parent / "logs"
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    report = target / f"modellvergleich-{stamp}.md"
    report.write_text(modelltest.report(results, documents, today), encoding="utf-8")
    (target / f"modellvergleich-{stamp}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Bericht: {report}")


if __name__ == "__main__":
    main()
