"""Rundgang: Jede Abfrage ohne Platzhalter in der Adresse wird einmal gestellt, dazu jede mit Platzhalter mit einer
Nummer, die es nicht gibt. Erlaubt ist jede Antwort ausser einem Serverfehler (5xx): Der zeigt einen Fehler im Code,
etwa einen Namen, den es nach einem Umbau nicht mehr gibt. Abgelehnt, nicht gefunden oder nicht eingerichtet ist in
der leeren Testumgebung in Ordnung."""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("rundgang")
umgebung.datenbank()
from fastapi.testclient import TestClient
from brainmanager import api

api.app.dependency_overrides[api.login] = lambda: "test"
client = TestClient(api.app, raise_server_exceptions=False)
bad, asked = [], 0
for route in api.app.routes:
    if "GET" not in getattr(route, "methods", ()):
        continue
    path = re.sub(r"\{[^}:]+:path\}", "gibt/es/nicht", route.path)
    path = re.sub(r"\{(jahr|year)\}", "2026", path); path = re.sub(r"\{[^}]+\}", "987654321", path)
    code = client.get(path).status_code; asked += 1
    if code >= 500 and code not in (502, 503):   # 502, 503: ein Dienst (KI, Paperless, Splitwise) ist in der Testumgebung nicht erreichbar
        bad.append(f"{path} -> {code}")
if bad:
    print("FEHLER:", bad); sys.exit(1)
print("rundgang ok", asked)
