"""Misst, wie gut lokale Modelle Schreiben verstehen: Testschreiben mit bekannter Loesung, automatisch ausgewertet.

  python scripts/verstehen_messen.py --lauf dez qwen3.5:4b                                  (Ollama-Modell)
  python scripts/verstehen_messen.py --lauf dez --llama qwen3.6-35b=http://host.docker.internal:9932
  python scripts/verstehen_messen.py --lauf dez                                              (nur auswerten)

Jedes Modell bearbeitet die erfundenen Schreiben aus tests/verstehen/schreiben.py genau wie im Betrieb (Steckbrief und
Empfehlung). Bewertet wird gegen die Vorgaben dort: richtige Handlung, richtige Frist, die Kernpunkte, Fehlgriffe.
Die grossen Modelle teilen sich die Grafikkarte nicht: je Aufruf ein Modell, den passenden Server vorher starten.
Gleiche --lauf-Namen sammeln die Modelle in einer Auswertung. Ergebnis: verstehen-<lauf>.json und .md im Datenordner
(secrets/berichte); echte Schreiben kommen darin nicht vor.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from brainmanager.ai.llamacpp import LlamaCppProvider   # noqa: E402
from brainmanager.ai.ollama import OllamaProvider   # noqa: E402
from brainmanager.config import Settings   # noqa: E402
from brainmanager.core import empfehlung, modelltest   # noqa: E402
from tests.verstehen.bewertung import score   # noqa: E402
from tests.verstehen.schreiben import HEUTE, SCHREIBEN   # noqa: E402


def summary(run: dict) -> tuple[list[dict], str]:
    """Die Auswertung je Modell und der Bericht in Markdown."""
    table, lines = [], [f"# Verstehen von Schreiben, Lauf {run['lauf']}", "", f"{len(SCHREIBEN)} Testschreiben, Stichtag {HEUTE:%d.%m.%Y}.", ""]
    detail: list[str] = []
    for model, rows in run["ergebnisse"].items():
        by_id = {row["dokument"]: row for row in rows}
        marks = {letter["id"]: score(letter, by_id.get(letter["id"], {"fehler": "nicht gelaufen"})) for letter in SCHREIBEN}
        with_deadline = [letter["id"] for letter in SCHREIBEN if letter["frist"]]
        with_tax = [letter["id"] for letter in SCHREIBEN if letter.get("steuer")]
        table.append({"modell": model, "punkte": sum(m["punkte"] for m in marks.values()), "moeglich": sum(m["moeglich"] for m in marks.values()),
                      "aktion": sum(m["aktion"] for m in marks.values()), "gewollt": sum(bool(m["gewollt"]) for m in marks.values()),
                      "herabgestuft": sum(1 for row in rows if (row.get("roh") or {}).get("aktion") in ("email", "termin", "todo") and (row.get("empfehlung") or {}).get("aktion") == "ablegen"), "frist": sum(bool(marks[i]["frist"]) for i in with_deadline), "fristen": len(with_deadline),
                      "kern": sum(len(m["kern"]) for m in marks.values()), "kernpunkte": sum(len(letter["kern"]) for letter in SCHREIBEN),
                      "steuer": sum(bool(marks[i]["steuer"]) for i in with_tax), "steuerfaelle": len(with_tax),
                      "fehlgriffe": sum(len(m["fehlgriffe"]) for m in marks.values()), "fehler": sum(1 for row in rows if row.get("fehler")),
                      "fremd": sum(1 for m in marks.values() if m["fremd"]),
                      "sekunden": round(sum(row.get("sek", 0) for row in rows) / max(1, len(rows)), 1)})
        detail += ["", f"## {model}", ""]
        for letter in SCHREIBEN:
            m, row = marks[letter["id"]], by_id.get(letter["id"], {})
            rec = row.get("empfehlung") or {}
            raw = row.get("roh") or {}
            notes = [("Handlung " + str(rec.get("aktion")) + (" richtig" if m["aktion"] else " FALSCH")),
                     *([f"wollte {raw.get('aktion')}, Beleg {'steht im Schreiben' if raw.get('beleg_im_schreiben') else ('steht NICHT im Schreiben' if raw.get('beleg') else 'fehlt')}"] if raw and raw.get("aktion") != rec.get("aktion") else []),
                     *([("Frist richtig" if m["frist"] else "Frist FALSCH oder fehlt")] if m["frist"] is not None else []),
                     *(["fehlt: " + ", ".join(m["fehlt"])] if m["fehlt"] else []), *(["FEHLGRIFF: " + "; ".join(m["fehlgriffe"])] if m["fehlgriffe"] else []),
                     *(["Steuer nicht erkannt"] if m["steuer"] is False else []), *(["FREMDE SCHRIFTZEICHEN: " + " ".join(m["fremd"])] if m["fremd"] else [])]
            detail.append(f"- **{letter['id']}** {m['punkte']}/{m['moeglich']}: " + "; ".join(notes))
            if not row.get("fehler"):
                detail.append(f"  - Kurzfassung: {' '.join(str(row.get('kurzfassung', '')).split())}")
                detail.append(f"  - Aufgabe: {rec.get('titel', '')} | Schritte: {' / '.join((rec.get('todo') or {}).get('schritte') or []) or '–'} | fällig {rec.get('faellig') or '–'} | Frist im Steckbrief {row.get('frist') or '–'}")
    table.sort(key=lambda item: -item["punkte"])
    lines += ["| Modell | Punkte | Handlung richtig | wollte das Richtige | von der Belegprüfung herabgestuft | Frist richtig | Kernpunkte | Steuer erkannt | Fehlgriffe | mit fremden Schriftzeichen | Ausfälle | Sekunden je Schreiben |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t in table:
        lines.append(f"| {t['modell']} | {t['punkte']} von {t['moeglich']} ({100 * t['punkte'] / t['moeglich']:.0f} %) | {t['aktion']} von {len(SCHREIBEN)} | {t['gewollt']} von {len(SCHREIBEN)} | {t['herabgestuft']} | {t['frist']} von {t['fristen']} | "
                     f"{t['kern']} von {t['kernpunkte']} | {t['steuer']} von {t['steuerfaelle']} | {t['fehlgriffe']} | {t['fremd']} | {t['fehler']} | {t['sekunden']} |")
    return table, "\n".join(lines + detail) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("modelle", nargs="*", help="Ollama-Modellnamen")
    parser.add_argument("--llama", action="append", default=[], metavar="NAME=URL", help="llama.cpp-Server (wie im Betrieb angesprochen)")
    parser.add_argument("--lauf", default=datetime.now().strftime("%Y%m%d"), help="Name des Laufs; gleiche Namen sammeln Modelle in einer Auswertung")
    parser.add_argument("--zeitlimit", type=int, default=1800, help="Sekunden je KI-Aufruf")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]{1,40}", args.lauf):
        raise SystemExit("--lauf: nur Kleinbuchstaben, Ziffern und Bindestrich.")
    settings = Settings.load()
    target = Path("/secrets/berichte") if Path("/secrets").is_dir() else settings.data_dir.parent / "logs"
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"verstehen-{args.lauf}.json"
    run = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"lauf": args.lauf, "ergebnisse": {}}

    extracts = {model: OllamaProvider(settings.ollama_url, model, settings.ollama_embed_model, timeout=args.zeitlimit).extract for model in args.modelle}
    for item in args.llama:
        name, url = item.split("=", 1)
        extracts[name] = LlamaCppProvider(url, timeout=args.zeitlimit).extract
    for name, extract in extracts.items():
        rows = []
        for count, letter in enumerate(SCHREIBEN, 1):
            seen: list[dict] = []   # die rohen Antworten des Modells: erst der Steckbrief, dann die Empfehlung

            def spy(text, schema, *, instruction, _extract=extract, _seen=seen, **more):
                out = _extract(text, schema, instruction=instruction, **more)
                _seen.append(out if isinstance(out, dict) else {})
                return out
            row = modelltest.evaluate(spy, {"id": letter["id"], "text": letter["text"]}, HEUTE)
            if len(seen) > 1:   # was das Modell wollte, bevor die Belegpruefung (empfehlung.ground) daraus evtl. "zur Kenntnis" macht
                quote = str(seen[1].get("beleg") or "")
                row["roh"] = {"aktion": seen[1].get("aktion"), "titel": str(seen[1].get("titel") or "")[:200], "beleg": quote[:400],
                              "beleg_im_schreiben": empfehlung.quoted(quote, letter["text"])}
            rows.append(row)
            mark = score(letter, row)
            print(f"{name} {count}/{len(SCHREIBEN)} {letter['id']}: {mark['punkte']}/{mark['moeglich']} ({row['sek']} s)" + (f" FEHLER {row['fehler'][:100]}" if row["fehler"] else ""), flush=True)
            run["ergebnisse"][name] = rows   # nach jedem Schreiben sichern: ein Abbruch kostet nicht den ganzen Lauf
            path.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    if not run["ergebnisse"]:
        raise SystemExit("Noch kein Modell gelaufen.")
    table, text = summary(run)
    path.with_suffix(".md").write_text(text, encoding="utf-8")
    print("\n".join(text.splitlines()[4:6 + len(table)]), flush=True)
    print(f"Bericht: {path.with_suffix('.md')}", flush=True)


if __name__ == "__main__":
    main()
