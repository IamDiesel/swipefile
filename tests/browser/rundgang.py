"""Rundgang durch die Oberflaeche: jede Ansicht und die wichtigsten Blaetter einmal oeffnen, am Rechner und am Handy.
Faengt, was die statische Pruefung nicht sieht: einen Fehler, der erst beim Zeichnen einer Ansicht auftritt."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json, subprocess
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
seed = json.loads(subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_vorgang.py")], check=True, capture_output=True, text=True).stdout.strip().split("\n")[-1])
tid, task = seed["tid"], seed["task"]; errors = []; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
STEPS = [   # (Name, was die Seite tut, worauf gewartet wird)
    ("vorgang", f"tab('threads', true); showThread({tid})", "text=Notiz schreiben"),
    ("blatt aufgabe", f"openArtifact('aufgabe:{task}')", "#sheet:not([hidden]) >> text=Hängt an"),
    ("zuordnen", f"closeSheet(); pickTarget(['aufgabe:{task}'], 'Testaufgabe', () => {{}})", "#sheet:not([hidden])"),
    ("hinzufuegen", f"closeSheet(); pickSource('aufgabe:{task}', 'Testaufgabe', '', () => {{}})", "#sheet:not([hidden]) input[type=search]"),
    ("neue notiz", f"closeSheet(); openNote({tid}, null, null)", ".note-edit"),
    ("ablage", "closeSheet(); openFiled()", "#sheet:not([hidden])"),
    ("neuer vertrag", "closeSheet(); tab('contracts'); openContract(null)", "#contract[open]"),
    ("suche", "document.getElementById('contract').close(); lastSearch = 'Dach'; tab('search'); showSearch('Dach')", "#list >> text=Vorgänge (1)"),
    ("graph um den vorgang", f"openGraphAt('vorgang:{tid}')", ".graph-kinds"),
    ("zahlung", "tab('payments')", ".pay-item"),
    ("chat", "openChat()", "#chat-pop:not([hidden]) textarea"),
    ("mehr", "closeChat(); tab('more')", "#list > *"),
]
with sync_playwright() as p:
    br = p.chromium.launch()
    for name, size, extra in (("rechner", {"width": 1440, "height": 900}, {}), ("handy", {"width": 390, "height": 844}, {"has_touch": True, "is_mobile": True})):
        ctx = br.new_context(viewport=size, **extra); page = ctx.new_page(); page.on("pageerror", lambda e, name=name: errors.append(f"{name}: {e}"))
        page.goto(umgebung.URL); page.wait_for_timeout(900)
        tabs = page.evaluate("TABS")
        check(len(tabs) >= 15, f"{name}: ansichten {tabs}")
        for key in tabs:   # jede Ansicht zeichnet etwas und wirft keinen Fehler
            page.evaluate(f"tab('{key}')"); page.wait_for_timeout(450)
            check(not errors, f"{name}, ansicht {key}: {errors}")
            check(page.locator("text=Laden fehlgeschlagen").count() == 0, f"{name}, ansicht {key}: laden fehlgeschlagen")
            check(page.evaluate("document.querySelector('#list').childElementCount + document.querySelector('#stack').childElementCount") > 0, f"{name}, ansicht {key}: leer")
        for label, action, wait in STEPS:
            page.evaluate(action)
            try: page.wait_for_selector(wait, timeout=8000)
            except Exception: check(False, f"{name}, {label}: {wait} erscheint nicht; fehler {errors}")
            check(not errors, f"{name}, {label}: {errors}")
        ctx.close()
    br.close()
print("rundgangui ok", ok)
