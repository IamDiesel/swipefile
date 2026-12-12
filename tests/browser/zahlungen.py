import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import subprocess, sys
from playwright.sync_api import sync_playwright
B = umgebung.URL; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
TOP = ".pay-card:not(.behind)"; errors = []
N = lambda t: t.replace("\xa0", " ")
def seed(*args):
    out = subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py"), *args], capture_output=True, text=True); assert out.returncode == 0, out.stderr
with sync_playwright() as p:
    br = p.chromium.launch()
    for scheme, size in (("light", (1320, 900)), ("dark", (390, 844))):
        seed("--ohne-import")   # ohne Import: hochladen ueber die Oberflaeche
        page = br.new_page(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme); page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(B); page.wait_for_timeout(1000)
        go = (lambda name: (page.click("#tab-ablage"), page.click(f"nav.subnav >> text={'Zahlungen' if name == 'payments' else 'Splitwise'}"))) if size[0] > 1000 else (lambda name: (page.click("#tab-more"), page.click(f"#list >> text={'Zahlungen' if name == 'payments' else 'Splitwise'}")))
        go("payments"); page.wait_for_selector("text=Noch keine Zahlungen")
        page.set_input_files("#list input[type=file]", files=[{"name": "umsatz.csv", "mimeType": "text/csv", "buffer": open(str(umgebung.WORK / "umsatz.csv"), "rb").read()}])
        page.wait_for_selector(".pay-item"); page.wait_for_timeout(300)
        r = N(page.inner_text(".pay-result"))
        check("9 neue Zahlungen vom 15.03.2026 bis 03.12.2026" in r and "davon 1 Eingang" in r and "6 von Amazon" in r and "5 neue Splitwise-Karten" in r and "2 davon schon in Splitwise" in r, "ergebnis " + r)
        check(N(page.inner_text(".pay-count")) == "9 Zahlungen · Abbuchungen 205,65 € · Eingänge 2.500,00 €", "summen " + page.inner_text(".pay-count"))
        check(page.locator(".pay-item").count() == 9 and "Splitwise: offen" in page.inner_text("#list") and "Amazon: Testlampe Mini 220" in page.inner_text("#list"), "liste")
        page.screenshot(path=f"{umgebung.WORK}/pay3-{scheme}-zahlungen.png", full_page=size[0] < 1000)
        page.select_option(".pay-tools select >> nth=0", "ein"); page.wait_for_timeout(500)
        check(page.locator(".pay-item").count() == 1 and "+2.500,00" in N(page.inner_text(".pay-item")), "filter eingang")
        page.select_option(".pay-tools select >> nth=0", ""); page.wait_for_timeout(400)
        page.fill(".pay-tools input[type=search]", "Testlampe"); page.wait_for_timeout(900)
        check(page.locator(".pay-item").count() == 2, "suche")
        page.locator(".pay-item", has_text="Mini").click(); page.wait_for_selector("#sheet:not([hidden])")
        sh = N(page.inner_text("#sheet"))
        check("−24,99 €" in sh and "UUID" in sh and "Verwendungszweck: 302-5832748-5579501" in sh and "Einem Vorgang, Vertrag, Termin oder einer Aufgabe zuordnen" in sh, "blatt " + sh[:400])
        page.click("#sheet >> text=Einem Vorgang, Vertrag, Termin oder einer Aufgabe zuordnen"); page.wait_for_timeout(500)
        check(page.locator(".pick-seg button[data-kind=aufgabe]").count() == 1, "ziel aufgabe")
        page.click("#sheet-close")
        if size[0] > 1000:
            page.fill(".pay-tools input[type=search]", ""); page.wait_for_timeout(700)
        go("splitwise"); page.wait_for_selector(TOP)
        t = N(page.inner_text(TOP))
        check("Donnerstag, 1. Oktober 2026" in t and "Zuordnen und kommentieren" in N(page.inner_text("#list")) and "Zahlung ansehen" in N(page.inner_text("#list")), "karte " + t[:200])
        check(page.locator("#list input[type=date]").input_value() == "2026-05-01", "stichtag")
        check("Schon in Splitwise (2, automatisch erkannt)" in page.inner_text("#list"), "erkannt")
        page.screenshot(path=f"{umgebung.WORK}/pay3-{scheme}-splitwise.png", full_page=size[0] < 1000)
        if size[0] > 1000:
            page.evaluate("document.activeElement.blur()"); page.keyboard.press("ArrowLeft"); page.wait_for_timeout(700)
            check("Nicht geteilt" in page.inner_text("#toast"), "pfeil links")
            page.click("#list >> text=Zahlung ansehen"); page.wait_for_selector("#sheet:not([hidden])")
            check("Zahlung" in page.inner_text("#sheet") and "UUID" in page.inner_text("#sheet"), "zahlung aus karte")
            page.click("#sheet-close")
            page.fill("#list input[type=date]", "2026-11-01"); page.dispatch_event("#list input[type=date]", "change"); page.wait_for_timeout(900)
            check("Karten ab 01.11.2026" in page.inner_text("#toast"), "stichtag geaendert " + page.inner_text("#toast"))
            # Suche
            page.click("#tab-search"); page.fill("#list input[type=search]", "Testlampe"); page.keyboard.press("Enter"); page.wait_for_timeout(1200)
            check("Zahlungen (2)" in page.inner_text("#list"), "suche zeigt zahlungen " + page.inner_text("#list")[:300])
        page.close()
    br.close()
check(not errors, f"js {errors}")
print("payui3 ok", ok)
