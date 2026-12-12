"""Chat: fruehere Nachrichten zitieren (mehrere auf einmal) und aeltere Runden im Hintergrund zusammenfassen.
Die KI ist nachgestellt; geprueft wird, was die Seite zeigt und schickt."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json
from playwright.sync_api import sync_playwright
errors, sent, folded, ok = [], [], [], 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def queue(route):
    sent.append(json.loads(route.request.post_data)); route.fulfill(status=200, content_type="application/json", body=json.dumps({"auftrag": 980000 + len(sent), "davor": 0}))
def fold(route):
    folded.append(json.loads(route.request.post_data))
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"text": f"Zusammenfassung {len(folded)}: WWK, brief:5, Frist 31.12."}))
EMPTY = {"rechnung": None, "liste": None, "quellen": [], "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [], "zahlungen": [],
         "modell": "klein", "ort": "lokal", "notiz": "", "bezug": []}
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 1500, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/chat/auftrag", queue); page.route("**/api/chat/zusammenfassen", fold)
    models = {"modelle": [{"id": "llamacpp:gross", "name": "Gross", "ort": "lokal", "modell": "gross", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "", "aufwand": [], "stand": True, "kontext": 16384}}],
              "standard": "llamacpp:gross", "gesperrt": []}
    page.route("**/api/chat/modelle", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(models)))
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat','bm-chat-leiste','bm-chat-max','bm-chat-size']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    def ask(text, answer):
        page.fill("#chat-body textarea", text); page.click("#chat-body >> text=Senden"); page.wait_for_timeout(300)
        check(page.evaluate(f"chatNode.arrived({json.dumps({'id': 980000 + len(sent), 'status': 'fertig', 'ergebnis': {**EMPTY, 'antwort': answer}})})") is True, "antwort kommt an")
        page.wait_for_timeout(300)
    long = "Die WWK verlangt die Geburtsurkunde (brief:5). " * 60
    ask("Was will die WWK?", long)
    ask("Und bis wann?", "Bis zum 31.12.2026. " + long)
    check(not folded, "zwei runden: noch nichts zusammengefasst")
    ask("Was passiert sonst?", "Dann wird die Zulage zurückgefordert. " + long)
    page.wait_for_timeout(400)
    # 1. nach der dritten Antwort: die erste Runde wird zusammengefasst, die letzten zwei bleiben im Wortlaut
    check(len(folded) == 1 and len(folded[0]["verlauf"]) == 2 and folded[0]["modell"] == "llamacpp:gross" and folded[0]["bisher"] == "", folded)
    check(page.locator("text=Ältere Nachrichten gehen für die KI jetzt zusammengefasst mit").count() == 1, "hinweis")
    # 2. zitieren: zwei Nachrichten antippen, eine wieder abwaehlen, eine dritte dazu
    bubbles = page.locator(".chat-log .bubble:not(.wait)")
    check(bubbles.count() == 6, f"sechs blasen {bubbles.count()}")
    bubbles.nth(1).locator(".quote-pick").click(); bubbles.nth(2).locator(".quote-pick").click(); bubbles.nth(5).locator(".quote-pick").click()
    bubbles.nth(2).locator(".quote-pick").click()
    line = page.inner_text(".chat-quotes")
    check("Zitiert (2):" in line and "Alle entfernen" in line and page.locator(".chat-log .bubble.picked").count() == 2, line)
    page.screenshot(path=str(umgebung.WORK / "chat-zitieren.png"))
    page.fill("#chat-body textarea", "Fasse diese beiden zusammen."); page.click("#chat-body >> text=Senden"); page.wait_for_timeout(300)
    last = sent[-1]
    check([q["rolle"] for q in last["zitate"]] == ["ki", "ki"] and last["zitate"][0]["text"].startswith("Die WWK verlangt") and last["zitate"][1]["text"].startswith("Dann wird"), last["zitate"])
    # 3. die Zusammenfassung geht mit, der Verlauf beginnt danach
    check(last["kurz"] == "Zusammenfassung 1: WWK, brief:5, Frist 31.12." and len(last["verlauf"]) == 4 and last["verlauf"][0]["text"] == "Und bis wann?", (last["kurz"], len(last["verlauf"])))
    check(page.locator(".chat-quotes").is_hidden() and page.locator(".chat-log .bubble.picked").count() == 0, "nach dem senden: auswahl leer")
    check(page.locator(".chat-turn").last.locator("blockquote.chat-quote").count() == 2, "frage zeigt die zitate")
    check(page.evaluate(f"chatNode.arrived({json.dumps({'id': 980000 + len(sent), 'status': 'fertig', 'ergebnis': {**EMPTY, 'antwort': 'Beides betrifft die Zulage.'}})})") is True, "antwort")
    page.wait_for_timeout(400)
    check(len(folded) == 2 and folded[1]["bisher"] == "Zusammenfassung 1: WWK, brief:5, Frist 31.12." and folded[1]["verlauf"][0]["text"] == "Und bis wann?", folded[-1])
    turns = page.evaluate("chatTurns.map((t) => t.text)")
    check(turns[-2].startswith("(zitiert: „Die WWK verlangt"), turns[-2][:80])
    # 4. neues Gespraech: Zusammenfassung und Auswahl sind weg
    page.click("#chat-body >> text=Neues Gespräch"); page.wait_for_timeout(300)
    page.fill("#chat-body textarea", "Neu."); page.click("#chat-body >> text=Senden"); page.wait_for_timeout(300)
    check(sent[-1]["kurz"] == "" and sent[-1]["verlauf"] == [] and sent[-1]["zitate"] == [], sent[-1])
    br.close()
    br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/chat/auftrag", queue); page.route("**/api/chat/zusammenfassen", fold)
    page.route("**/api/chat/modelle", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(models)))
    page.goto(umgebung.URL); page.wait_for_timeout(900); page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    ask("Was will die WWK?", "Die Geburtsurkunde.")
    page.locator(".chat-log .bubble.ki .quote-pick").first.tap(); page.wait_for_timeout(200)
    check("Zitiert:" in page.inner_text(".chat-quotes") and page.evaluate("document.scrollingElement.scrollWidth") <= 390, "handy: antippen zitiert, nichts ragt heraus")
    page.screenshot(path=str(umgebung.WORK / "chat-zitieren-handy.png"))
    br.close()
check(not errors, f"js {errors}")
print("zitieren ok", ok)
