"""Uebernimmt vorhandene Unterlagen aus Ordnern ins Archiv (Altbestand).

  .venv\\Scripts\\python scripts\\altbestand_import.py --quelle D:\\Ordner=steuer --trocken
  .venv\\Scripts\\python scripts\\altbestand_import.py --quelle D:\\A=steuer --quelle D:\\B=versicherung
      --auslassen "Privat" --paket 40

Die Quelle bleibt unveraendert: Es wird kopiert. Uebernommen werden PDFs und Bilder, jede Datei
nur einmal (auch ueber mehrere Laeufe hinweg). Der Hinweis hinter dem "=" ist ein kurzes Wort fuer
die Herkunft; "steuer" und "versicherung" legen zugleich die Kategorie fest.

Ablauf: kopieren in den Paperless-Eingang -> Paperless liest die Dateien ein (Texterkennung) ->
Steckbriefe und Suchindex mit der lokalen KI. Dokumente vor 2026 werden nur archiviert, alles ab
2026 erscheint danach als Karte im Eingang. Der Lauf laesst sich jederzeit abbrechen und neu
starten; er macht dort weiter, wo er war.
"""

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from brainmanager.config import Settings
from brainmanager.core import altbestand
from brainmanager.modules.briefe.paperless import consume_now

REPO = Path(__file__).resolve().parent.parent
COUNT_CODE = "from documents.models import Document\nprint('BMCOUNT', Document.objects.count())\n"


def say(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S} {text}", flush=True)


def paperless_count() -> int:
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "paperless", "python3", "manage.py", "shell", "-c", COUNT_CODE],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in result.stdout.splitlines():
        if line.startswith("BMCOUNT"):
            return int(line.split()[1])
    raise RuntimeError(f"Paperless nicht lesbar: {result.stderr[-300:]}")


def wait_until_consumed(consume: Path, names: list[str], quiet_minutes: int = 12) -> list[str]:
    """Wartet, bis Paperless das Paket eingelesen hat. Gibt zurueck, was liegen geblieben ist
    (Paperless lehnt z. B. Dateien ab, die es schon kennt)."""
    last_change, left, count = time.time(), None, paperless_count()
    while True:
        time.sleep(20)
        now_left = [name for name in names if (consume / name).exists()]
        now_count = paperless_count()
        if now_left != left or now_count != count:
            last_change, left, count = time.time(), now_left, now_count
            say(f"  noch {len(now_left)} im Eingang, {now_count} Dokumente in Paperless")
        if not now_left and time.time() - last_change > 45:   # Eingang leer und Zahl steht
            return []
        if time.time() - last_change > quiet_minutes * 60:
            return now_left


def announce(items, roots) -> None:
    """Meldet den Lauf in der App an: Unter "Import" steht dann der Fortschritt, und die App
    hilft bei der Auswertung mit. Ohne Datenbank laeuft der Import trotzdem."""
    try:
        from brainmanager.core import importdienst
        from brainmanager.core.db import connect
        with connect() as conn:
            importdienst.ensure_schema(conn)
            importdienst.register_external(
                conn, "Ordner " + ", ".join(root.name for root, _ in roots),
                [(str(item.source), item.target_name, item.source.stat().st_size) for item in items])
        say("In der App angemeldet: Der Fortschritt steht dort unter „Import“.")
    except Exception as exc:
        say(f"Nicht in der App angemeldet ({exc}); der Import läuft trotzdem.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quelle", action="append", required=True, metavar="ORDNER=hinweis")
    parser.add_argument("--auslassen", action="append", default=[], metavar="ORDNERNAME")
    parser.add_argument("--paket", type=int, default=40, help="so viele Dateien gehen gleichzeitig an Paperless")
    parser.add_argument("--trocken", action="store_true", help="nur zaehlen und auflisten, nichts kopieren")
    parser.add_argument("--ohne-steckbriefe", action="store_true")
    args = parser.parse_args()

    roots = []
    for spec in args.quelle:
        folder, _, hint = spec.rpartition("=")
        if not folder or not hint.isalnum() or not Path(folder).is_dir():
            raise SystemExit(f"--quelle erwartet ORDNER=hinweis mit vorhandenem Ordner, bekam: {spec}")
        roots.append((Path(folder), hint.lower()))

    settings = Settings.load()
    work = settings.data_dir / "altbestand"
    work.mkdir(parents=True, exist_ok=True)
    manifest_file = work / "uebernommen.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.exists() else {}

    say("Suche Dateien und bilde Prüfsummen …")
    items, left_out = altbestand.collect(roots, set(args.auslassen))
    new = [item for item in items if item.digest not in manifest]
    megabytes = sum(item.source.stat().st_size for item in new) / 1e6
    say(f"{len(items)} Dateien gefunden, {len(items) - len(new)} schon früher übernommen, "
        f"{len(new)} neu ({megabytes:.0f} MB)")
    say(f"Nicht übernommen: {left_out['ausgelassene_ordner']} in ausgelassenen Ordnern, "
        f"{left_out['doppelt']} doppelte, {left_out['leer']} leere, andere Dateitypen: "
        f"{left_out['andere_dateitypen'] or 'keine'}")
    per_year: dict[int, int] = {}
    for item in new:
        per_year[item.year] = per_year.get(item.year, 0) + 1
    say("Nach Jahresordner: " + ", ".join(f"{year or 'ohne'}: {n}" for year, n in sorted(per_year.items())))
    if args.trocken:
        (work / "vorschau.txt").write_text("\n".join(f"{item.source}  ->  {item.target_name}" for item in new), encoding="utf-8")
        say(f"Trockenlauf: nichts kopiert. Liste unter {work / 'vorschau.txt'}")
        return

    announce(new, roots)
    consume = settings.data_dir / "paperless" / "consume"
    consume.mkdir(parents=True, exist_ok=True)
    stuck_total = []
    for start in range(0, len(new), args.paket):
        batch = new[start:start + args.paket]
        say(f"Paket {start // args.paket + 1}: kopiere {len(batch)} Dateien ({start + len(batch)} von {len(new)})")
        for item in batch:
            partial = consume / (item.target_name + ".teil")   # erst fertig kopieren, dann sichtbar machen
            shutil.copyfile(item.source, partial)
            partial.replace(consume / item.target_name)
        consume_now(REPO)
        stuck = wait_until_consumed(consume, [item.target_name for item in batch])
        for item in batch:
            manifest[item.digest] = {"quelle": str(item.source), "datei": item.target_name,
                                     "wann": datetime.now().isoformat(timespec="seconds"),
                                     "liegen_geblieben": item.target_name in stuck}
        manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        if stuck:
            aside = work / "nicht_eingelesen"
            aside.mkdir(exist_ok=True)
            for name in stuck:   # aus dem Eingang nehmen, damit das naechste Paket nicht haengt
                (consume / name).replace(aside / name)
            stuck_total += stuck
            say(f"  {len(stuck)} Dateien hat Paperless nicht eingelesen; sie liegen unter {aside}")
    say(f"Paperless hat jetzt {paperless_count()} Dokumente. Nicht eingelesen: {len(stuck_total)}")

    if not args.ohne_steckbriefe:
        say("Erzeuge Steckbriefe und Suchindex mit der lokalen KI (das dauert) …")
        code = subprocess.run([sys.executable, str(REPO / "scripts" / "steckbriefe.py")], cwd=REPO).returncode
        say("Steckbriefe fertig." if code == 0 else f"Steckbriefe abgebrochen (Code {code}). Neu starten setzt fort.")
    say("Fertig. Karten für Unterlagen ab 2026 bereitet die App beim nächsten Aufruf vor.")


if __name__ == "__main__":
    main()
