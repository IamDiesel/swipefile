import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import os, time
from playwright.sync_api import sync_playwright
F = str(umgebung.ROOT / "brainmanager/web/notizen.css"); orig = open(F, encoding="utf-8").read(); ok = 0; errors = []
def check(cond, label):
    global ok
    if not cond: open(F, "w", encoding="utf-8").write(orig); print("FEHLER:", label); sys.exit(1)
    ok += 1
def bump(): open(F, "w", encoding="utf-8").write(orig + f"/* {time.time()} */\n")
import atexit; atexit.register(lambda: open(F, 'w', encoding='utf-8').write(orig))
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 390, "height": 844}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900)
    s1 = page.evaluate("pageStand"); check(len(s1) == 12, f"stand in der seite {s1}")
    page.evaluate("checkStand(false)"); page.wait_for_timeout(400); check(page.locator("#stand-bar").count() == 0, "gleicher stand: kein hinweis")
    bump(); page.evaluate("checkStand(false)"); page.wait_for_timeout(500)
    check(page.locator("#stand-bar").is_visible() and "neuere Fassung" in page.inner_text("#stand-bar"), "neuer stand: hinweis")
    page.screenshot(path=str(umgebung.WORK / "stand-hinweis.png"))
    with page.expect_navigation(): page.click("#stand-bar button")
    page.wait_for_timeout(800); s2 = page.evaluate("pageStand"); check(s2 != s1 and page.locator("#stand-bar").count() == 0, "neu geladen mit neuem stand")
    # zurueck in den Reiter: laedt von selbst neu, wenn nichts in Arbeit ist
    bump()
    with page.expect_navigation(): page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(800); s3 = page.evaluate("pageStand"); check(s3 != s2, "beim zurueckkommen von selbst neu geladen")
    # ist etwas in Arbeit (Text im Chat), bleibt die Seite und zeigt nur den Hinweis
    page.click("#chat-fab"); page.fill("#chat-body textarea", "halb getippt"); bump()
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))"); page.wait_for_timeout(700)
    check(page.evaluate("pageStand") == s3 and page.locator("#stand-bar").is_visible() and page.input_value("#chat-body textarea") == "halb getippt", "in arbeit: nur hinweis, text bleibt")
    br.close()
open(F, "w", encoding="utf-8").write(orig)
check(not errors, f"js {errors}")
print("standui ok", ok)
