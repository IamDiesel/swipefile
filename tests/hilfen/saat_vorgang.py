import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("saat_vorgang")
import os, json
from brainmanager.core.db import connect
from brainmanager.core import gespraeche, vorgaenge
with connect() as conn:
    gespraeche.ensure_schema(conn)
    conn.execute("DELETE FROM vorgang WHERE name LIKE 'UI-Vorgang%'"); conn.commit()
    tid = vorgaenge.find_or_create(conn, "UI-Vorgang Dach")
    talk = gespraeche.create(conn, tid)
    gespraeche.add_turn(conn, talk["id"], "Was ist der Stand beim Dach?", "Das Angebot liegt vor, der Rückruf steht aus.", "qwen3.5:4b", "lokal")
    task = umgebung.aufgabe(conn)
print(json.dumps({"tid": tid, "talk": talk["id"], "task": task}))
