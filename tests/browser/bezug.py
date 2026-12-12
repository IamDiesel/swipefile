"""Der Chat weiss, was du offen hast; Notizen stehen in der Suche und im Graphen."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json, subprocess
from playwright.sync_api import sync_playwright
seed = json.loads(subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_vorgang.py")], check=True, capture_output=True, text=True).stdout.strip().split("\n")[-1])
tid = seed["tid"]; errors = []; sent = []; ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
def queue(route):   # die Nachricht abfangen: Hier zaehlt, was die Seite schickt, nicht die Antwort eines Modells
    sent.append(json.loads(route.request.post_data)); route.fulfill(status=200, content_type="application/json", body=json.dumps({"auftrag": 990000 + len(sent), "davor": 0}))
with sync_playwright() as p:
    br = p.chromium.launch()
    page = br.new_page(viewport={"width": 1500, "height": 900}); page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/api/chat/auftrag", queue)
    models = {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}}], "standard": "ollama:klein", "gesperrt": []}
    page.route("**/api/chat/modelle", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(models)))   # in der Testumgebung laeuft keine KI
    page.goto(umgebung.URL); page.wait_for_timeout(800); page.evaluate("for (const k of ['bm-chat','bm-chat-leiste','bm-chat-max','bm-chat-size']) localStorage.removeItem(k)"); page.reload(); page.wait_for_timeout(900)
    nid = page.evaluate(f"post('/api/vorgaenge/{tid}/eintrag', {{ art: 'notiz', titel: 'Zinkrinne Angebot', text: 'Der Dachdecker bietet die Zinkrinne für 1.480 EUR an. Rückruf bis Freitag.' }}).then((r) => r.id)")
    page.evaluate("tab('inbox')"); page.wait_for_timeout(700)
    check(page.locator("text=Laden fehlgeschlagen").count() == 0 and page.locator("#stack > *").count() >= 1, "eingang zeigt die karte der saat")
    about = lambda: page.inner_text(".chat-about") if page.locator(".chat-about").is_visible() else ""
    send = lambda text: (page.fill("#chat-body textarea", text), page.click("#chat-body >> text=Senden"), page.wait_for_timeout(400))
    # 1. ohne offenen Eintrag: keine Zeile, nichts wird mitgegeben
    page.evaluate("tab('today'); openChat()"); page.wait_for_timeout(600)
    check(about() == "", "heute: kein bezug " + about()); send("Was steht an?"); check(sent[-1]["geoeffnet"] == "", f"nichts mitgegeben {sent[-1]}")
    # 1b. eine Listenfrage: Unter der Antwort steht, was die App herausgesucht hat, jedes Schreiben zum Oeffnen
    listed = {"jahr": None, "thema": "Rentenversicherung", "sparte": "rente", "anzahl": 3, "mehr": False,
              "posten": [{"dokument_id": 900 + n, "adresse": f"brief:{900 + n}", "titel": f"Standmitteilung 202{n}", "absender": "Alpha Leben", "datum": f"202{n}-03-01", "kategorie": "Versicherung", "art": "Standmitteilung", "vertrag_id": 7 if n == 5 else None} for n in (5, 4, 3)],
              "absender": [{"name": "Alpha Leben", "anzahl": 3, "von": "2023-03-01", "bis": "2025-03-01", "beispiel": "Standmitteilung 2025", "vertraege": [7]}]}
    result = {"antwort": "Drei Schreiben von Alpha Leben.", "liste": listed, "rechnung": None, "quellen": [], "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [], "zahlungen": [], "modell": "klein", "ort": "lokal", "notiz": "", "bezug": []}
    check(page.evaluate(f"chatNode.arrived({json.dumps({'id': 990000 + len(sent), 'status': 'fertig', 'ergebnis': result})})") is True, "antwort kommt an")
    page.wait_for_selector(".chat-list"); shown = page.inner_text(".chat-list")
    check("Von der App herausgesucht: 3 Briefe zu „Rentenversicherung“, 1 Absender" in shown and "Mails sind nicht dabei" in shown, shown[:200])
    check(page.locator(".chat-list a").count() >= 3 and "01.03.2025 · Alpha Leben · Standmitteilung 2025" in shown and "vertrag:7" in shown, f"schreiben zum oeffnen: {shown[-200:]}")
    page.screenshot(path=str(umgebung.WORK / "chat-liste.png"))
    # 2. ein Vorgang ist offen: Die Zeile sagt es, die Nachricht traegt seine Adresse
    page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_selector("text=Notiz schreiben"); page.wait_for_timeout(300)
    check(about().startswith("Geöffnet: Vorgang „UI-Vorgang Dach“") and "Nicht mitgeben" in about(), "vorgang offen: " + about())
    send("Was ist hier der nächste Schritt?"); check(sent[-1]["geoeffnet"] == f"vorgang:{tid}" and sent[-1]["bereich"] == "", f"vorgang mitgegeben {sent[-1]['geoeffnet']}")
    # 3. abwaehlen gilt, solange er offen ist; nach dem Verlassen und Wiederkommen gilt er wieder
    page.click(".chat-about >> text=Nicht mitgeben"); check(about() == "", "abgewaehlt"); send("Und allgemein?"); check(sent[-1]["geoeffnet"] == "", "abgewaehlt: nichts mitgegeben")
    page.evaluate(f"showThread({tid})"); page.wait_for_timeout(600); check(about() == "", "neu gezeichnet: bleibt abgewaehlt")
    page.evaluate("tab('today')"); page.wait_for_timeout(600); check(about() == "", "andere ansicht: kein bezug")
    page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_timeout(700); check(about().startswith("Geöffnet: Vorgang"), "wieder geoeffnet: gilt wieder")
    # 4. ein Gespraech am Vorgang kennt ihn schon: keine zweite Zeile
    page.click("text=Neues Gespräch zum Vorgang") if page.locator("text=Neues Gespräch zum Vorgang").count() else page.evaluate(f"chatBox().talk({{ id: null, vorgang: {tid}, name: 'UI-Vorgang Dach' }}, [])")
    page.wait_for_timeout(400); check(about() == "" and page.locator(".chat-scope").is_visible(), "gespraech am vorgang: nur dessen zeile")
    page.click(".chat-scope >> text=Beenden"); page.wait_for_timeout(300); check(about().startswith("Geöffnet: Vorgang"), "beendet: der offene vorgang gilt wieder")
    # 5. aus einem Blatt heraus: "Frag die KI dazu" schliesst das Blatt und setzt den Bezug; er bleibt ueber Ansichten hinweg
    page.evaluate(f"openArtifact('notiz:{nid}', null, true)"); page.wait_for_selector("#sheet >> text=Frag die KI dazu"); page.click("#sheet >> text=Frag die KI dazu"); page.wait_for_timeout(400)
    check(page.is_hidden("#sheet") and about().startswith("Bezug: Notiz „Zinkrinne Angebot“") and "Entfernen" in about(), "bezug aus dem blatt: " + about())
    check(page.evaluate("document.activeElement.tagName") == "TEXTAREA", "schreibmarke im chat")
    page.evaluate("tab('today')"); page.wait_for_timeout(500); check(about().startswith("Bezug: Notiz"), "bezug bleibt in anderer ansicht")
    send("Fass das zusammen"); check(sent[-1]["geoeffnet"] == f"notiz:{nid}", f"notiz mitgegeben {sent[-1]['geoeffnet']}")
    page.click(".chat-about >> text=Entfernen"); check(about() == "", "entfernt")
    # 6. aus dem Editor: speichert und fragt dann
    page.evaluate(f"openNote({tid}, {nid}, null)"); page.wait_for_selector(".note-edit"); page.fill(".note-edit", "Der Dachdecker bietet die Zinkrinne für 1.390 EUR an."); page.click("#sheet >> text=Frag die KI dazu"); page.wait_for_timeout(700)
    check(page.is_hidden("#sheet") and about().startswith("Bezug: Notiz „Zinkrinne Angebot“"), "bezug aus dem editor")
    check("1.390" in page.evaluate(f"api('/api/notizen/{nid}').then((n) => n.text)"), "vorher gespeichert")
    page.click("#chat-body >> text=Neues Gespräch"); check(about() == "", "neues gespraech: bezug weg")
    # 6. Sammelkorb: mehrere Eintraege gehen zusammen mit, einzeln entfernbar
    page.evaluate(f"chatAdd('notiz:{nid}', 'Zinkrinne Angebot', 'Notiz', false); chatAdd('vorgang:{tid}', 'UI-Vorgang Dach', 'Vorgang', false)"); page.wait_for_timeout(300)
    check(about().startswith("Bezug (2): Notiz „Zinkrinne Angebot“") and "Vorgang „UI-Vorgang Dach“" in about() and "Alle entfernen" in about(), "korb: " + about())
    send("Vergleich die beiden"); check(sent[-1]["geoeffnet"] == "" and sent[-1]["bezug"] == [f"notiz:{nid}", f"vorgang:{tid}"], f"korb mitgegeben {sent[-1]}")
    page.click(f".chat-about button[aria-label='„UI-Vorgang Dach“ entfernen']"); page.wait_for_timeout(200)
    check(about().startswith("Bezug: Notiz „Zinkrinne Angebot“"), "einer entfernt: " + about())
    page.evaluate("for (let n = 1; n <= 6; n++) chatAdd('aufgabe:' + (900000 + n), 'Testaufgabe ' + n, 'Aufgabe', false)"); page.wait_for_timeout(300)
    check(about().startswith("Bezug (6):"), "hoechstens sechs: " + about())
    page.click(".chat-about >> text=Alle entfernen"); check(about() == "", "alle entfernt")
    # 7. Vorschlaege aus dem Chat: Vorgang, Zuordnen, Notiz zum Ankreuzen, der Termin oeffnet das Formular
    result = {"antwort": "Hier ist mein Vorschlag.", "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "zahlungen": [], "splitwise": [], "quellen": [],
              "vorgaenge": [{"name": "Garten 2027"}], "zuordnen": [{"adresse": f"notiz:{nid}", "ziel": f"vorgang:{tid}", "vorgang": "", "titel": "Notiz „Zinkrinne Angebot“", "ziel_titel": "Vorgang „UI-Vorgang Dach“"}],
              "notizen": [{"vorgang": "UI-Vorgang Dach", "vorgang_id": tid, "titel": "Rückruf", "text": "Freitag anrufen"}],
              "termine": [{"titel": "Dachdecker", "datum": "2026-12-16", "uhrzeit": "08:40", "notiz": ""}], "modell": "klein", "ort": "lokal", "notiz": "", "bezug": []}
    check(page.evaluate(f"chatNode.arrived({json.dumps({'id': 990000 + len(sent), 'status': 'fertig', 'ergebnis': result})})") is True, "antwort mit vorschlaegen kommt an")
    page.wait_for_timeout(300); shown = page.inner_text("#chat-body")
    check("Neuer Vorgang: Garten 2027" in shown and "Zuordnen: Vorgang „UI-Vorgang Dach“" in shown and "Notiz im Vorgang „UI-Vorgang Dach“" in shown
          and "Im Kalender anlegen …" in shown and "Ausgewählte übernehmen" in shown, "vorschlaege angezeigt: " + shown[-600:])
    check(page.locator("#chat-body >> text=An Vorgang hängen").count() == 1, "gespraech anhaengen angeboten")
    # 7. Suche: Notizen als eigene Gruppe; ein Tipp oeffnet den Editor
    page.evaluate("closeChat(); lastSearch = 'Zinkrinne'; tab('search'); showSearch('Zinkrinne')"); page.wait_for_selector("#list >> text=Notizen (1)")
    check(page.locator("#list .item >> text=Zinkrinne Angebot").count() == 1 and page.locator("#list >> text=im Vorgang „UI-Vorgang Dach“").count() == 1, "suchtreffer notiz")
    page.click("#list .item >> text=Zinkrinne Angebot"); page.wait_for_selector(".note-edit"); check(page.inner_text("#sheet-title") == "Notiz bearbeiten", "treffer oeffnet den editor"); page.evaluate("closeSheet()")
    # 8. Graph: Die Notiz haengt am Vorgang und laesst sich abwaehlen
    page.evaluate(f"openGraphAt('vorgang:{tid}')"); page.wait_for_selector(".graph-kinds >> text=Notizen"); page.wait_for_timeout(900)
    got = page.evaluate(f"api('/api/graph?mitte=vorgang:{tid}').then((g) => g.knoten.filter((n) => n.art === 'notiz').map((n) => n.titel))")
    check("Zinkrinne Angebot" in got and page.locator(".graph-kinds button[aria-pressed=true] >> text=Notizen").count() == 1, f"graph {got}")
    # 9. Handy: Die Zeile passt in die Breite
    page.evaluate(f"api('/api/vorgaenge/eintrag/{nid}', {{ method: 'DELETE' }})"); br.close()
    br = p.chromium.launch(); ctx = br.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True); page = ctx.new_page(); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(900); page.evaluate(f"tab('threads', true); showThread({tid})"); page.wait_for_selector("text=Notiz schreiben"); page.evaluate("openChat()"); page.wait_for_timeout(500)
    box = page.locator(".chat-about").bounding_box()
    check(box and box["x"] >= 0 and box["x"] + box["width"] <= 390 and about().startswith("Geöffnet: Vorgang"), f"handy: zeile in der breite {box}")
    br.close()
check(not errors, f"js {errors}")
print("bezugui ok", ok)
