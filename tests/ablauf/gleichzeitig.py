"""Viele Anfragen gleichzeitig duerfen sich nicht in die Quere kommen. Frueher legte jede Anfrage ihre Tabellen selbst
an; zwei gleichzeitige konnten sich dabei gegenseitig blockieren, und die Seite meldete einen Serverfehler."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
import httpx

PATHS = ["/api/zahlungen", "/api/splitwise", "/api/vorgaenge", "/api/aufgaben?status=offen", "/api/heute", "/api/vertraege", "/api/splitwise/mails", "/api/stand"]
with httpx.Client(base_url=umgebung.URL, timeout=60) as client:
    with ThreadPoolExecutor(max_workers=24) as pool:
        codes = list(pool.map(lambda path: (path, client.get(path).status_code), PATHS * 15))
bad = sorted({f"{path} -> {code}" for path, code in codes if code >= 500})
if bad:
    print("FEHLER:", bad); sys.exit(1)
print("gleichzeitig ok", len(codes))
