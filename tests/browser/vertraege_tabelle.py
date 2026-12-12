"""Vertragsuebersicht als Tabelle: umschalten, sortieren, filtern (Name, Summe, Art, Status). Die Vertraege sind
nachgestellt; geprueft wird, was die Seite daraus macht."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json
from playwright.sync_api import sync_playwright
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def contract(n, name, art, amount, turnus, monthly, status="aktiv", sparte="", richtung="ausgabe", until=None):
    return {"id": n, "name": name, "anbieter": name + " AG", "art": art, "sparte_name": sparte, "betrag_eur": amount, "turnus": turnus, "monatlich_eur": monthly,
            "richtung": richtung, "status": status, "kuendigen_bis": until, "endet_am": until, "tage_bis_frist": 200 if until else None, "frist_bekannt": bool(until),
            "laufzeit_ende": until, "unterlagen": 0, "seit": None, "letzte_aenderung": None, "betrag_quelle": None, "betrag_frage": None, "gehoert_zu": None,
            "guthaben_eur": None, "kundennummer": "", "konto": "", "vorgaenge": []}
LIST = [contract(1, "Hausrat", "versicherung", 12.4, "monatlich", 12.4, sparte="Hausratversicherung", until="2027-03-31"),
        contract(2, "Streaming", "abo", 13.99, "monatlich", 13.99),
        contract(3, "Haftpflicht", "versicherung", 60.0, "jaehrlich", 5.0, sparte="Haftpflichtversicherung"),
        contract(4, "Fitness", "mitgliedschaft", 29.0, "monatlich", 29.0, status="gekuendigt"),
        contract(5, "Zeitung", "abo", None, "", 0.0),
        contract(6, "Miete Einlieger", "vertrag", 450.0, "monatlich", 450.0, richtung="einnahme")]
DATA = {"vertraege": LIST, "in_pruefung": 0, "summe": {"monatlich_eur": 31.39, "jaehrlich_eur": 376.68, "ausgaben": 4, "ohne_betrag": 1, "je_konto": {},
        "einnahmen_monatlich_eur": 450.0, "einnahmen_jaehrlich_eur": 5400.0, "einnahmen": 1}}
errors = []
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1400, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/vertraege", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(DATA)))
    page.goto(umgebung.URL); page.wait_for_timeout(700); page.evaluate("localStorage.removeItem('bm-vertraege-ansicht')")
    page.evaluate("tab('contracts')"); page.wait_for_selector("text=Laufende Verträge")
    check(page.locator("table.contract-table").count() == 0, "liste ist die vorgabe")
    page.click(".view-head >> button:has-text('Tabelle')"); page.wait_for_selector("table.contract-table")
    names = lambda: page.locator("table.contract-table tbody tr td:first-child a").all_inner_texts()
    check(names() == ["Haftpflicht", "Hausrat", "Miete Einlieger", "Streaming", "Zeitung"], f"laufend, nach name: {names()}")
    page.click("table.contract-table th button:has-text('Im Monat')"); page.wait_for_timeout(100)
    check(names() == ["Zeitung", "Haftpflicht", "Hausrat", "Streaming", "Miete Einlieger"], f"nach monat aufsteigend: {names()}")
    page.click("table.contract-table th button:has-text('Im Monat')"); page.wait_for_timeout(100)
    check(names()[0] == "Miete Einlieger" and page.get_attribute("table.contract-table th[aria-sort=descending]", "aria-sort") == "descending", f"absteigend: {names()}")
    page.select_option("select[aria-label='Nach Art filtern']", "Abo"); page.wait_for_timeout(100)
    check(sorted(names()) == ["Streaming", "Zeitung"], f"art abo: {names()}")
    page.select_option("select[aria-label='Nach Art filtern']", "Versicherung, Hausratversicherung"); page.wait_for_timeout(100)
    check(names() == ["Hausrat"], f"art mit sparte: {names()}")
    page.select_option("select[aria-label='Nach Art filtern']", ""); page.fill("input[aria-label='Ab €/Monat (Euro im Monat)']", "10"); page.fill("input[aria-label='Bis €/Monat (Euro im Monat)']", "20"); page.wait_for_timeout(100)
    check(sorted(names()) == ["Hausrat", "Streaming"], f"summe 10 bis 20 im monat: {names()}")
    foot = page.inner_text(".contract-table-view > p").replace("\xa0", " ")
    check(foot == "2 Verträge angezeigt · zusammen 26,39 € im Monat", foot)
    page.fill("input[aria-label='Ab €/Monat (Euro im Monat)']", ""); page.fill("input[aria-label='Bis €/Monat (Euro im Monat)']", "")
    page.fill("input[aria-label='Nach Vertrag oder Anbieter filtern']", "haft"); page.wait_for_timeout(100)
    check(names() == ["Haftpflicht"], f"name: {names()}")
    page.fill("input[aria-label='Nach Vertrag oder Anbieter filtern']", ""); page.select_option("select[aria-label='Nach Status filtern']", "ende"); page.wait_for_timeout(100)
    check(names() == ["Fitness"], f"gekuendigt: {names()}")
    page.select_option("select[aria-label='Nach Status filtern']", ""); page.wait_for_timeout(100)
    check(len(names()) == 6, "alle")
    page.screenshot(path=str(umgebung.WORK / "vertraege-tabelle.png"))
    page.reload(); page.wait_for_timeout(700); page.evaluate("tab('contracts')"); page.wait_for_selector("table.contract-table")
    check(True, "ansicht bleibt nach dem neuladen")
    page.click(".view-head >> button:has-text('Liste')"); page.wait_for_selector("text=Laufende Verträge"); check(page.locator("table.contract-table").count() == 0, "zurueck zur liste")
    br.close()
    br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/vertraege", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(DATA)))
    page.goto(umgebung.URL); page.wait_for_timeout(700); page.evaluate("localStorage.setItem('bm-vertraege-ansicht', 'tabelle'); tab('contracts')"); page.wait_for_selector("table.contract-table")
    wide = page.evaluate("document.scrollingElement.scrollWidth")
    check(wide <= 390, f"handy: die seite bleibt in der breite, die tabelle scrollt fuer sich ({wide})")
    br.close()
check(not errors, f"js {errors}")
print("vertragstabelle ok", ok)
