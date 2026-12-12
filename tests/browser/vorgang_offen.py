"""Vorgaenge (Wunsch vom 10.12.2026): Beim Anlegen einer Aufgabe auf der Startseite den Vorgang aus einer Liste waehlen
(antippen zeigt alle, tippen grenzt ein, Enter waehlt); im Vorgang oben das Offene nach Frist; von Hand eine Aufgabe
anlegen und etwas aus dem Archiv dazuholen."""
import sys
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
from playwright.sync_api import sync_playwright
umgebung.einrichten("browser_vorgang_offen", frisch=False)
from brainmanager.core.db import connect
errors, ok = [], 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
T = date.today()
with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Offentest%%'"); conn.execute("DELETE FROM vorgang WHERE name LIKE 'Offentest%%'")
    conn.execute("DELETE FROM dokument WHERE paperless_id = 984001")
    conn.execute("INSERT INTO dokument (paperless_id, titel, absender, datum, kategorie) VALUES (984001, 'Offentest Mietvertrag', 'Vermieter Beispiel', %s, 'Wohnen')", (T,))
    conn.commit()
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1400, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(1200)
    tid = page.evaluate("post('/api/vorgaenge', { name: 'Offentest Umzug' }).then((r) => r.id)")
    for title, due in (("Offentest alt", T - timedelta(days=2)), ("Offentest bald", T + timedelta(days=3)), ("Offentest irgendwann", None)):
        page.evaluate(f"post('/api/aufgaben', {{ titel: '{title}', faellig: {repr(due.isoformat()) if due else 'null'}, vorgang: 'Offentest Umzug' }})")
    # Startseite: neue Aufgabe, Vorgang aus der Liste
    page.evaluate("tab('today')"); page.wait_for_timeout(900)
    page.fill("input[aria-label='Neue Aufgabe']", "Offentest Kartons holen")
    page.click("input[aria-label='Vorgang']"); page.wait_for_timeout(500)
    check(page.locator(".combo-list [role=option]").count() >= 1, "antippen zeigt alle laufenden vorgaenge")
    page.keyboard.type("offentest um"); page.wait_for_timeout(400)
    first = page.locator(".combo-list [role=option]").first
    check("Offentest Umzug" in first.inner_text() and "3 offen" in first.inner_text() and "1 überfällig" in first.inner_text(), first.inner_text())
    page.keyboard.press("Enter"); page.wait_for_timeout(150)
    check(page.input_value("input[aria-label='Vorgang']") == "Offentest Umzug" and page.locator(".combo-list").count() == 0, "enter waehlt")
    page.locator("input[aria-label='Neue Aufgabe']").press("Enter"); page.wait_for_timeout(800)
    # im Vorgang: Offenes nach Frist
    page.evaluate("tab('threads')"); page.wait_for_timeout(1200); page.evaluate(f"showThread({tid})"); page.wait_for_timeout(900)
    body = page.inner_text("#list")
    check("4 Aufgaben" in body and "1 überfällig" in body and "Überfällig (1)" in body and "Nächste 7 Tage (1)" in body and "Ohne Datum (2)" in body, body[:600])
    check(body.index("Offen") < body.index("Verlauf"), "offenes steht vor dem verlauf")
    page.click("text=+ Aufgabe"); page.fill("input[aria-label='Neue Aufgabe im Vorgang']", "Offentest Ummeldung")
    page.fill("input[aria-label='Frist']", (T + timedelta(days=20)).isoformat()); page.click(".thread-add >> text=Anlegen"); page.wait_for_timeout(900)
    body = page.inner_text("#list")
    check("Später (1)" in body and "Offentest Ummeldung" in body and "5 Aufgaben" in body, "von hand angelegt")
    # aus dem Archiv dazuholen
    page.click("text=+ Eintrag aus dem Archiv"); page.fill("input[aria-label='Im Archiv suchen']", "Offentest Mietvertrag"); page.keyboard.press("Enter")
    page.wait_for_selector("#sheet >> text=Offentest Mietvertrag"); page.click("#sheet button.call >> text=Offentest Mietvertrag"); page.wait_for_timeout(900)
    check("Offentest Mietvertrag" in page.inner_text("#list .tl"), "brief steht im verlauf")
    page.screenshot(path=str(umgebung.WORK / "vorgang-offen.png"), full_page=True)
    # Vorgaenge-Liste: ueberfaellig steht dabei
    page.evaluate("remember('bm-vorgaenge', 'liste'); showThreads()"); page.wait_for_timeout(700)
    check("davon 1 überfällig" in page.inner_text("#list"), "liste zeigt ueberfaellig")
    br.close()
    br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(1200); page.evaluate("tab('today')"); page.wait_for_timeout(800)
    page.locator("input[aria-label='Neue Aufgabe']").tap(); page.locator("input[aria-label='Vorgang']").tap(); page.wait_for_timeout(500)
    box = page.locator(".combo-list").bounding_box()
    check(box and box["x"] >= 0 and box["x"] + box["width"] <= 391, f"handy: liste passt {box}")
    page.screenshot(path=str(umgebung.WORK / "vorgang-auswahl-handy.png"))
    br.close()
with connect() as conn:
    conn.execute("DELETE FROM aufgabe WHERE titel LIKE 'Offentest%%'"); conn.execute("DELETE FROM vorgang WHERE name LIKE 'Offentest%%'")
    conn.execute("DELETE FROM dokument WHERE paperless_id = 984001"); conn.commit()
check(not errors, errors)
print("vorgang offen ok", ok)
