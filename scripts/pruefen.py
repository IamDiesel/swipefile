"""Prueft BrainManager in einem Lauf: Unit-Tests, die Skripte der Oberflaeche (statisch, braucht Node), Ablauftests gegen die
Testdatenbank, auf Wunsch die Oberflaeche im Browser.

    python scripts/pruefen.py                 Unit-Tests und Ablauftests
    python scripts/pruefen.py --browser       dazu die Browsertests (braucht playwright und Chromium)
    python scripts/pruefen.py --nur notiz     nur Tests, deren Name "notiz" enthaelt
    python scripts/pruefen.py --ohne-unit     die Unit-Tests ueberspringen

Im Container des Dienstes:   docker compose exec brainmanager python scripts/pruefen.py

Die Ablauf- und Browsertests arbeiten nie mit echten Daten: Sie legen sich eine eigene Datenbank an (brainmanager_test,
bei jedem Lauf neu), eigene Einstellungen in einem Arbeitsordner, ohne Konten, Schluessel und erreichbare KI
(tests/hilfen/umgebung.py). Der echte Dienst laeuft dabei unberuehrt weiter.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.hilfen import umgebung   # noqa: E402

LIMIT = 420   # Sekunden je Test


def run(path: Path) -> tuple[bool, str, float]:
    """Laesst ein Testskript laufen. Bestanden: Rueckgabewert 0 und keine Zeile, die mit FEHL beginnt."""
    start = time.time()
    try:
        done = subprocess.run([sys.executable, "-W", "ignore", str(path)], cwd=umgebung.WORK, capture_output=True, text=True, timeout=LIMIT)
        text = (done.stdout + done.stderr).strip()
        ok = done.returncode == 0 and not any(line.startswith("FEHL") for line in text.splitlines())
    except subprocess.TimeoutExpired:
        ok, text = False, f"nach {LIMIT} s abgebrochen"
    return ok, text, time.time() - start


def report_failure(name: str, lines: list[str]) -> None:
    """Auf GitHub steht die Ursache damit auf der Uebersichtsseite des Laufs (als Fehlermeldung und in der
    Zusammenfassung), nicht erst im Protokoll des Schritts. Lokal tut die Funktion nichts."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    clean = [line.rstrip() for line in lines if line.strip()]
    marks = ("FEHL", "FAILED", "ERROR", "E  ", "AssertionError", "playwright", "TimeoutError", "Traceback")
    key = [line.strip() for line in clean if line.strip().startswith(marks)] or clean[-3:]
    message = " | ".join(key[:6])[:900].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title=Test {name}::{message}", flush=True)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        shown = clean if len(clean) <= 45 else clean[:12] + ["…"] + clean[-30:]
        with open(target, "a", encoding="utf-8") as out:
            out.write(f"### Nicht bestanden: {name}\n\n```\n" + "\n".join(line[:220] for line in shown) + "\n```\n\n")


def wait_for(url: str, seconds: int = 60) -> bool:
    for _ in range(seconds * 2):
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return True
        except Exception:
            time.sleep(0.5)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--browser", action="store_true", help="auch die Browsertests")
    parser.add_argument("--nur", default="", help="nur Tests, deren Name diesen Text enthaelt")
    parser.add_argument("--ohne-unit", action="store_true", help="Unit-Tests ueberspringen")
    args = parser.parse_args()
    failed: list[str] = []

    if not args.ohne_unit and not args.nur:
        print("== Unit-Tests", flush=True)
        if importlib.util.find_spec("pytest") is None:
            print("uebersprungen: pytest ist hier nicht installiert (pip install pytest)", flush=True)
        else:
            done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(ROOT / "tests")], cwd=ROOT, capture_output=True, text=True)
            print((done.stdout + done.stderr).rstrip(), flush=True)
            if done.returncode:
                failed.append("Unit-Tests")
                report_failure("Unit-Tests", (done.stdout + done.stderr).splitlines())

    if not args.nur or args.nur in "skripte":   # die Skripte der Oberflaeche statisch: Namen, die es nicht gibt, doppelte, tote
        print("== Skripte der Oberflaeche", flush=True)
        umgebung.WORK.mkdir(parents=True, exist_ok=True)
        ok, text, took = run(ROOT / "tests" / "oberflaeche" / "skripte.py")
        print(f"{'ok    ' if ok else 'FEHLER'} {'skripte':26} {took:5.0f} s  {text.splitlines()[-1][:110] if ok and text else ''}", flush=True)
        if not ok:
            failed.append("oberflaeche/skripte")
            report_failure("oberflaeche/skripte", text.splitlines())
            print("\n".join("       " + line[:220] for line in text.splitlines()[:40]), flush=True)

    tests = sorted((ROOT / "tests" / "ablauf").glob("*.py")) + (sorted((ROOT / "tests" / "browser").glob("*.py")) if args.browser else [])
    tests = [path for path in tests if args.nur in path.stem]
    if not tests:
        print("Kein Ablauf- oder Browsertest passt.")
        return 1 if failed else 0

    umgebung.einrichten("dienst")
    umgebung.datenbank(neu=True)
    logs = {name: open(umgebung.WORK / f"{name}.log", "w", encoding="utf-8") for name in ("dienst", "splitwise_attrappe")}
    helpers = [subprocess.Popen([sys.executable, str(ROOT / "tests" / "hilfen" / f"{name}.py")], cwd=umgebung.WORK, stdout=log, stderr=subprocess.STDOUT)
               for name, log in logs.items()]
    try:
        if not wait_for(umgebung.URL + "/health"):
            print("Der Testdienst startet nicht. Protokoll:", umgebung.WORK / "dienst.log")
            print((umgebung.WORK / "dienst.log").read_text(encoding="utf-8")[-2000:])
            report_failure("Testdienst startet nicht", (umgebung.WORK / "dienst.log").read_text(encoding="utf-8").splitlines()[-40:])
            return 1
        group = ""
        for path in tests:
            if path.parent.name != group:
                group = path.parent.name
                print(f"== {'Ablauftests' if group == 'ablauf' else 'Browsertests'}", flush=True)
            ok, text, took = run(path)
            last = text.splitlines()[-1][:110] if text else ""
            print(f"{'ok    ' if ok else 'FEHLER'} {path.stem:26} {took:5.0f} s  {last if ok else ''}", flush=True)
            if not ok:
                failed.append(f"{group}/{path.stem}")
                report_failure(f"{group}/{path.stem}", text.splitlines())
                lines = text.splitlines()   # bei einem Browsertest steht die Ursache oben, die Aufrufkette unten: beides zeigen
                shown = lines if len(lines) <= 60 else lines[:12] + [f"… ({len(lines) - 42} Zeilen ausgelassen)"] + lines[-30:]
                print("\n".join("       " + line[:220] for line in shown), flush=True)
    finally:
        for helper in helpers:
            helper.terminate()
        for log in logs.values():
            log.close()
    print("\n" + (f"NICHT BESTANDEN: {', '.join(failed)}" if failed else "Alles bestanden."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
