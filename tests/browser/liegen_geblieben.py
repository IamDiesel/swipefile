"""Liegen gebliebene Auftraege an die KI: Der Hinweis oben im Eingang zeigt sie; im Blatt stehen "Jetzt beantworten" und
"Verwerfen". Eine liegen gebliebene Chatfrage steht im Chat mit derselben Wahl."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
from playwright.sync_api import sync_playwright
umgebung.einrichten("browser_liegen", frisch=False)
from brainmanager.core import aufgaben, kischlange
from brainmanager.core.db import connect
errors, ok = [], 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with connect() as conn:
    aufgaben.ensure_schema(conn)
    conn.execute("DELETE FROM ki_auftrag WHERE auftrag->>'text' LIKE 'Liegentest%%'"); conn.commit()
    job = kischlange.add(conn, None, "chat", {"text": "Liegentest: Was war gestern?", "nutzer": "test", "verlauf": []})["id"]
    conn.execute("UPDATE ki_auftrag SET angelegt = now() - interval '30 hours' WHERE id = %s", (job,)); conn.commit()
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1400, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(1500)
    page.evaluate("tab('inbox')"); page.wait_for_timeout(500)
    check("liegen geblieben" in page.inner_text("#ki-chip"), page.inner_text("#ki-chip"))
    page.click("#ki-chip"); page.wait_for_selector("#sheet >> text=Liegen geblieben (1)")
    check(page.locator("#sheet >> text=Jetzt beantworten").count() == 1, "knopf im blatt")
    page.keyboard.press("Escape"); page.wait_for_timeout(200)
    page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    check("liegen geblieben" in page.inner_text("#chat-body"), "im chat")
    page.screenshot(path=str(umgebung.WORK / "liegen-geblieben.png"))
    page.click("#chat-body >> text=Verwerfen"); page.wait_for_timeout(700)
    with connect() as conn:
        check(conn.execute("SELECT status FROM ki_auftrag WHERE id = %s", (job,)).fetchone()[0] == "abgebrochen", "verworfen")
    check(not errors, errors)
    br.close()
with connect() as conn:
    conn.execute("DELETE FROM ki_auftrag WHERE auftrag->>'text' LIKE 'Liegentest%%'"); conn.commit()
print("liegen ok", ok)
