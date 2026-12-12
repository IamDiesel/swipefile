"""Adressen in der Notiz einer Aufgabe sind Verweise (auch brief:N#K), die Suchseite hat Suchtipps zum Uebernehmen,
und eine Suche mit Filtern zeigt, wie sie verstanden wurde."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
from playwright.sync_api import sync_playwright
errors, ok = [], 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1400, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900)
    tid = page.evaluate("post('/api/aufgaben', { titel: 'Verweistest Unterlagen', notiz: 'Erst brief:412#3 lesen.\\n- dann mail:88 prüfen', geplant: dayPlus(0) }).then((r) => r.id)")
    page.evaluate("window._opened = []; window.openArtifact = (a) => window._opened.push(a); tab('today')"); page.wait_for_timeout(700)
    page.click("text=Verweistest Unterlagen"); page.wait_for_timeout(200)
    refs = page.locator(".task-more .addr.ref")
    check(refs.count() == 2 and refs.nth(0).inner_text() == "brief:412#3" and refs.nth(1).inner_text() == "mail:88", f"verweise {refs.all_inner_texts()}")
    check(page.locator(".task-more .note-text li").count() == 1, "liste in der notiz gesetzt")
    refs.nth(0).click(); page.wait_for_timeout(100)
    check(page.evaluate("window._opened") == ["brief:412"], "oeffnet den brief, nicht den abschnitt")
    page.screenshot(path=str(umgebung.WORK / "verweise-aufgabe.png"))
    page.evaluate(f"post('/api/aufgaben/{tid}/entscheidung', {{ aktion: 'verwerfen' }})"); page.wait_for_timeout(200)
    page.evaluate("lastSearch = ''; tab('search')"); page.wait_for_timeout(400)
    page.click("#list details.search-help summary"); page.wait_for_timeout(100)
    check(page.locator("#list .search-help li").count() == 9, "neun suchtipps")
    page.fill("#list .search input", "Zulage"); page.click("#list .search-help >> text=jahr:2024"); page.wait_for_timeout(100)
    check(page.input_value("#list .search input") == "Zulage jahr:2024", page.input_value("#list .search input"))
    page.fill("#list .search input", 'absender:"Deutsche Rente"  Zulage   -Werbung'); page.press("#list .search input", "Enter"); page.wait_for_timeout(800)
    check('zu „Zulage -Werbung absender:"Deutsche Rente"“' in page.inner_text("#list .view-head"), page.inner_text("#list .view-head"))
    page.screenshot(path=str(umgebung.WORK / "suchtipps.png"))
    check(not errors, errors)
    br.close()
print("verweise ok", ok)
