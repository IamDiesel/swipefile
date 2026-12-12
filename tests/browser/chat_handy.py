import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import subprocess
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)   # der Test braucht Zahlungen; allein gestartet gaebe es sonst keine
errors = []; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def drag(page, sel, dy, steps=8, pause=40):
    b = page.locator(sel).bounding_box(); x, y = b["x"] + b["width"] / 3, b["y"] + 14
    page.mouse.move(x, y); page.mouse.down()
    for i in range(1, steps + 1): page.mouse.move(x, y + dy * i / steps); page.wait_for_timeout(pause)
    page.mouse.up(); page.wait_for_timeout(150)
with sync_playwright() as p:
    br = p.chromium.launch()
    page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat-oben','bm-chat-max','bm-chat']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    page.click("#chat-fab"); top = lambda: round(page.locator("#chat-pop").bounding_box()["y"])
    check(top() == 72, f"standard {top()}")
    drag(page, "#chat-pop > header", 300); check(abs(top() - 372) < 4, f"halb {top()}")
    page.screenshot(path=str(umgebung.WORK / "handy-halb.png"))
    page.reload(); page.wait_for_timeout(900); page.click("#chat-fab"); check(abs(top() - 372) < 6, f"gemerkt {top()}")
    drag(page, "#chat-pop > header", -500); check(top() == 0 and "full" in page.get_attribute("#chat-pop", "class"), f"ganz oben {top()}")
    page.screenshot(path=str(umgebung.WORK / "handy-voll.png"))
    drag(page, "#chat-pop > header", 430); check(abs(top() - 430) < 4, f"wieder kleiner {top()}")
    drag(page, "#chat-pop > header", 100, steps=30, pause=20); check(page.locator("#chat-pop").is_visible() and top() <= 844 - 260, f"mindesthoehe {top()}")
    before = top()
    drag(page, "#chat-pop > header", 300, steps=10, pause=40); check(page.locator("#chat-pop").is_hidden() and page.locator("#chat-fab").is_visible(), "weit nach unten schliesst")
    page.click("#chat-fab"); check(abs(top() - before) < 4, f"hoehe bleibt nach dem schliessen {top()} {before}")
    drag(page, "#chat-pop > header", 110, steps=3, pause=20); check(page.locator("#chat-pop").is_hidden(), "kurz nach unten wischen schliesst")
    page.click("#chat-fab"); page.click("#chat-min"); check(page.locator("#chat-pop").is_hidden(), "pfeil schliesst weiter")
    page.click("#chat-fab"); b = page.locator("#chat-pop > header").bounding_box(); page.mouse.click(b["x"] + 60, b["y"] + 20); check(page.locator("#chat-pop").is_visible() and abs(top() - before) < 4, "antippen aendert nichts")
    page.click("#chat-min")
    # das Blatt: an der Kopfzeile nach unten ziehen schliesst
    page.evaluate("tab('payments')"); page.wait_for_selector(".pay-item"); page.locator(".pay-item").first.click(); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(300)
    drag(page, "#sheet > header", 40); check(page.locator("#sheet").is_visible(), "wenig ziehen laesst das blatt offen")
    drag(page, "#sheet > header", 200); check(page.locator("#sheet").is_hidden(), "blatt nach unten gezogen ist zu")
    page.close()
    # am Rechner aendert sich nichts: Kopfzeile ziehen tut nichts
    page = br.new_page(viewport={"width": 1320, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat-size','bm-chat-max']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    if page.locator("#chat-pop").is_hidden(): page.click("#chat-fab")
    b1 = page.locator("#chat-pop").bounding_box(); drag(page, "#chat-pop > header", 200); b2 = page.locator("#chat-pop").bounding_box()
    check(b1 == b2 and page.locator("#chat-max").is_visible(), f"rechner unveraendert {b1} {b2}")
    br.close()
check(not errors, f"js {errors}")
print("handyui ok", ok)
