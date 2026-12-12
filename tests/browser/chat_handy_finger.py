"""Der Chat am Handy mit echten Beruehrungen statt Mausklicks: ziehen am Griff und am Titel, auch nach langem Druecken."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
from playwright.sync_api import sync_playwright
def touch_drag(cdp, page, x, y, dy, hold=0, steps=10):
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    if hold: page.wait_for_timeout(hold)
    for i in range(1, steps + 1):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y + dy * i / steps}]}); page.wait_for_timeout(30)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); page.wait_for_timeout(250)
with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=3, user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36")
    page = ctx.new_page(); log = []
    page.goto(umgebung.URL); page.wait_for_timeout(900)
    page.evaluate("for (const k of ['bm-chat-oben','bm-chat-max','bm-chat']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    page.evaluate("""() => { const h = document.querySelector('#chat-pop > header'); for (const t of ['pointerdown','pointermove','pointerup','pointercancel','contextmenu','touchstart','touchmove']) h.addEventListener(t, (e) => (window.__log = window.__log || []).push(t), true); }""")
    page.tap("#chat-fab"); page.wait_for_timeout(400)
    cdp = ctx.new_cdp_session(page); top = lambda: round(page.locator("#chat-pop").bounding_box()["y"])
    res = {}
    for name, x, y, hold in (("griff", 195, None, 0), ("titel", 80, None, 0), ("titel-lang", 80, None, 700), ("griff-lang", 195, None, 700)):
        page.evaluate("window.__log = []; localStorage.removeItem('bm-chat-oben'); document.getElementById('chat-pop').style.removeProperty('--chat-top')")
        b = page.locator("#chat-pop > header").bounding_box(); yy = b["y"] + (9 if name.startswith("griff") else 30)
        start = top(); touch_drag(cdp, page, x, yy, 250, hold)
        ev = page.evaluate("window.__log"); res[name] = (start, top(), page.locator("#chat-pop").is_visible(), [e for i, e in enumerate(ev) if i == 0 or ev[i - 1] != e])
    for k, v in res.items():
        if not (v[0] == 72 and v[1] == 322 and v[2] and "pointercancel" not in v[3]): print("FEHLER:", k, v[:3], v[3][-3:]); sys.exit(1)
    page.evaluate("localStorage.setItem('bm-chat-max','1'); localStorage.removeItem('bm-chat-oben')"); page.reload(); page.wait_for_timeout(900)
    if page.locator("#chat-pop").is_hidden(): page.tap("#chat-fab")
    page.wait_for_timeout(300); b = page.locator("#chat-pop > header").bounding_box(); start = top(); touch_drag(cdp, page, 80, b["y"] + 30, 250)
    if (start, top()) != (72, 322): print("FEHLER: mit gemerktem Vollbild", start, top()); sys.exit(1)
    br.close()
print("finger ok", len(res) + 1)
