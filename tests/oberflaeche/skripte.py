"""Statische Pruefung der Skripte der Oberflaeche mit ESLint. Die Dateien teilen sich einen Namensraum; ein Tippfehler in
einem Funktionsnamen faellt sonst erst auf, wenn jemand genau diesen Knopf drueckt. Braucht Node (npx); ohne Node wird
die Pruefung uebersprungen, in der automatischen Pruefung auf GitHub (CI) gilt das als Fehler."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.hilfen import umgebung   # noqa: E402

WEB = ROOT / "brainmanager" / "web"
ESLINT = "eslint@9.39.1"
# Namen, die nur von aussen gebraucht werden: aus der Seite (index.html) oder aus den Browsertests
FROM_OUTSIDE = ()


def bundle() -> tuple[str, list[tuple[int, str]]]:
    """Alle Skripte in der Reihenfolge der Seite, dazu: ab welcher Zeile welche Datei beginnt."""
    order = re.findall(r'<script src="/web/([a-z]+\.js)"', (WEB / "index.html").read_text(encoding="utf-8"))
    lines: list[str] = []
    starts: list[tuple[int, str]] = []
    for name in order:
        starts.append((len(lines) + 1, name))
        lines += (WEB / name).read_text(encoding="utf-8").split("\n")
    return "\n".join(lines), starts


def where(starts: list[tuple[int, str]], line: int) -> str:
    start, name = max((item for item in starts if item[0] <= line), default=starts[0])
    return f"{name}:{line - start + 1}"


def main() -> int:
    npx = shutil.which("npx")
    if not npx:
        print("FEHLER: kein Node (npx) gefunden" if os.environ.get("CI") else "uebersprungen: kein Node (npx) auf diesem Rechner")
        return 1 if os.environ.get("CI") else 0
    work = umgebung.WORK / "skripte"
    work.mkdir(parents=True, exist_ok=True)
    text, starts = bundle()
    (work / "alles.js").write_text(text, encoding="utf-8")
    shutil.copy(Path(__file__).with_name("eslint.config.mjs"), work / "eslint.config.mjs")
    done = subprocess.run([npx, "--yes", ESLINT, "-f", "json", "alles.js"], cwd=work, capture_output=True, text=True, encoding="utf-8")
    try:
        found = json.loads(done.stdout)[0]["messages"]
    except (ValueError, IndexError, KeyError):
        note = (done.stderr or done.stdout).strip().splitlines()[-3:]
        print(("FEHLER" if os.environ.get("CI") else "uebersprungen") + ": ESLint lief nicht (kein Netz fuer npx?): " + " | ".join(note)[:300])
        return 1 if os.environ.get("CI") else 0
    found = [m for m in found if not (m.get("ruleId") == "no-unused-vars" and any(f"'{name}'" in m["message"] for name in FROM_OUTSIDE))]
    for m in found:
        print(f"FEHLER: {where(starts, m['line'])}  {m['message']}  ({m.get('ruleId') or 'Syntax'})")
    if not found:
        print(f"skripte ok {len(starts)} Dateien, {len(text.splitlines())} Zeilen")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
