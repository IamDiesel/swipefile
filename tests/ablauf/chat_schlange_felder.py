"""Eine Chatnachricht geht durch die Warteschlange, ohne dass unterwegs etwas verloren geht: Sammelkorb (bezug),
Zusammenfassung des frueheren Gespraechs (kurz) und Zitate. Bis 8.12.2026 fiel der Sammelkorb beim Einreihen weg."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("chatfelder")
umgebung.datenbank()
from brainmanager import api, api_chat, api_schlange
from brainmanager.core import kischlange
from brainmanager.core.db import connect
api._prepare_all = lambda: None; api._mail_due = lambda: False
api_schlange._ki_kick = lambda: None   # kein Arbeiter: der Test holt den Auftrag selbst ab
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1
api_chat._chat_models = lambda: {"modelle": [{"id": "ollama:klein", "name": "klein", "ort": "lokal", "modell": "klein", "hinweis": "",
                                              "faehigkeiten": {"bilder": 0, "bilder_art": "", "aufwand": [], "stand": True}}], "standard": "ollama:klein"}
with connect() as conn:   # Reste frueherer Laeufe
    kischlange_table = conn.execute("SELECT to_regclass('ki_auftrag') IS NOT NULL").fetchone()[0]
    if kischlange_table:
        conn.execute("DELETE FROM ki_auftrag WHERE art = 'chat' AND auftrag->>'text' = 'Vergleiche die beiden.'"); conn.commit()
body = api_chat.ChatJob(text="Vergleiche die beiden.", modell="ollama:klein", verlauf=[{"rolle": "du", "text": "Und bis wann?"}],
                        bezug=["brief:5", "vertrag:7"], kurz="Es ging um die WWK.", zitate=[{"rolle": "ki", "text": "Frist 31.12."}, {"rolle": "x", "text": " "}])
out = api_chat.chat_queue(body, "test")
with connect() as conn:
    job = kischlange.take(conn)
check(job and job["id"] == out["auftrag"], "auftrag liegt in der schlange")
check(job["auftrag"]["bezug"] == ["brief:5", "vertrag:7"] and job["auftrag"]["kurz"] == "Es ging um die WWK.", job["auftrag"])
check(job["auftrag"]["zitate"] == [{"rolle": "ki", "text": "Frist 31.12."}], f"leere zitate fallen weg: {job['auftrag']['zitate']}")
seen = {}
api_chat.chat = lambda chat_body, user: seen.setdefault("body", chat_body) and {"antwort": "ok"}
api_schlange._ki_chat(job)
b = seen["body"]
check(b.bezug == ["brief:5", "vertrag:7"] and b.kurz == "Es ging um die WWK." and b.zitate == [{"rolle": "ki", "text": "Frist 31.12."}], b)
check(b.verlauf == [{"rolle": "du", "text": "Und bis wann?"}], b.verlauf)
with connect() as conn:
    kischlange.finish(conn, job["id"], "fertig", "", {"antwort": "ok"})
    listed = [c for c in kischlange.open_chats(conn, "test") if c["id"] == job["id"]]
check(listed and listed[0]["kurz"] == "Es ging um die WWK.", "nach dem neuladen: die zusammenfassung kommt mit")
with connect() as conn:   # aufraeumen: sonst stellt die Seite in spaeteren Browsertests dieses Gespraech wieder her
    conn.execute("DELETE FROM ki_auftrag WHERE id = %s", (job["id"],)); conn.commit()
print("chatfelder ok", ok)
