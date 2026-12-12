import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json, subprocess
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)   # der Test braucht Zahlungen; allein gestartet gaebe es sonst keine
seed = json.loads(subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_vorgang.py")], check=True, capture_output=True, text=True).stdout.strip().split("\n")[-1])
tid, task = seed["tid"], seed["task"]; errors = []; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with sync_playwright() as p:
    br = p.chromium.launch()
    page = br.new_page(viewport={"width": 1440, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat','bm-chat-leiste','bm-chat-max','bm-chat-size']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_selector("text=Notiz schreiben")
    check(page.locator("#list >> text=Eintragen").count() == 0, "die alte eintragen-zeile ist weg")
    # neue Notiz im Editor
    page.click("text=Notiz schreiben"); page.wait_for_selector(".note-edit")
    check("wide-sheet" in page.get_attribute("#sheet", "class") and page.inner_text("#sheet-title") == "Neue Notiz", "editor offen")
    page.fill("#sheet-body input[aria-label='Titel der Notiz']", "Telefonat Dachdecker")
    page.fill(".note-edit", f"Angebot liegt vor\nRückruf am Montag\nSiehe aufgabe:{task}")
    page.evaluate("() => { const t = document.querySelector('.note-edit'); t.focus(); t.setSelectionRange(0, 34); }"); page.click(".note-tools >> text=Liste")
    check(page.input_value(".note-edit").startswith("- Angebot liegt vor\n- Rückruf am Montag\nSiehe"), "liste " + page.input_value(".note-edit"))
    page.evaluate("() => { const t = document.querySelector('.note-edit'); t.setSelectionRange(2, 9); }"); page.click(".note-tools >> text=Fett")
    check("- **Angebot** liegt vor" in page.input_value(".note-edit"), "fett")
    # Verweis einfuegen ueber die Suche
    page.evaluate("() => { const t = document.querySelector('.note-edit'); t.setSelectionRange(t.value.length, t.value.length); }")
    page.click(".note-tools >> text=Verweis einfügen"); page.fill(".note-find input", "Amazon"); page.wait_for_selector(".note-hits .call"); first = page.locator(".note-hits .call").first.inner_text()
    page.locator(".note-hits .call").first.click(); val = page.input_value(".note-edit")
    check(page.locator(".note-find").is_hidden() and val.rstrip().split(" ")[-1].split(":")[0] in ("brief", "mail", "aufgabe", "zahlung", "eintrag"), f"verweis eingefuegt {val!r} / {first}")
    page.click(".note-tools >> text=Vorschau"); check(page.locator(".note-preview ul li").count() == 2 and page.locator(".note-preview b").count() >= 1 and page.locator(".note-preview .addr.ref").count() == 2, "vorschau " + page.inner_html(".note-preview")[:300])
    page.screenshot(path=str(umgebung.WORK / "notiz-vorschau.png")); page.click(".note-tools >> text=Schreiben")
    page.screenshot(path=str(umgebung.WORK / "notiz-editor.png"))
    page.click("#sheet-body >> text=Speichern"); page.wait_for_timeout(900)
    check("Notiz gespeichert" in page.inner_text("#toast") and page.locator("#sheet").is_hidden(), "gespeichert: " + page.inner_text("#toast"))
    item = page.locator(".note-item", has_text="Telefonat Dachdecker"); check(item.count() == 1 and item.locator(".note-text li").count() == 2 and item.locator(".addr.ref").count() == 2, "zeitleiste zeigt die notiz gesetzt")
    page.screenshot(path=str(umgebung.WORK / "notiz-vorgang.png"))
    # bearbeiten: Verweise, Entwurf ueberlebt das Schliessen
    item.locator("text=Bearbeiten").click(); page.wait_for_selector(".note-edit"); page.wait_for_timeout(300)
    check(page.locator("#sheet-body >> text=Verweist auf").count() == 1 and page.locator("#sheet-body .item").count() >= 2 and "aus dem Text" in page.inner_text("#sheet-body"), "verweise im editor")
    page.fill(".note-edit", "Neuer Text ohne Verweise"); page.keyboard.press("Escape"); check(page.locator("#sheet").is_hidden(), "zu")
    item.locator("text=Bearbeiten").click(); page.wait_for_selector(".note-edit")
    check("Entwurf wiederhergestellt" in page.inner_text("#sheet-body") and page.input_value(".note-edit") == "Neuer Text ohne Verweise", "entwurf wieder da")
    page.click("#sheet-body >> text=Verwerfen"); page.wait_for_timeout(500); check("Angebot" in page.input_value(".note-edit"), "verworfen")
    # von der Aufgabe aus: die Notiz steht dort, ein Tipp oeffnet sie
    page.keyboard.press("Escape"); page.evaluate(f"openArtifact('aufgabe:{task}')"); page.wait_for_selector("#sheet:not([hidden])"); page.wait_for_timeout(400)
    check("Telefonat Dachdecker" in page.inner_text("#sheet-body") and page.locator("#sheet-body >> text=Notiz dazu schreiben").count() == 1, "rueckrichtung an der aufgabe: " + page.inner_text("#sheet-body")[:300])
    page.keyboard.press("Escape")
    # loeschen
    item.locator("text=Bearbeiten").click(); page.wait_for_selector(".note-edit"); page.click("#sheet-body >> text=Notiz löschen"); page.click("#sheet-body >> text=Noch einmal tippen"); page.wait_for_timeout(800)
    check(page.locator(".note-item", has_text="Telefonat Dachdecker").count() == 0, "geloescht")
    # Gespraeche am Vorgang
    talk = page.locator(".talk-list .item"); check(talk.count() == 1 and "Was ist der Stand beim Dach?" in talk.inner_text() and "1 Frage" in talk.inner_text(), "gespeichertes gespraech in der liste: " + page.inner_text(".talk-list"))
    talk.locator("text=Weiterführen").click(); page.wait_for_timeout(700)
    check(page.locator("#chat-pop").is_visible() and page.locator("#chat-body .bubble").count() == 2 and "Rückruf steht aus" in page.inner_text("#chat-body .chat-log"), "wortlaut im chat")
    chip = page.inner_text("#chat-body .chat-scope"); check("Gespräch zum Vorgang" in chip and "UI-Vorgang Dach" in chip and "bleibt dort gespeichert" in chip, "hinweis " + chip)
    page.screenshot(path=str(umgebung.WORK / "notiz-gespraech.png"))
    page.click("#chat-body >> text=Neues Gespräch"); page.wait_for_timeout(300); chip = page.inner_text("#chat-body .chat-scope")
    check("mit deiner ersten Nachricht gespeichert" in chip and page.locator("#chat-body .bubble").count() == 0, "neues im selben vorgang " + chip)
    page.click("#chat-body .chat-scope >> text=Beenden"); page.wait_for_timeout(300); check(page.locator("#chat-body .chat-scope").is_hidden(), "beendet: normaler chat")
    page.click("#chat-min"); page.click("text=Neues Gespräch mit der KI"); page.wait_for_timeout(600)
    check("Die KI sieht die Zeitleiste und deine Notizen" in page.inner_text("#chat-body .chat-log") and "ersten Nachricht" in page.inner_text("#chat-body .chat-scope"), "neues gespraech vom vorgang aus")
    # ein Wechsel der Ansicht beendet das Vorgangs-Gespraech nicht
    page.evaluate("tab('today')"); page.wait_for_timeout(500); check(page.locator("#chat-body .chat-scope").is_visible(), "bleibt beim wechsel der ansicht")
    page.click("#chat-min"); page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_selector(".talk-list .item")
    # umbenennen und loeschen
    page.locator(".talk-list .item >> text=Umbenennen").click(); page.keyboard.type("Dach: Stand"); page.keyboard.press("Enter"); page.wait_for_timeout(600)
    check("Dach: Stand" in page.inner_text(".talk-list"), "umbenannt " + page.inner_text(".talk-list"))
    page.locator(".talk-list .item >> text=Löschen").click(); page.locator(".talk-list .item >> text=Wirklich löschen?").click(); page.wait_for_timeout(600)
    check(page.locator(".talk-list .item").count() == 0, "gespraech geloescht")
    page.close()
    page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900); page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_selector("text=Notiz schreiben")
    page.screenshot(path=str(umgebung.WORK / "notiz-handy-vorgang.png")); page.click("text=Notiz schreiben"); page.wait_for_selector(".note-edit"); page.fill(".note-edit", "## Stand\n- [ ] Rückruf\n- [x] Angebot"); page.wait_for_timeout(200)
    over = page.evaluate("() => document.getElementById('sheet-body').scrollWidth - document.getElementById('sheet-body').clientWidth"); check(over <= 1, f"handy: nichts laeuft quer {over}")
    page.screenshot(path=str(umgebung.WORK / "notiz-handy.png"))
    br.close()
check(not errors, f"js {errors}")
print("notizui ok", ok)
