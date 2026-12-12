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
with sync_playwright() as p:
    br = p.chromium.launch()
    page = br.new_page(viewport={"width": 1440, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat-size','bm-chat-max','bm-chat','bm-chat-leiste','bm-chat-leiste-breite']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    box = lambda sel: page.locator(sel).bounding_box()
    page.click("#chat-fab"); check(round(box("#chat-pop")["width"]) == 400 and round(box(".shell")["width"]) == 1440, "fenster schwebt")
    page.click("#chat-dock"); page.wait_for_timeout(300)
    b = box("#chat-pop"); check(round(b["x"]) == 1060 and round(b["y"]) == 0 and round(b["height"]) == 900 and round(box(".shell")["width"]) == 1060, f"angedockt {b}")
    check(page.get_attribute("#chat-dock", "aria-pressed") == "true", "knopf gedrueckt")
    for t in ["threads", "contracts", "calendar", "mails", "tax", "payments", "splitwise", "search", "knowledge", "import", "accounts", "settings", "graph", "today"]:
        page.evaluate(f"tab('{t}')"); page.wait_for_timeout(700)
        over = page.evaluate("() => { const m = document.querySelector('main'); return [m.scrollWidth - m.clientWidth, document.getElementById('list').scrollWidth - document.getElementById('list').clientWidth]; }")
        check(page.locator("#chat-pop").is_visible() and max(over) <= 1, f"{t}: leiste bleibt, nichts laeuft quer ueber {over}")
        page.screenshot(path=f"{umgebung.WORK}/dock-{t}.png")
    # Breite ziehen und merken
    g = box("#chat-size"); page.mouse.move(g["x"] + 5, 400); page.mouse.down(); page.mouse.move(g["x"] - 95, 420, steps=5); page.mouse.up(); page.wait_for_timeout(200)
    check(abs(box("#chat-pop")["width"] - 480) < 4 and abs(box(".shell")["width"] - 960) < 4, f"breite gezogen {box('#chat-pop')}")
    g = box("#chat-size"); page.mouse.move(g["x"] + 5, 400); page.mouse.down(); page.mouse.move(200, 400, steps=5); page.mouse.up(); page.wait_for_timeout(200)
    check(abs(box("#chat-pop")["width"] - (1440 - 872)) < 4, f"breite begrenzt {box('#chat-pop')['width']}")
    page.reload(); page.wait_for_timeout(1000); check(abs(box("#chat-pop")["width"] - 568) < 4 and "chat-dock" in page.get_attribute("body", "class"), "nach neuladen angedockt")
    # Eingang: die Leiste macht Platz, danach ist sie wieder da
    page.evaluate("tab('inbox')"); page.wait_for_timeout(700); check(page.locator("#chat-pop").is_hidden() and round(box(".shell")["width"]) == 1440, "im eingang weg")
    page.screenshot(path=str(umgebung.WORK / "dock-inbox.png"))
    page.evaluate("tab('today')"); page.wait_for_timeout(500); check(page.locator("#chat-pop").is_visible(), "danach wieder da")
    # maximieren hat Vorrang, zurueck fuehrt zur Leiste
    page.click("#chat-max"); page.wait_for_timeout(200); check(round(box("#chat-pop")["width"]) == 1440 - 56 and round(box(".shell")["width"]) == 1440, "maximiert ueber allem")
    page.click("#chat-max"); page.wait_for_timeout(200); check(abs(box("#chat-pop")["width"] - 568) < 4, "zurueck zur leiste")
    # minimieren gibt den Platz frei
    page.click("#chat-min"); page.wait_for_timeout(200); check(round(box(".shell")["width"]) == 1440 and page.locator("#chat-fab").is_visible(), "minimiert: voller platz")
    page.click("#chat-fab"); page.wait_for_timeout(200); check(abs(box(".shell")["width"] - 872) < 4, "wieder auf: leiste")
    # ein Blatt liegt ueber allem
    page.evaluate("tab('payments')"); page.wait_for_selector(".pay-item"); page.locator(".pay-item").first.click(); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(300)
    page.screenshot(path=str(umgebung.WORK / "dock-blatt.png")); page.keyboard.press("Escape"); check(page.locator("#sheet").is_hidden() and page.locator("#chat-pop").is_visible(), "esc schliesst erst das blatt")
    # schmales Fenster: wieder schwebend, Wahl bleibt
    page.set_viewport_size({"width": 1100, "height": 800}); page.wait_for_timeout(400)
    b = box("#chat-pop"); check(round(box(".shell")["width"]) == 1100 and b["y"] > 20 and page.locator("#chat-dock").is_hidden(), f"schmal schwebt {b}")
    page.set_viewport_size({"width": 1440, "height": 900}); page.wait_for_timeout(400); check(abs(box(".shell")["width"] - 872) < 4, "breit wieder leiste")
    page.click("#chat-dock"); page.wait_for_timeout(200); check(round(box(".shell")["width"]) == 1440 and round(box("#chat-pop")["width"]) == 400, f"abgedockt {box('#chat-pop')}")
    page.close()
    # knapp breit genug: 1280
    page = br.new_page(viewport={"width": 1280, "height": 800}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("localStorage.setItem('bm-chat-leiste','1'); localStorage.setItem('bm-chat','1'); localStorage.removeItem('bm-chat-leiste-breite')"); page.reload(); page.wait_for_timeout(1000)
    check(abs(page.locator("#chat-pop").bounding_box()["width"] - 380) < 4, f"1280: leiste {page.locator('#chat-pop').bounding_box()['width']}")
    for t in ["threads", "contracts", "calendar", "payments", "splitwise", "today"]:
        page.evaluate(f"tab('{t}')"); page.wait_for_timeout(700); page.screenshot(path=f"{umgebung.WORK}/dock1280-{t}.png")
    br.close()
check(not errors, f"js {errors}")
print("dockui ok", ok)
