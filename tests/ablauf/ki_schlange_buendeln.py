import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("ki_schlange_buendeln", db="brainmanager_schlange_test")
umgebung.datenbank(neu=True)
import os, json
from brainmanager.core.db import connect
from brainmanager.core import kischlange, aufgaben
with connect() as conn:
    aufgaben.ensure_schema(conn, force=True)
    keep = conn.execute("SELECT count(*) FROM ki_auftrag WHERE status = 'wartet'").fetchone()[0]
    assert keep == 0, "Warteschlange nicht leer"
    task = umgebung.aufgabe(conn)
    ids = []
    for model, task_id, key in (("ollama:q", None, "a"), ("llamacpp:b", task, "b"), ("ollama:q", task, "c"), ("ollama:q", None, "d"), ("llamacpp:b", None, "e")):
        ids.append(conn.execute("INSERT INTO ki_auftrag (aufgabe_id, art, auftrag, kennung) VALUES (%s, 'chat', %s, %s) RETURNING id",
                                (task_id, json.dumps({"modell": model}), "t-" + key)).fetchone()[0])
    conn.commit()
    order, last = [], None
    while True:
        job = kischlange.take(conn, last)
        if not job: break
        last = job["auftrag"]["modell"]; order.append(ids.index(job["id"]))
    conn.execute("DELETE FROM ki_auftrag WHERE id = ANY(%s)", (ids,)); conn.commit()
# 0 (q) -> 3 (q; 2 wartet hinter 1, gleiche Karte) -> 1 (b) -> 4 (b) -> 2 (q)
print("reihenfolge", order); assert order == [0, 3, 1, 4, 2], order
print("queue ok")
