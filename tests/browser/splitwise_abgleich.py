import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import os
from tests.hilfen import umgebung
umgebung.einrichten("dienst", frisch=False)
import json, sys, subprocess, urllib.request, urllib.error
class R:
    def __init__(self, code, text): self.status_code, self.text = code, text
    def json(self): return json.loads(self.text)
class C:
    def _do(self, method, path, body=None):
        req = urllib.request.Request(umgebung.URL + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r: return R(r.status, r.read().decode())
        except urllib.error.HTTPError as e: return R(e.code, e.read().decode())
    def get(self, path): return self._do("GET", path)
    def post(self, path, json=None): return self._do("POST", path, json if json is not None else {})
from playwright.sync_api import sync_playwright
subprocess.run([sys.executable, str(umgebung.ROOT / "tests/hilfen/saat_zahlungen.py")], check=True, capture_output=True)
c = C(); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
e0 = json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])); e0["splitwise.uebertragen"] = False; json.dump(e0, open(os.environ["BM_EINSTELLUNGEN_DATEI"], "w"))
k = c.get("/api/splitwise").json()
first = k["offen"][0]
c.post(f"/api/splitwise/{first['id']}/entscheidung", json={"aktion": "teilen", "trotzdem": True})
for card in c.get("/api/splitwise").json()["offen"]:
    c.post(f"/api/splitwise/{card['id']}/entscheidung", json={"aktion": "nicht"})
k = c.get("/api/splitwise").json(); check(not k["offen"] and k["vorgemerkt"], "alles entschieden, eine vorgemerkt")
r = c.post("/api/splitwise/abgleichen", json={}); check(r.status_code == 200 and r.json()["offen"] == 0, f"abgleich ohne offene {r.status_code} {r.text}")
with sync_playwright() as p:
    br = p.chromium.launch(); page = br.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark"); errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(umgebung.URL); page.wait_for_timeout(700)
    page.click("#tab-more"); page.click("#list >> text=Splitwise"); page.wait_for_selector("text=Zum Teilen vorgemerkt")
    page.click("text=Jetzt mit Splitwise abgleichen"); page.wait_for_timeout(700)
    check("nichts abzugleichen" in page.inner_text("#toast"), "toast " + page.inner_text("#toast"))
    note = page.inner_text("#list")
    check("Zum Übertragen fehlt nur noch der Schalter" in note, "hinweis")
    page.click("#list >> text=Schalter einschalten"); page.wait_for_timeout(1200)
    row = page.locator('[data-key="splitwise.uebertragen"]')
    check(row.count() == 1 and "focus-row" in row.get_attribute("class") and row.is_visible(), "schalter gezeigt")
    page.screenshot(path=str(umgebung.WORK / "fix-schalter.png"))
    row.locator("input").check(); page.wait_for_timeout(900)
    check(json.load(open(os.environ["BM_EINSTELLUNGEN_DATEI"])).get("splitwise.uebertragen") is True, "eingeschaltet")
    page.click("#tab-more"); page.click("#list >> text=Splitwise"); page.wait_for_selector("text=Zum Teilen vorgemerkt")
    check(page.locator("text=Karte jetzt übertragen").count() == 1, "knopf da")
    page.click("text=Karte jetzt übertragen"); page.wait_for_timeout(1200)
    check("in Splitwise angelegt" in page.inner_text("#toast"), "uebertragen " + page.inner_text("#toast"))
    br.close()
check(not errors, f"js {errors}")
print("fix ok", ok)
