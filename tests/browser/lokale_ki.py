import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import json, urllib.request, sys
from playwright.sync_api import sync_playwright
def call(path, body=None):
    req = urllib.request.Request(umgebung.URL + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read())
g = call("/api/einstellungen/lokal"); assert g["haltezeit"] == 30 and g["kontext"] == 8192, g
errors = []
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(700)
    page.evaluate("tab('settings')"); page.wait_for_selector("text=Modell geladen lassen")
    page.select_option("select[aria-label=Kontextgröße]", "16384"); page.wait_for_timeout(600)
    page.select_option("select[aria-label=Haltezeit]", "60"); page.wait_for_timeout(600)
    assert "Zeitmessung" in page.inner_text("#list") and "Noch keine Anfrage gemessen" in page.inner_text("#list")
    page.locator("text=Modell geladen lassen").scroll_into_view_if_needed(); page.screenshot(path=str(umgebung.WORK / "local-settings.png"))
    # Modell je Aufgabe. Im Testdienst laeuft keine lokale KI: Die Antwort der Schnittstelle ist nachgestellt,
    # geprueft wird, was die Seite daraus macht und was sie zurueckschickt.
    models = [{"id": "ollama:qwen3.5:4b", "name": "qwen3.5:4b", "hinweis": "Klein und schnell."}, {"id": "ollama:gemma4:e4b", "name": "gemma4:e4b", "hinweis": "Klein, von Google."},
              {"id": "llamacpp:qwen4-35b", "name": "Qwen 4 35B", "hinweis": "Großes Modell auf diesem Rechner."}]
    steps = [{"wert": "aus", "name": "Denken: aus"}, {"wert": "medium", "name": "Aufwand: mittel"}, {"wert": "high", "name": "Aufwand: hoch"}]
    def task(key, title, default, value="", saved="", levels=(), level=""):
        return {"schluessel": key, "titel": title, "text": "Erklärung zu " + title, "wert": value, "gespeichert": saved or value, "vorgabe": default, "gilt": value or default,
                "denkstufen": list(levels), "denken": level}
    answer = {"aufgaben": [task("briefe", "Neue Schreiben", "llamacpp:qwen4-35b", levels=steps, level="medium"), task("mails", "Mails und Sammelimport", "ollama:gemma4:e4b"),
                           task("vertraege", "Verträge erkennen", "ollama:qwen3.5:4b", saved="llamacpp:bonsai-2.5-27b"), task("chat", "Gespräch", "llamacpp:qwen4-35b", "ollama:gemma4:e4b")],
              "modelle": models, "standard": "ollama:qwen3.5:4b", "fehlt": [{"name": "Bonsai 2.5 27B", "grund": "der llama.cpp-Server läuft nicht"}]}
    sent = []
    def serve(route):
        if route.request.method == "POST":
            sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(answer))
    page.route("**/api/einstellungen/modelle", serve)
    page.evaluate("tab('settings')"); page.wait_for_selector("select[aria-label='Modell für Neue Schreiben']")
    picks = {key: page.locator(f"select[aria-label='Modell für {title}']") for key, title in (("briefe", "Neue Schreiben"), ("mails", "Mails und Sammelimport"), ("vertraege", "Verträge erkennen"), ("chat", "Gespräch"))}
    assert picks["briefe"].locator("option").all_inner_texts() == ["Voreinstellung (Qwen 4 35B)", "qwen3.5:4b", "gemma4:e4b", "Qwen 4 35B"], picks["briefe"].locator("option").all_inner_texts()
    assert picks["briefe"].input_value() == "" and picks["chat"].input_value() == "ollama:gemma4:e4b" and picks["mails"].locator("option").first.inner_text() == "Voreinstellung (gemma4:e4b)"
    text = page.inner_text("#list")
    assert "Großes Modell auf diesem Rechner." in text and "Gerade nicht erreichbar: Bonsai 2.5 27B" in text, text[:600]
    assert text.count("Das zuletzt gewählte Modell ist gerade nicht erreichbar") == 1   # nur bei den Vertraegen: Bonsai war gewaehlt und fehlt
    # Nachdenken: nur dort waehlbar, wo das Modell der Aufgabe Stufen kennt; nicht beim Gespraech (dort steht es an der Eingabe)
    think = lambda title: page.locator(f"select[aria-label='Nachdenken für {title}']")
    assert think("Neue Schreiben").is_visible() and think("Neue Schreiben").input_value() == "medium" and think("Neue Schreiben").locator("option").all_inner_texts() == ["Denken: aus", "Aufwand: mittel", "Aufwand: hoch"]
    assert not think("Mails und Sammelimport").is_visible() and not think("Gespräch").is_visible()
    think("Neue Schreiben").select_option("high"); page.wait_for_timeout(400)
    assert sent == [{"aufgabe": "briefe", "denken": "high"}], sent
    sent.clear()
    answer["aufgaben"][0] = task("briefe", "Neue Schreiben", "llamacpp:qwen4-35b", "ollama:qwen3.5:4b")   # das neue Modell kennt keine Stufen: Die Auswahl verschwindet
    picks["briefe"].select_option("ollama:qwen3.5:4b"); page.wait_for_timeout(400)
    assert not think("Neue Schreiben").is_visible()
    picks["chat"].select_option(""); page.wait_for_timeout(400)
    assert sent == [{"aufgabe": "briefe", "wert": "ollama:qwen3.5:4b"}, {"aufgabe": "chat", "wert": ""}], sent
    # Gespraech hat Vorrang: die Bereitzeit
    ready = page.locator("select[aria-label='Bereitzeit nach einer Antwort']")
    assert ready.input_value() == "5" and ready.locator("option").all_inner_texts() == ["Nicht warten", "2 Minuten", "5 Minuten", "10 Minuten", "15 Minuten", "30 Minuten"]
    ready.select_option("10"); page.wait_for_timeout(400)
    assert page.evaluate("api('/api/einstellungen/lokal').then((d) => d.bereit)") == 10
    ready.select_option("5"); page.wait_for_timeout(300)
    assert "Klein und schnell." in page.inner_text("#list")   # der Hinweis folgt der Wahl
    wide = page.evaluate("document.scrollingElement.scrollWidth")
    assert wide <= 390, f"die Seite ist am Handy breiter als der Bildschirm: {wide}"
    page.locator("text=Welches Modell auf diesem Rechner").scroll_into_view_if_needed(); page.screenshot(path=str(umgebung.WORK / "local-models.png"))
    br.close()
g = call("/api/einstellungen/lokal"); assert g["haltezeit"] == 60 and g["kontext"] == 16384, g
call("/api/einstellungen/lokal", {"haltezeit": 30, "kontext": 8192})
try:
    call("/api/einstellungen/lokal", {"kontext": 5000}); print("FEHLER: unsinn angenommen")
except urllib.error.HTTPError as e:
    assert e.code == 400
print("localui ok", errors)
