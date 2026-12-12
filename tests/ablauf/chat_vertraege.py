"""Das Gespraech kennt alle laufenden Vertraege. Frueher standen sie am Ende des Stands und fielen weg, sobald
die Ablage-Uebersicht davor lang genug war: Das Modell meinte dann, es habe keinen Zugriff auf Vertraege."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("chatvertraege")
umgebung.datenbank()
from brainmanager import api
from brainmanager.core import einstellungen, vertraege, vorgaenge
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
C = api.api_chat
CAT = {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}},
                   {"id": "claude:haiku", "name": "Haiku", "ort": "online", "modell": "haiku", "hinweis": "", "faehigkeiten": {"bilder": 0, "bilder_art": "text", "aufwand": [], "stand": True}}], "standard": "ollama:klein"}
C._chat_models = lambda: CAT
seen = {}
def fake_chat(converse, history, text, picture_text, today, context, images, knowledge, archive, calc, referenced, named, opened="", **more):
    seen.update(context=context)
    return {"antwort": "ok", "vertraege": [], "aufgaben": [], "merken": [], "ordnen": [], "splitwise": [], "zahlungen": []}
C.auftrag.chat = fake_chat; C.auftrag.proposal_note = lambda out: ""
api.router._note = lambda *a, **k: None
def ask(text, model="ollama:klein", history=None, opened=""):
    C.chat(C.ChatBody(text=text, modell=model, verlauf=history or [], geoeffnet=opened), "test")
    return seen["context"]
def contract_lines(context): return [line for line in context.split("\n") if line.startswith("- Vertrag vertrag:")]

with connect() as conn:
    vertraege.ensure_schema(conn); vorgaenge.ensure_schema(conn)
    conn.execute("DELETE FROM vertrag WHERE name LIKE 'Chatliste%'"); conn.execute("DELETE FROM vorgang WHERE name LIKE 'Chatliste%'")
    ids = []
    for n in range(26):   # mehr als die frueheren 20
        kind = "versicherung" if n < 8 else "abo" if n < 16 else "mitgliedschaft" if n < 20 else "vertrag"
        ids.append(vertraege.save(conn, {"name": f"Chatliste {n:02d} Tarif", "anbieter": f"Anbieter {n:02d} AG", "art": kind, "betrag_eur": 10 + n, "turnus": "monatlich",
                                         "laufzeit_ende": None, "frist_wert": None, "frist_einheit": "monate", "verlaengerung_monate": None,
                                         "kundennummer": "", "kontakt": "", "konto": "", "notiz": "", "richtung": "ausgabe"}, status="aktiv"))
    for contract_id in ids[:3]:
        conn.execute("UPDATE vertrag SET sparte = 'rente', guthaben_eur = 12345.67, guthaben_stand = '2026-01-01', guthaben_art = 'Rückkaufswert' WHERE id = %s", (contract_id,))
    conn.execute("UPDATE vertrag SET status = 'beendet' WHERE id = %s", (ids[25],))
    for n in range(30):   # eine lange Ablage-Uebersicht: genau die schob die Vertraege frueher aus dem Stand
        conn.execute("INSERT INTO vorgang (schluessel, name) VALUES (%s, %s)", (f"chatliste-{n}", f"Chatliste Vorgang {n:02d} mit einem langen Namen, der Platz braucht und noch mehr Platz braucht"))
    conn.commit()
running = ids[:25]

# 1. Frage nach Vertraegen: alle laufenden stehen da, ausfuehrlich, vor der Ablage, und nichts ist abgeschnitten
context = ask("Liste mir bitte alle Rentenversicherungen auf")
lines = contract_lines(context)
mine = [line for line in lines if "Chatliste" in line]
check(len(mine) == 25 and all(f"vertrag:{i}:" in context for i in running), f"alle 25 laufenden: {len(mine)}")
check(f"vertrag:{ids[25]}:" not in context, "der beendete fehlt")
check(f"Versicherungen und Mitgliedschaften: {len(lines)}. Das sind alle" in context, "die Zahl steht dabei")
pension = [line for line in mine if "Rentenversicherung" in line]
check(len(pension) == 3 and all("(Versicherung, Rentenversicherung)" in line and "Rückkaufswert 12345.67 EUR, Stand 2026-01-01" in line for line in pension), f"rente {pension}")
check(all("Anbieter " in line and "EUR monatlich" in line for line in mine), "ausfuehrlich: mit Anbieter und Beitrag")
check(context.index("- Vertrag vertrag:") < context.index("- Vorhandene Vorgaenge"), "vertraege stehen vor der ablage")
check(len(context) <= 4500 and not context.endswith("…") and all(line.startswith(("- ", "  - ")) for line in context.split("\n")), f"passt ganz hinein: {len(context)}")
where = [n for n, line in enumerate(mine) if "(Versicherung" in line]
check(len(where) == 8 and where == list(range(where[0], where[0] + 8)), f"nach Art sortiert: die Versicherungen stehen beisammen {where}")

# 2. Andere Frage: Die Vertraege stehen trotzdem alle da, nur knapper
context = ask("Was steht diese Woche an?")
mine = [line for line in contract_lines(context) if "Chatliste" in line]
check(len(mine) == 25 and not any("Anbieter " in line or "Rückkaufswert" in line for line in mine), "knapp: ohne Anbieter und Guthaben")
check(sum("Rentenversicherung" in line for line in mine) == 3 and "Nach Absender" not in context, "die Art bleibt; die Ablage steht knapp da")

# 3. "Ja, zeig sie mir": Das Thema von eben gilt weiter
context = ask("Ja, zeig sie mir genauer", history=[{"rolle": "du", "text": "Welche Versicherungen habe ich?"}, {"rolle": "ki", "text": "Mehrere."}])
check(all("Anbieter " in line for line in contract_lines(context) if "Chatliste" in line), "nachfrage bleibt ausfuehrlich")

# 3b. Ein Eintrag ist offen: weniger Platz. Dann stehen die Vertraege knapp da, aber immer noch alle
context = ask("Welche Versicherungen habe ich?", opened=f"vertrag:{ids[0]}")
mine = [line for line in contract_lines(context) if "Chatliste" in line]
check(len(mine) == 25 and len(context) <= 3000, f"mit offenem eintrag: weniger Platz, trotzdem alle ({len(mine)}, {len(context)})")
from datetime import date
with connect() as conn:   # noch enger: Die ausfuehrlichen Zeilen passen nicht, also die knappen, aber alle
    tight = C._chat_context(conn, date.today(), False, "Welche Versicherungen habe ich?", room=2100)
mine = [line for line in contract_lines(tight) if "Chatliste" in line]
check(len(mine) == 25 and len(tight) <= 2100 and not any("Anbieter " in line for line in mine), f"eng: alle, knapp ({len(mine)}, {len(tight)})")

# 4. Online-Modell: nur mit Freigabe, und dann ohne Sparte und Guthaben (das bekommt Claude auch ueber MCP nicht)
einstellungen.put("claude.gesperrt", False); einstellungen.put("cloud.vertraege", False)
check(contract_lines(ask("Welche Versicherungen habe ich?", "claude:haiku")) == [], "online ohne freigabe: keine vertraege")
einstellungen.put("cloud.vertraege", True)
context = ask("Welche Versicherungen habe ich?", "claude:haiku")
mine = [line for line in contract_lines(context) if "Chatliste" in line]
check(len(mine) == 25 and "Rentenversicherung" not in context and "12345" not in context and "Rückkaufswert" not in context, "online: ohne sparte und guthaben")
einstellungen.put("cloud.vertraege", False)

with connect() as conn:
    conn.execute("DELETE FROM vertrag WHERE name LIKE 'Chatliste%'"); conn.execute("DELETE FROM vorgang WHERE name LIKE 'Chatliste%'"); conn.commit()
print("chatvertraege ok", ok)
