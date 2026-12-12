"""Verdichten waehlen: an der Chatleiste (nur lokale Modelle), mit ⓘ-Erklaerung, gemerkt im Browser; Vorgaben in den
Einstellungen; die Zeile unter der Antwort zeigt, was verdichtet wurde. Die KI ist nachgestellt."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json
from playwright.sync_api import sync_playwright
errors, sent, ok = [], [], 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def queue(route):
    sent.append(json.loads(route.request.post_data)); route.fulfill(status=200, content_type="application/json", body=json.dumps({"auftrag": 970000 + len(sent), "davor": 0}))
LEVELS = [{"wert": w, "name": n, "kurz": n, "erklaerung": f"Erklärung {w}"} for w, n in
          [("auto", "Verdichten: automatisch"), ("aus", "Verdichten: aus"), ("1", "Verdichten: Stufe 1"), ("2", "Verdichten: Stufe 2"), ("3", "Verdichten: Stufe 3")]]
def models(vorgabe="auto"):
    return {"modelle": [{"id": "llamacpp:gross", "name": "Gross", "ort": "lokal", "modell": "gross", "hinweis": "Grosses Testmodell.",
                         "faehigkeiten": {"bilder": 0, "bilder_art": "", "stand": True, "kontext": 16384,
                                          "aufwand": [{"wert": "aus", "name": "Denken: aus", "erklaerung": "Antwortet sofort."},
                                                      {"wert": "high", "name": "Aufwand: hoch", "erklaerung": "Denkt gründlich nach."}]}},
                        {"id": "claude:sonnet", "name": "Claude", "ort": "online", "modell": "sonnet", "hinweis": "",
                         "faehigkeiten": {"bilder": 0, "bilder_art": "", "stand": False, "aufwand": []}}],
            "standard": "llamacpp:gross", "gesperrt": [], "verdichten": {"stufen": LEVELS, "hinweis": "Nachschlagen geht immer.", "vorgabe": {"chat": vorgabe, "karte": "auto"}}}
state = {"vorgabe": "auto"}
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1500, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/chat/auftrag", queue)
    page.route("**/api/chat/modelle", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(models(state["vorgabe"]))))
    page.goto(umgebung.URL); page.wait_for_timeout(800)
    page.evaluate("for (const k of Object.keys(localStorage)) if (k.startsWith('bm-verdichten') || k.startsWith('bm-modell') || k.startsWith('bm-chat') || k.startsWith('bm-wahl-offen')) localStorage.removeItem(k)")
    page.reload(); page.wait_for_timeout(900); page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    dense = page.locator("#chat-body select[aria-label='Verdichten']")
    # kompakt: Die Wahl steht hinter einer Zeile mit Modell und Stufe, die Modellbeschreibung im i
    summary = page.locator("#chat-body .chat-summary")
    check(summary.is_visible() and dense.is_hidden() and page.locator("#chat-body .chat > .chat-hint").last.inner_text() == "", f"zugeklappt: {summary.inner_text()}")
    summary.click(); page.wait_for_timeout(100)
    check(dense.is_visible() and dense.input_value() == "auto" and dense.get_attribute("title") == "Erklärung auto", "lokal: auswahl sichtbar, vorgabe automatisch, tooltip")
    check(page.locator("#chat-body select[aria-label='Verdichten'] option").count() == 5, "fuenf stufen")
    page.click("#chat-body .chat-info"); page.wait_for_timeout(150)
    helptext = page.inner_text("#chat-body .chat-help")
    check("Grosses Testmodell." in helptext and "Nachdenken" in helptext and "Denkt gründlich nach." in helptext and "Verdichten" in helptext and "Erklärung 3" in helptext and "✓ automatisch" in helptext, helptext)
    dense.select_option("3"); page.wait_for_timeout(100)
    check("✓ Stufe 3" in page.inner_text("#chat-body .chat-help") and dense.get_attribute("title") == "Erklärung 3", "auswahl im hilfetext markiert")
    page.screenshot(path=str(umgebung.WORK / "verdichten-chat.png"))
    page.fill("#chat-body textarea", "Was soll ich tun?"); page.click("#chat-body >> text=Senden"); page.wait_for_timeout(300)
    check(sent[-1]["verdichten"] == "3", sent[-1])
    result = {"antwort": "Erst die Frist.", "rechnung": None, "liste": None, "quellen": [], "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [],
              "zahlungen": [], "modell": "gross", "ort": "lokal", "notiz": "", "bezug": [],
              "verdichten": {"stufe": "3", "gewaehlt": "3", "verdichtet": [{"adresse": "brief:418", "behalten": 120, "gesamt": 520, "nach": "Was soll ich tun?"}, {"adresse": "brief:418", "behalten": 140, "gesamt": 520, "nach": "Fristen"}]}}
    check(page.evaluate(f"chatNode.arrived({json.dumps({'id': 970000 + len(sent), 'status': 'fertig', 'ergebnis': result})})") is True, "antwort")
    page.wait_for_timeout(200)
    check(page.locator("text=Verdichtet (Stufe 3): brief:418, 140 von 520 Sätzen, nach „Fristen“").count() == 1, "zeile unter der antwort: je brief der letzte stand")
    # gemerkt nach dem Neuladen; eine neue Vorgabe in den Einstellungen gilt wieder
    page.reload(); page.wait_for_timeout(900); page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    check(dense.input_value() == "3" and dense.is_visible() and "Verdichten 3" in summary.inner_text(), "gemerkt, auch dass die wahl offen war")
    state["vorgabe"] = "2"; page.reload(); page.wait_for_timeout(900); page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    check(dense.input_value() == "2", "neue vorgabe gilt")
    # online: keine Auswahl (dort gibt es nichts zu verdichten)
    page.select_option("#chat-body select[aria-label='Modell']", "claude:sonnet"); page.wait_for_timeout(200)
    check(dense.is_hidden() and "online" in page.locator("#chat-body .chat > .chat-hint").last.inner_text().lower(), "online: verdichten verborgen, hinweis online")
    # Einstellungen: Vorgaben fuer Chat und Karte, Kurzfassungen
    page.evaluate("tab('settings')"); page.wait_for_timeout(1500)
    chat_pick = page.locator("select[aria-label='Verdichten im Chat']")
    check(chat_pick.count() == 1 and page.locator("select[aria-label='Verdichten an der Karte']").count() == 1 and page.locator("select[aria-label='Kurzfassungen langer Briefe']").count() == 1, "einstellungen")
    chat_pick.select_option("1"); page.wait_for_timeout(900)
    check(page.locator("select[aria-label='Verdichten im Chat']").input_value() == "1", "gespeichert")
    page.locator("button[aria-label='Erklärung der Verdichtungsstufen']").click(); page.wait_for_timeout(150)
    check(page.locator(".item .chat-help").first.is_visible(), "ⓘ in den einstellungen")
    page.screenshot(path=str(umgebung.WORK / "verdichten-einstellungen.png"))
    page.locator("select[aria-label='Verdichten im Chat']").select_option("auto"); page.wait_for_timeout(600)
    br.close()
    br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/chat/modelle", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(models())))
    page.goto(umgebung.URL); page.wait_for_timeout(900); page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    page.locator("#chat-body .chat-summary").tap(); page.wait_for_timeout(150)
    check(page.locator("#chat-body select[aria-label='Verdichten']").is_visible() and page.evaluate("document.scrollingElement.scrollWidth") <= 390, "handy: passt in die breite")
    page.locator("#chat-body .chat-info").tap(); page.wait_for_timeout(150)
    check(page.locator("#chat-body .chat-help").is_visible(), "handy: ⓘ antippen")
    page.screenshot(path=str(umgebung.WORK / "verdichten-handy.png"))
    br.close()
check(not errors, f"js {errors}")
print("verdichtenwahl ok", ok)
