"""Jeder Endpunkt ist unter seiner eigenen Adresse erreichbar. Die Schnittstelle besteht aus mehreren Dateien (api.py und
api_*.py), deren Endpunkte in fester Reihenfolge angemeldet werden. Steht ein allgemeiner Pfad (/api/x/{id}) vor einem
festen (/api/x/liste), faengt er dessen Anfragen ab: Das faellt sonst erst auf, wenn jemand die Seite benutzt."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("routen")
from starlette.routing import Match
from brainmanager import api

routes = [r for r in api.app.routes if hasattr(r, "methods")]
shadowed = []
for route in routes:
    path = re.sub(r"\{[^}:]+:path\}", "zz9/zz9", route.path); path = re.sub(r"\{[^}:]+:int\}", "987654", path); path = re.sub(r"\{[^}]+\}", "zz9", path)
    for method in sorted(route.methods - {"HEAD"}):
        scope = {"type": "http", "path": path, "method": method, "root_path": ""}
        first = next((r for r in routes if r.matches(scope)[0] == Match.FULL), None)
        if first is not route:
            shadowed.append(f"{method} {route.path} wird abgefangen von {first.path if first else 'niemandem'}")
names = [(r.path, tuple(sorted(r.methods))) for r in routes]
double = sorted({f"{p} {m}" for p, m in names if names.count((p, m)) > 1})
if shadowed or double:
    print("FEHLER:", shadowed[:10], double[:10]); sys.exit(1)
print("routen ok", len(routes))
