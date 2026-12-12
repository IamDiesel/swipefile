import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
import subprocess, sys, json
from playwright.sync_api import sync_playwright
B = umgebung.URL; ok = 0; errors = []
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
N = lambda t: t.replace("\xa0", " ")
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
subprocess.run([sys.executable, "-c", f"import psycopg; c=psycopg.connect('{umgebung.dsn()}', autocommit=True); "
                "c.execute(\"DELETE FROM eintrag WHERE extern_id LIKE 'beleg-test/%%'\"); "
                "c.execute(\"INSERT INTO eintrag (modul, art, extern_id, titel, absender, absender_adresse, text, empfangen) VALUES ('mail','mail','beleg-test/1','Ihr Einkauf bei REWE','REWE','bon@rewe.de','Kassenbon Summe 30,00 EUR','2026-12-01 10:00+01')\")"], check=True)
with sync_playwright() as p:
    br = p.chromium.launch()
    for scheme, size in (("dark", (390, 844)), ("light", (1320, 900))):
        if scheme == "light":
            subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
        page = br.new_page(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme); page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(B); page.wait_for_timeout(900)
        go = (lambda name: (page.click("#tab-ablage"), page.click(f"nav.subnav >> text={'Zahlungen' if name == 'payments' else 'Splitwise'}"))) if size[0] > 1000 else (lambda name: (page.click("#tab-more"), page.click(f"#list >> text={'Zahlungen' if name == 'payments' else 'Splitwise'}")))
        go("payments"); page.wait_for_selector(".pay-item")
        page.select_option(".pay-tools select >> nth=2", "ohne"); page.wait_for_timeout(600)
        check(page.locator(".pay-item").count() == 4, "filter ohne karte")
        page.locator(".pay-item", has_text="REWE").click(); page.wait_for_selector("#sheet:not([hidden])")
        check("Noch keine Splitwise-Karte" in page.inner_text("#sheet"), "blatt ohne karte")
        page.click("#sheet >> text=Als Splitwise-Karte vorlegen")
        page.fill("#sheet input[aria-label='Was war es?']", "Wocheneinkauf"); page.fill("#sheet input[aria-label='Betrag in Splitwise']", "15")
        page.click("#sheet >> text=In den Splitwise-Stapel legen"); page.wait_for_timeout(1200)
        sh = N(page.inner_text("#sheet"))
        check("Liegt jetzt im Splitwise-Stapel" in page.inner_text("#toast") and "Betrag in Splitwise: 15,00 € von 30,00 €" in sh and "Vorgelegt von: dir" in sh and "Notiz: Wocheneinkauf" in sh, "vorgelegt " + sh[:500])
        page.locator("#sheet").screenshot(path=f"{umgebung.WORK}/pay4-{scheme}-blatt-offen.png")
        page.click("#sheet >> text=Im Stapel entscheiden"); page.wait_for_selector(".pay-card:not(.behind)")
        for _ in range(8):
            if "REWE" in page.inner_text(".pay-card:not(.behind)"): break
            page.click("#list button[aria-label=Überspringen]"); page.wait_for_timeout(500)
        top = ".pay-card:not(.behind)"
        t = N(page.inner_text(top))
        check("Vorgelegt von dir" in t and page.input_value(f"{top} input[aria-label='Was war es?']") == "Wocheneinkauf" and page.input_value(f"{top} input[aria-label='Betrag in Splitwise']") == "15,00", "karte " + t[:300])
        check("Gleichmäßig (je 7,50 €)" in t, "aufteilung mit teilbetrag")
        page.fill(f"{top} input[aria-label='Betrag in Splitwise']", "20"); page.dispatch_event(f"{top} input[aria-label='Betrag in Splitwise']", "change"); page.wait_for_timeout(800)
        t = N(page.inner_text(top)); check("Gleichmäßig (je 10,00 €)" in t and "Geteilt werden 20,00 € von 30,00 €" in t, "teilbetrag geaendert " + t[:400])
        page.click(f"{top} >> text=Beleg anhängen (Brief oder Mail)"); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(900)
        check("Beleg für" in page.inner_text("#sheet"), "beleg-blatt")
        page.click("#sheet >> text=Ihr Einkauf bei REWE"); page.wait_for_timeout(1000)
        check("ist jetzt Beleg der Splitwise-Karte" in page.inner_text("#toast"), "beleg toast " + page.inner_text("#toast"))
        page.wait_for_selector(f"{top} >> text=E-Mail: Ihr Einkauf bei REWE")
        page.screenshot(path=f"{umgebung.WORK}/pay4-{scheme}-karte.png", full_page=size[0] < 1000)
        page.click("#list .pay-bar button.go"); page.wait_for_timeout(1200)
        check("In Splitwise eingetragen" in page.inner_text("#toast"), "geteilt " + page.inner_text("#toast"))
        go("payments"); page.wait_for_selector(".pay-item"); page.select_option(".pay-tools select >> nth=2", "drin"); page.wait_for_timeout(600)
        page.locator(".pay-item", has_text="REWE").click(); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(300)
        sh = N(page.inner_text("#sheet"))
        check("in Splitwise geteilt · entschieden von dir am" in sh and "Betrag in Splitwise: 20,00 € von 30,00 €" in sh and "bezahlt, Anne schuldet 10,00 €" in sh and "Ihr Einkauf bei REWE" in sh and "Ausgabe Nr." in sh, "blatt geteilt " + sh[:600])
        page.locator("#sheet").screenshot(path=f"{umgebung.WORK}/pay4-{scheme}-blatt-geteilt.png")
        page.click("#sheet-close"); page.select_option(".pay-tools select >> nth=2", "")
        # Vorschlaege aus dem Gespraech
        html = page.evaluate("""() => { const box = document.createElement('div'); showOrderResult(box, { vertraege: [], aufgaben: [], splitwise: [{ zahlung: 'zahlung:5', beschreibung: 'Einkauf', titel: 'REWE Markt', datum: '2026-12-01', betrag: '30.00', teilbetrag: '15.00', notiz: 'Wocheneinkauf', belege: ['mail:1'], beleg_titel: ['Ihr Einkauf bei REWE'] }] }); return box.innerText; }""")
        check("Splitwise-Karte: Einkauf" in N(html) and "davon 15,00 € teilen" in N(html) and "Belege: Ihr Einkauf bei REWE" in html, "chat-vorschlag " + html)
        if size[0] < 1000:
            go("splitwise"); page.wait_for_selector("text=Zuletzt entschieden"); page.wait_for_timeout(300)
            page.locator("text=Zuletzt entschieden").first.scroll_into_view_if_needed(); page.screenshot(path=str(umgebung.WORK / "pay4-dark-liste.png"))
            w = page.evaluate("() => Math.max(...[...document.querySelectorAll('.pay-row a')].map(a => a.getBoundingClientRect().right))")
            check(w <= 390, f"links bleiben im bild {w}")
        page.close()
    br.close()
check(not errors, f"js {errors}")
print("payui4 ok", ok)
