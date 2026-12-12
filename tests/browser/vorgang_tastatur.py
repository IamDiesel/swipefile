import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json, subprocess
from playwright.sync_api import sync_playwright
seed = json.loads(subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_vorgang.py")], check=True, capture_output=True, text=True).stdout.strip().split("\n")[-1]); tid = seed["tid"]
ok = 0; errors = []
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900)
    inside = lambda: page.locator("#list >> text=UI-Vorgang Dach").count() >= 1 and page.locator("#list >> text=Notiz schreiben").count() == 1
    page.evaluate("tab('threads')"); page.wait_for_timeout(700); page.evaluate(f"showThread({tid})"); page.wait_for_selector("text=Notiz schreiben"); check(inside(), "im vorgang")
    # Suche antippen: Die Tastatur verkleinert das Fenster (nur die Hoehe)
    page.tap("#list input[type=search]"); page.set_viewport_size({"width": 390, "height": 480}); page.wait_for_timeout(700)
    check(inside() and page.evaluate("document.activeElement.type") == "search", "tastatur auf: weiter im vorgang, suche hat die schreibmarke")
    page.keyboard.type("Dach"); page.set_viewport_size({"width": 390, "height": 844}); page.wait_for_timeout(700); check(inside() and page.input_value("#list input[type=search]") == "Dach", "tastatur zu: weiter im vorgang")
    # Notiz: Editor oeffnen, Feld antippen, Tastatur
    page.evaluate("document.activeElement.blur()"); page.tap("text=Notiz schreiben"); page.wait_for_selector(".note-edit"); page.tap(".note-edit"); page.set_viewport_size({"width": 390, "height": 480}); page.wait_for_timeout(700)
    check(page.locator(".note-edit").is_visible() and inside(), "notiz: editor bleibt, vorgang bleibt")
    page.keyboard.type("Test"); page.set_viewport_size({"width": 390, "height": 844}); page.wait_for_timeout(700); check(page.input_value(".note-edit") == "Test", "text bleibt")
    page.keyboard.press("Escape"); page.evaluate("noteDraft.clear(); document.activeElement.blur()")
    # ohne Schreibmarke: nur Hoehe (Adressleiste) aendert nichts
    page.set_viewport_size({"width": 390, "height": 780}); page.wait_for_timeout(700); check(inside(), "adressleiste: weiter im vorgang")
    # Handy drehen (Breite aendert sich): der Vorgang bleibt offen
    page.set_viewport_size({"width": 844, "height": 390}); page.wait_for_timeout(1200); check(inside(), "gedreht: weiter im vorgang")
    ctx.close()
    # Rechner: Fensterbreite aendern mit offenem Vorgang in der rechten Spalte
    page = br.new_page(viewport={"width": 1500, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900); page.evaluate("for (const k of ['bm-chat','bm-chat-leiste']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    page.evaluate("tab('threads')"); page.wait_for_timeout(900); page.evaluate(f"showThread({tid})"); page.wait_for_selector("text=Notiz schreiben")
    page.set_viewport_size({"width": 1250, "height": 900}); page.wait_for_timeout(1300)
    check(page.locator("text=Notiz schreiben").count() == 1 and page.locator("text=UI-Vorgang Dach").count() >= 1, "rechner: vorgang bleibt offen")
    br.close()
check(not errors, f"js {errors}")
print("tastaturui ok", ok)
