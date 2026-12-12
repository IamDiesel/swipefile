import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import subprocess, sys
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
H2 = '"Auftragskonto";"Buchungstag";"Valutadatum";"Buchungstext";"Verwendungszweck";"Beguenstigter/Zahlungspflichtiger";"Kontonummer";"BLZ";"Betrag";"Waehrung";"Info"\n'
other = (H2 + '"DE1";"01.12.2026";"01.12.2026";"LASTSCHRIFT";"REWE SAGT DANKE 4711";"REWE Markt GmbH";"DE87300308801908262006";"";"-30,00";"EUR";"Umsatz gebucht"\n'
            + '"DE1";"02.12.2026";"02.12.2026";"LASTSCHRIFT";"Neu";"Baeckerei";"DE1";"";"-4,00";"EUR";"Umsatz gebucht"\n').encode("cp1252")
errors = []
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(700)
    page.click("#tab-more"); page.click("#list >> text=Zahlungen"); page.wait_for_selector(".pay-item")
    page.set_input_files("#list input[type=file]", files=[{"name": "anders.csv", "mimeType": "text/csv", "buffer": other}])
    page.wait_for_selector(".pay-result"); page.wait_for_timeout(400)
    t = page.inner_text(".pay-result").replace("\xa0", " ")
    assert "1 neue Zahlung" in t and "1 vermutlich doppelt, nicht eingelesen" in t and "01.12.2026 −30,00 € REWE Markt GmbH" in t, t
    page.locator(".pay-result").screenshot(path=str(umgebung.WORK / "dup-result.png"))
    assert page.locator(".pay-item").count() == 10
    page.click(".pay-result >> text=Trotzdem einlesen"); page.wait_for_timeout(200)
    assert "Noch einmal tippen" in page.inner_text(".pay-result")
    page.click(".pay-result >> text=Noch einmal tippen"); page.wait_for_timeout(1500)
    t = page.inner_text(".pay-result").replace("\xa0", " ")
    assert "1 neue Zahlung" in t and "vermutlich" not in t and page.locator(".pay-item").count() == 11, t
    br.close()
print("dupui ok", errors)
