"""Probelauf: Taugt Graphiti als Tatsachen-Graph fuer BrainManager, mit den lokalen Modellen?

Liest eine Handvoll Briefe als Episoden ein (Steckbrief und Kurzfassung, nie das ganze Dokument),
misst Zeit, Fehler und was dabei an Knoten und Tatsachen entsteht, stellt Probefragen und prueft,
ob die Trennung nach Kategorien haelt. Aendert nichts an BrainManager; der Graph liegt in einer
eigenen Datenbank (docker-compose.graphiti.yml) und laesst sich jederzeit wegwerfen.

Im Container von BrainManager starten (siehe docs/graphiti-probelauf.md):

  python scripts/graphiti_probe.py --trocken              zeigt nur, was eingelesen wuerde
  python scripts/graphiti_probe.py --anzahl 30            Probelauf mit 30 Briefen
  python scripts/graphiti_probe.py --nur-fragen           nur die Probefragen noch einmal stellen

Der Bericht mit Auszuegen aus deinen Unterlagen landet unter /secrets/berichte, nie im Repository.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("GRAPHITI_TELEMETRY_ENABLED", "false")   # keine Nutzungsdaten an den Hersteller
os.environ.setdefault("SEMAPHORE_LIMIT", "1")                   # ein lokales Modell: nichts parallel

from brainmanager.core.db import connect  # noqa: E402

QUESTIONS = ["Bei welcher Versicherung habe ich eine Haftpflicht und was kostet sie?",
             "Wie hat sich mein Beitrag über die Zeit verändert?",
             "Wer ist mein Stromanbieter?",
             "Welche Fristen stehen in den nächsten Wochen an?"]


def group_of(category: str) -> str:
    """Ein Namensraum je Kategorie: So laesst sich online genau das freigeben, was heute auch gilt."""
    slug = re.sub(r"[^a-z0-9]+", "-", (category or "sonstiges").lower().replace("ä", "ae").replace("ö", "oe")
                  .replace("ü", "ue").replace("ß", "ss")).strip("-")
    return f"kat-{slug or 'sonstiges'}"


def episodes(limit: int) -> list[dict]:
    """Die neuesten Briefe mit Steckbrief. Der Text der Episode ist Abschnitt 0 (der Steckbrief in
    Worten); mehr braucht es fuer Tatsachen nicht, und das Modell bleibt im Kontext."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT d.paperless_id, d.titel, coalesce(d.absender, ''), coalesce(d.kategorie, 'Sonstiges'), d.datum, a.text "
            "FROM dokument d JOIN abschnitt a ON a.paperless_id = d.paperless_id AND a.nr = 0 "
            "WHERE d.datum IS NOT NULL ORDER BY d.datum DESC, d.paperless_id DESC LIMIT %s", (limit,)).fetchall()
    return [{"id": row[0], "name": f"Brief {row[0]}: {row[1]}"[:120], "absender": row[2], "kategorie": row[3],
             "gruppe": group_of(row[3]), "zeit": datetime(row[4].year, row[4].month, row[4].day, tzinfo=timezone.utc),
             "text": row[5][:2500]} for row in reversed(rows)]   # aelteste zuerst: So entsteht die Zeitfolge richtig


def build(args):
    """Graphiti mit lokalen Diensten: Sprachmodell und Einbettung ueber OpenAI-kompatible Adressen."""
    from graphiti_core import Graphiti
    from graphiti_core.cross_encoder.client import CrossEncoderClient
    from graphiti_core.driver.falkordb_driver import FalkorDriver
    from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
    from graphiti_core.llm_client.config import LLMConfig
    from graphiti_core.llm_client.openai_generic_client import OpenAIGenericClient

    class NoRerank(CrossEncoderClient):
        """Keine Nachsortierung: Die Vorgabe waere ein Online-Dienst."""
        async def rank(self, query: str, passages: list[str]) -> list[tuple[str, float]]:
            return [(passage, 1.0 - n / max(len(passages), 1)) for n, passage in enumerate(passages)]

    llm = OpenAIGenericClient(LLMConfig(api_key="lokal", model=args.modell, small_model=args.modell,
                                        base_url=args.llm, temperature=0, max_tokens=2000),
                              structured_output_mode=args.struktur)
    embedder = OpenAIEmbedder(OpenAIEmbedderConfig(api_key="lokal", embedding_model=args.einbettung,
                                                   embedding_dim=1024, base_url=args.embed))
    return Graphiti(graph_driver=FalkorDriver(host=args.graph, port=6379, database="brainmanager_probe"),
                    llm_client=llm, embedder=embedder, cross_encoder=NoRerank(), max_coroutines=1)


async def ask(graph, groups: list[str] | None) -> list[dict]:
    out = []
    for question in QUESTIONS:
        start = time.time()
        edges = await graph.search(question, group_ids=groups, num_results=6)
        out.append({"frage": question, "sek": round(time.time() - start, 1), "gruppen": groups or "alle",
                    "tatsachen": [{"tatsache": edge.fact, "gruppe": edge.group_id,
                                   "gilt_ab": edge.valid_at.date().isoformat() if edge.valid_at else None,
                                   "abgeloest": edge.invalid_at.date().isoformat() if edge.invalid_at else None}
                                  for edge in edges]})
    return out


async def run(args) -> dict:
    report: dict = {"modell": args.modell, "struktur": args.struktur, "episoden": [], "fragen": []}
    target = Path(args.bericht)
    target.parent.mkdir(parents=True, exist_ok=True)

    def save() -> None:
        target.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    graph = build(args)
    try:
        if not args.nur_fragen:
            await graph.build_indices_and_constraints()
            for item in episodes(args.anzahl):
                start, entry = time.time(), {"id": item["id"], "name": item["name"], "gruppe": item["gruppe"]}
                try:
                    done = await graph.add_episode(
                        name=item["name"], episode_body=item["text"], reference_time=item["zeit"],
                        source_description=f"Brief von {item['absender'] or 'unbekannt'}, Kategorie {item['kategorie']}",
                        group_id=item["gruppe"],
                        custom_extraction_instructions="Die Unterlagen sind auf Deutsch. Halte Namen von Firmen, Personen, "
                        "Vertraegen und Betraege mit Datum fest. Erfinde nichts.")
                    entry.update(knoten=[node.name for node in done.nodes][:12], tatsachen=[edge.fact for edge in done.edges][:12])
                except Exception as exc:   # genau das soll der Probelauf zeigen: wie oft das Einarbeiten scheitert
                    entry["fehler"] = f"{type(exc).__name__}: {exc}"[:300]
                entry["sek"] = round(time.time() - start)
                report["episoden"].append(entry)
                save()
                print(f"{entry['sek']:>4} s  {'FEHLER' if 'fehler' in entry else str(len(entry.get('tatsachen', []))) + ' Tatsachen':<14} {item['name'][:70]}", flush=True)
        report["fragen"] = await ask(graph, None)
        groups = sorted({entry["gruppe"] for entry in report["episoden"]}) or None
        if groups:   # Trennung: Eine Suche in einem Namensraum darf nichts aus den anderen liefern
            only = groups[:1]
            report["trennung"] = await ask(graph, only)
            leaked = [fact for row in report["trennung"] for fact in row["tatsachen"] if fact["gruppe"] not in only]
            report["trennung_haelt"] = not leaked
        ok = [entry for entry in report["episoden"] if "fehler" not in entry]
        report["zusammenfassung"] = {
            "episoden": len(report["episoden"]), "fehler": len(report["episoden"]) - len(ok),
            "sek_je_episode": round(sum(entry["sek"] for entry in ok) / len(ok)) if ok else None,
            "tatsachen": sum(len(entry.get("tatsachen", [])) for entry in ok)}
        save()
    finally:
        await graph.close()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--anzahl", type=int, default=30)
    parser.add_argument("--trocken", action="store_true", help="nur zeigen, was eingelesen wuerde")
    parser.add_argument("--nur-fragen", action="store_true", dest="nur_fragen")
    parser.add_argument("--modell", default="bonsai-2.5-27b")
    parser.add_argument("--llm", default=(os.environ.get("LLAMACPP_URL") or "http://host.docker.internal:9931").rstrip("/") + "/v1")
    parser.add_argument("--einbettung", default="bge-m3")
    parser.add_argument("--embed", default=os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434").rstrip("/") + "/v1")
    parser.add_argument("--graph", default="falkordb", help="Rechnername der Graphdatenbank")
    parser.add_argument("--struktur", default="json_schema", choices=["json_schema", "json_object"])
    parser.add_argument("--bericht", default="/secrets/berichte/graphiti_probe.json")
    args = parser.parse_args()
    if args.trocken:
        found = episodes(args.anzahl)
        for item in found:
            print(f"{item['zeit']:%d.%m.%Y}  {item['gruppe']:<22} {item['name'][:60]}  ({len(item['text'])} Zeichen)")
        print(f"{len(found)} Episoden in {len({item['gruppe'] for item in found})} Namensräumen. Nichts eingelesen.")
        return
    summary = asyncio.run(run(args)).get("zusammenfassung")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
