import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("notizen")
umgebung.datenbank()
import os, json
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core import adressen, einstellungen, policy
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
N = api.api_notizen
t = c.post("/api/vorgaenge", json={"name": "Pruefvorgang Notizen", "kategorie": "Sonstiges"})
tid = t.json().get("id") or next(v["id"] for v in c.get("/api/vorgaenge").json()["vorgaenge"] if v["name"] == "Pruefvorgang Notizen")
with connect() as conn:
    task = umgebung.aufgabe(conn)
    other = conn.execute("INSERT INTO vorgang (schluessel, name) VALUES ('pruef-zwei-' || gen_random_uuid(), 'Zweiter Pruefvorgang') RETURNING id").fetchone()[0]; conn.commit()
    canon = api.api_artefakte._canonical(conn, "aufgabe", task)
# anlegen mit Adresse im Text
r = c.post(f"/api/vorgaenge/{tid}/eintrag", json={"art": "notiz", "titel": "Telefonat Handwerker", "text": f"Rückruf zugesagt, siehe aufgabe:{task} und brief:999999999. Angebot über 1.200 EUR Dachrinne."})
check(r.status_code == 200 and r.json()["adresse"].startswith("notiz:") and r.json()["verweise"] == 1 and r.json()["unbekannt"] == ["brief:999999999"], f"anlegen {r.text}")
nid = r.json()["id"]; addr = f"notiz:{nid}"
g = c.get(f"/api/notizen/{nid}").json()
check(g["titel"] == "Telefonat Handwerker" and g["vorgang_id"] == tid and [v["adresse"] for v in g["verweise"]] == [canon] and g["verweise"][0]["aus_text"], f"lesen {g}")
# Rueckrichtung: am genannten Eintrag steht die Notiz
back = c.get(f"/api/adressen/{canon}").json()
check(any(d["adresse"] == addr and d["art_name"] == "Notiz" for d in back["dazu"]), f"rueckrichtung {back['dazu']}")
# die Adresse der Notiz selbst
a = c.get(f"/api/adressen/{addr}").json()
check(a["art"] == "notiz" and a["vorgang"] == f"vorgang:{tid}" and "Dachrinne" in a["auszug"] and any(h["adresse"] == canon for h in a["haengt_an"]), f"adresse {a}")
# Zeitleiste traegt die Adresse
tl = c.get(f"/api/vorgaenge/{tid}").json()
check(any(e["adresse"] == addr and e["quelle"] == "notiz" for e in tl["eintraege"]), "zeitleiste")
# aendern: Adresse aus dem Text nehmen -> Verweis weg; von Hand gesetzte bleiben
h = c.post("/api/verknuepfungen", json={"von": addr, "zu": f"vorgang:{other}"})
check(h.status_code == 200 and h.json()["weg"] == "verknuepfung", f"von hand an zweiten vorgang {h.text}")
check(c.post("/api/verknuepfungen", json={"von": addr, "zu": f"vorgang:{tid}"}).status_code == 400, "nicht an den eigenen vorgang")
u = c.post(f"/api/notizen/{nid}", json={"titel": "Telefonat Dachdecker", "text": "## Stand\n- Angebot liegt vor\n- **Rückruf** am Montag", "datum": "2026-12-01"})
check(u.status_code == 200 and u.json()["titel"] == "Telefonat Dachdecker" and u.json()["datum"] == "2026-12-01" and [v["adresse"] for v in u.json()["verweise"]] == [f"vorgang:{other}"], f"aendern {u.text}")
check(not any(d["adresse"] == addr for d in c.get(f"/api/adressen/{canon}").json()["dazu"]), "rueckrichtung ist wieder weg")
check(any(e["adresse"] == addr for e in c.get(f"/api/vorgaenge/{other}").json()["eintraege"]), "steht im zweiten vorgang als verweis")
check(c.post(f"/api/notizen/{nid}", json={"titel": "", "text": ""}).status_code == 400 and c.get("/api/notizen/99999999").status_code == 404, "leer und unbekannt")
# Suche: die Notiz steht als eigene Gruppe da, mit Vorgang und einem Stueck Text um das Suchwort
hit = [x for x in c.get("/api/suche", params={"q": "Rückruf Montag"}).json()["notizen"] if x["id"] == nid]
check(len(hit) == 1 and hit[0]["adresse"] == addr and hit[0]["vorgang_id"] == tid and hit[0]["vorgang"] == "Pruefvorgang Notizen" and "Rückruf" in hit[0]["auszug"], f"suche {hit}")
check(not [x for x in c.get("/api/suche", params={"q": "Dachdecker Zebra"}).json()["notizen"] if x["id"] == nid], "suche: jedes wort muss vorkommen")
check(api._excerpt("a " * 300 + "Ziel erreicht " + "b " * 300, ["ziel"]).startswith("… ") and "Ziel erreicht" in api._excerpt("a " * 300 + "Ziel erreicht " + "b " * 300, ["ziel"]), "auszug um das suchwort")
# Graph: die Notiz haengt an ihrem Vorgang und an dem, was von Hand zugeordnet ist; als Mitte zeigt sie beides
around = c.get("/api/graph", params={"mitte": f"vorgang:{tid}"}).json()
node = [n for n in around["knoten"] if n["id"] == addr]
check(len(node) == 1 and node[0]["art"] == "notiz" and node[0]["titel"] == "Telefonat Dachdecker" and node[0]["adresse"] == addr, f"graph am vorgang {node}")
mine = c.get("/api/graph", params={"mitte": addr}).json()
check({f"vorgang:{tid}", f"vorgang:{other}"} <= {n["id"] for n in mine["knoten"]} and len(mine["kanten"]) >= 2, f"graph um die notiz {mine['kanten']}")
check(c.get("/api/graph", params={"mitte": addr, "tage": 1}).status_code == 200, "als mitte auch ausserhalb des zeitraums")
check(not [n for n in c.get("/api/graph", params={"mitte": f"vorgang:{tid}", "arten": "brief,mail"}).json()["knoten"] if n["art"] == "notiz"], "graph: notizen abwaehlbar")
# kommentieren geht wie bei jedem Artefakt
check(c.post(f"/api/adressen/{addr}/kommentare", json={"text": "nachfragen"}).status_code == 200, "kommentar")
# Gespraech: Bereich, Stand, Notizen fuer lokal und online
with connect() as conn:
    block = N.chat_thread(conn, tid, False); cloud = N.chat_thread(conn, tid, True)
    check("Pruefvorgang Notizen" in block and addr in block and "Rückruf" in block, f"stand lokal {block}")
    check("nicht freigegeben" in cloud and "Rückruf" not in cloud, f"stand online ohne freigabe {cloud}")
    check(N.chat_notes(conn, "Was hat der Dachdecker zum Angebot gesagt?", False).count(addr) == 1, "normale frage findet die notiz")
    check(N.chat_notes(conn, "Was hat der Dachdecker gesagt?", True) == "" and N.cloud_note(conn, nid) == "", "online ohne freigabe nichts")
    check(N.chat_notes(conn, "Dachdecker Angebot", False, skip_thread=tid) == "", "im vorgangsgespraech nicht doppelt")
    check(addr in adressen.detail(conn, f"vorgang:{tid}") and "Rückruf" in adressen.detail(conn, addr), "detail")
    einstellungen.set_value(policy.NOTES, True) if hasattr(einstellungen, "set_value") else None
check(N.thread_scope(f"vorgang:{tid}") == tid and N.thread_scope("steuer:2026") is None and N.thread_scope("vorgang:x") is None, "bereich")
# Gespraeche, die bleiben
check(c.get(f"/api/vorgaenge/{tid}/gespraeche").json() == {"gespraeche": []}, "noch keine")
talk = c.post(f"/api/vorgaenge/{tid}/gespraeche", json={}).json()
check(talk["vorgang_id"] == tid and talk["nachrichten"] == [] and c.get(f"/api/vorgaenge/{tid}/gespraeche").json()["gespraeche"] == [], f"leeres zaehlt nicht {talk}")
B = api.api_chat.ChatBody(text="Was ist der Stand beim Dach?", bereich=f"vorgang:{tid}", gespraech=talk["id"])
check(N.keep_turn(B, {"antwort": "Das Angebot liegt vor."}, {"name": "qwen3.5:4b", "ort": "lokal"}) is True, "aufbewahrt")
check(N.keep_turn(api.api_chat.ChatBody(text="x", bereich=f"vorgang:{other}", gespraech=talk["id"]), {"antwort": "y"}, {"name": "m", "ort": "lokal"}) is False, "falscher vorgang: nicht aufbewahrt")
check(N.keep_turn(api.api_chat.ChatBody(text="x", bereich=f"vorgang:{tid}", gespraech=99999999), {"antwort": "y"}, {"name": "m", "ort": "lokal"}) is False, "geloeschtes gespraech")
lst = c.get(f"/api/vorgaenge/{tid}/gespraeche").json()["gespraeche"]
check(len(lst) == 1 and lst[0]["titel"] == "Was ist der Stand beim Dach?" and lst[0]["nachrichten"] == 2 and lst[0]["modell"] == "qwen3.5:4b", f"liste {lst}")
full = c.get(f"/api/gespraeche/{talk['id']}").json()
check([m["rolle"] for m in full["nachrichten"]] == ["du", "ki"] and full["nachrichten"][1]["text"] == "Das Angebot liegt vor.", f"wortlaut {full}")
check(c.post(f"/api/gespraeche/{talk['id']}", json={"titel": "Dach"}).status_code == 200 and c.get(f"/api/gespraeche/{talk['id']}").json()["titel"] == "Dach", "umbenennen")
check(c.post(f"/api/gespraeche/{talk['id']}", json={"titel": " "}).status_code == 400, "leerer name")
# die Schlange reicht Bereich und Gespraech durch
seen = {}
real = api.api_chat.chat
api.api_chat.chat = lambda body, user: seen.update(bereich=body.bereich, gespraech=body.gespraech, geoeffnet=body.geoeffnet) or {"antwort": "ok"}
api.api_schlange._ki_chat({"auftrag": {"text": "Hallo", "bereich": f"vorgang:{tid}", "gespraech": talk["id"], "geoeffnet": addr, "verlauf": [], "offen": []}})
api.api_chat.chat = real
check(seen == {"bereich": f"vorgang:{tid}", "gespraech": talk["id"], "geoeffnet": addr}, f"schlange {seen}")
# loeschen: Gespraech, Notiz (mit Verweisen und Kommentar), Vorgang nimmt den Rest mit
check(c.delete(f"/api/gespraeche/{talk['id']}").status_code == 200 and c.get(f"/api/gespraeche/{talk['id']}").status_code == 404, "gespraech loeschen")
t2 = c.post(f"/api/vorgaenge/{tid}/gespraeche", json={"titel": "bleibt bis zum Vorgang"}).json()
check(c.delete(f"/api/vorgaenge/eintrag/{nid}").status_code == 200, "notiz loeschen")
with connect() as conn:
    check(conn.execute("SELECT count(*) FROM verknuepfung WHERE von = %s OR zu = %s", (addr, addr)).fetchone()[0] == 0 and conn.execute("SELECT count(*) FROM kommentar WHERE adresse = %s", (addr,)).fetchone()[0] == 0, "verweise und kommentare weg")
check(c.get(f"/api/adressen/{addr}").status_code == 404, "adresse gibt es nicht mehr")
for x in (tid, other): c.delete(f"/api/vorgaenge/{x}")
check(c.get(f"/api/gespraeche/{t2['id']}").status_code == 404, "mit dem vorgang gehen seine gespraeche")
print("notizflow ok", ok)
