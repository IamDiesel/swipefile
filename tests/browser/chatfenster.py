import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import subprocess, sys
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
errors = []; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with sync_playwright() as p:
    br = p.chromium.launch()
    page = br.new_page(viewport={"width": 1320, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800)
    page.evaluate("localStorage.removeItem('bm-chat-size'); localStorage.removeItem('bm-chat-max')"); page.reload(); page.wait_for_timeout(800)
    if page.locator("#chat-pop").is_hidden(): page.click("#chat-fab")
    box = page.locator("#chat-pop").bounding_box(); check(round(box["width"]) == 400, f"standard {box}")
    g = page.locator("#chat-size").bounding_box()
    page.mouse.move(g["x"] + 8, g["y"] + 8); page.mouse.down(); page.mouse.move(g["x"] - 292, g["y"] - 92, steps=6); page.mouse.up()
    b2 = page.locator("#chat-pop").bounding_box(); check(abs(b2["width"] - 700) < 4 and abs(b2["height"] - (box["height"] + 100)) < 4 and abs((b2["x"] + b2["width"]) - (box["x"] + box["width"])) < 2, f"gezogen {b2}")
    page.screenshot(path=str(umgebung.WORK / "chat-gross.png"))
    page.reload(); page.wait_for_timeout(900)
    b3 = page.locator("#chat-pop").bounding_box(); check(abs(b3["width"] - b2["width"]) < 2, f"gemerkt {b3}")
    page.click("#chat-max"); page.wait_for_timeout(200)
    b4 = page.locator("#chat-pop").bounding_box(); check(abs(b4["width"] - (1320 - 56)) < 3 and abs(b4["height"] - (900 - 56)) < 3 and page.locator("#chat-size").is_hidden(), f"maximiert {b4}")
    check(page.get_attribute("#chat-max", "aria-label") == "Chat verkleinern", "knopf beschriftet")
    page.screenshot(path=str(umgebung.WORK / "chat-max.png"))
    page.reload(); page.wait_for_timeout(900); check("max" in page.get_attribute("#chat-pop", "class"), "maximiert gemerkt")
    page.click("#chat-max"); b5 = page.locator("#chat-pop").bounding_box(); check(abs(b5["width"] - b2["width"]) < 2, "zurueck auf gezogene groesse")
    page.dblclick("#chat-size"); b6 = page.locator("#chat-pop").bounding_box(); check(round(b6["width"]) == 400, f"doppelklick standard {b6}")
    # zu gross ziehen: bleibt im Fenster
    g = page.locator("#chat-size").bounding_box(); page.mouse.move(g["x"] + 8, g["y"] + 8); page.mouse.down(); page.mouse.move(-500, -500, steps=4); page.mouse.up()
    b7 = page.locator("#chat-pop").bounding_box(); check(b7["x"] >= 27 and b7["y"] >= 27, f"bleibt im fenster {b7}"); page.dblclick("#chat-size")
    # Vorschlag "Zahlung eintragen" im Gespraech
    txt = page.evaluate("""() => { const box = document.createElement('div'); showOrderResult(box, { vertraege: [], aufgaben: [], zahlungen: [{ datum: '2026-12-03', betrag: '2.00', empfaenger: 'Bäckerei Schmidt', zweck: 'Brötchen', splitwise: true, teilbetrag: '' }] }); return box.innerText; }""").replace("\\xa0", " ")
    check("Zahlung eintragen: Bäckerei Schmidt" in txt and "mit Splitwise-Karte" in txt and "03.12.2026" in txt, "vorschlag " + txt)
    # von Hand eintragen
    page.click("#chat-min"); page.click("#tab-ablage"); page.click("nav.subnav >> text=Zahlungen"); page.wait_for_selector(".pay-item")
    page.click("#list >> text=Zahlung von Hand eintragen"); page.wait_for_selector("#sheet:not([hidden])")
    page.fill("#sheet input[aria-label='Betrag in Euro']", "2,00"); page.fill("#sheet input[aria-label='Bei wem']", "Bäckerei Schmidt"); page.fill("#sheet input[aria-label='Wofür']", "Brötchen")
    page.check("#pay-manual-card"); page.click("#sheet button.primary"); page.wait_for_timeout(1300)
    check("in den Splitwise-Stapel gelegt" in page.inner_text("#toast"), "toast " + page.inner_text("#toast"))
    row = page.locator(".pay-item", has_text="Bäckerei Schmidt"); check("von Hand eingetragen" in row.inner_text() and "Splitwise: offen" in row.inner_text(), "zeile " + row.inner_text())
    row.click(); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(300)
    page.click("#sheet >> text=Zahlung löschen"); page.click("#sheet >> text=Noch einmal tippen"); page.wait_for_timeout(900)
    check(page.locator(".pay-item", has_text="Bäckerei Schmidt").count() == 0, "geloescht: " + page.inner_text("#toast") + " / sheet " + str(page.locator("#sheet").is_hidden()))
    page.close()
    # Handy: maximiert = ganzer Bildschirm
    page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("localStorage.removeItem('bm-chat-max')"); page.reload(); page.wait_for_timeout(800)
    page.click("#chat-fab"); m1 = page.locator("#chat-pop").bounding_box(); check(round(m1["y"]) == 72 and round(m1["width"]) == 390, f"handy normal {m1}")
    check(page.locator("#chat-max").is_hidden(), "am handy kein maximieren-knopf")
    br.close()
check(not errors, f"js {errors}")
print("chatui ok", ok)
