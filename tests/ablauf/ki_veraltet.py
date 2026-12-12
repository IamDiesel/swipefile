"""Liegen gebliebene KI-Auftraege: Was laenger als zwei Stunden wartet (Rechner aus), rechnet die KI nicht still nach.
Es steht als "veraltet" in der Schlange; du holst es nach oder verwirfst es. Nach einer Woche gilt es als verworfen."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("ki_veraltet")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api, api_schlange
from brainmanager.core import aufgaben, einstellungen, kischlange
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
api_schlange._ki_kick = lambda: None
c = TestClient(api.app); ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
with connect() as conn:
    aufgaben.ensure_schema(conn)
    conn.execute("DELETE FROM ki_auftrag WHERE auftrag->>'text' LIKE 'Veraltettest%%'"); conn.commit()
    old = kischlange.add(conn, None, "chat", {"text": "Veraltettest alt", "nutzer": "test"})["id"]
    new = kischlange.add(conn, None, "chat", {"text": "Veraltettest neu", "nutzer": "test"})["id"]
    week = kischlange.add(conn, None, "chat", {"text": "Veraltettest Woche", "nutzer": "test"})["id"]
    conn.execute("UPDATE ki_auftrag SET angelegt = now() - interval '41 hours' WHERE id = %s", (old,))
    conn.execute("UPDATE ki_auftrag SET angelegt = now() - interval '8 days' WHERE id = %s", (week,)); conn.commit()
    conn.execute("UPDATE ki_auftrag SET status = 'fertig', beendet = now() WHERE status IN ('wartet', 'laeuft') AND id NOT IN (%s, %s, %s)", (old, new, week)); conn.commit()
    job = kischlange.take(conn)
check(job and job["id"] == new, f"die alte frage wird nicht genommen: {job and job['id']}")
d = c.get("/api/ki/auftraege").json()
check([j["id"] for j in d["veraltet"]] == [old, week] and d["veraltet"][0]["art"] == "chat", d["veraltet"])
check(any(g["id"] == old and g["status"] == "veraltet" for g in d["gespraech"]), "das gespraech zeigt sie zum nachholen")
check(c.post(f"/api/ki/auftraege/{old}/nachholen").json()["status"] == "wartet", "nachholen")
with connect() as conn:
    check(kischlange.take(conn)["id"] == old, "nachgeholt: sie laeuft")
    kischlange.recover(conn)   # nach einem Start: Eine Woche alte gilt als verworfen
    status = dict(conn.execute("SELECT id, status FROM ki_auftrag WHERE id = ANY(%s)", ([old, new, week],)).fetchall())
check(status[week] == "abgebrochen", status)
check(c.post(f"/api/ki/auftraege/{week}/nachholen").status_code == 404, "verworfenes laesst sich nicht nachholen")
with connect() as conn:
    conn.execute("DELETE FROM ki_auftrag WHERE auftrag->>'text' LIKE 'Veraltettest%%'"); conn.commit()
# alte Einstellung ohne Wirkung verschwindet beim Start
einstellungen.put("ki.lesemodell", "llamacpp:bonsai"); einstellungen.put("ki.kurzfassungen", "nachts")
check(einstellungen.drop_obsolete() == ["ki.lesemodell"] and "ki.lesemodell" not in einstellungen._read() and einstellungen.get_text("ki.kurzfassungen") == "nachts", "drop_obsolete")
print("veraltet ok", ok)
