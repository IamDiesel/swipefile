import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
# Nachgebautes Splitwise fuer den Test: merkt sich angelegte Ausgaben
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
STATE = {"expenses": [{"id": 900, "cost": "45.0", "description": "Klarna Rate", "date": "2026-11-28T12:00:00Z", "currency_code": "EUR"}], "next": 1000, "fail": False}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, data):
        body = json.dumps(data).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query); name = u.path.rsplit("/", 1)[-1]
        if self.headers.get("Authorization") != "Bearer geheim": return self._send(401, {})
        if name == "get_current_user": return self._send(200, {"user": {"id": 7, "first_name": "Daniel"}})
        if name == "get_groups": return self._send(200, {"groups": [{"id": 0, "name": "Nicht in Gruppe", "members": []}, {"id": 55, "name": "Haushaltskasse", "members": [{"id": 7, "first_name": "Daniel"}, {"id": 9, "first_name": "Anne"}]}]})
        if u.path.endswith("get_group/55"): return self._send(200, {"group": {"id": 55, "name": "Haushaltskasse", "members": [{"id": 9, "first_name": "Anne"}, {"id": 7, "first_name": "Daniel"}]}})
        if "get_group/" in u.path: return self._send(404, {})
        if name == "get_friends": return self._send(200, {"friends": [{"id": 9, "first_name": "Anne"}, {"id": 4, "first_name": "Tom"}]})
        if name == "get_expenses":
            a, b = q["dated_after"][0], q["dated_before"][0]
            g = q.get("group_id", [None])[0]
            return self._send(200, {"expenses": [e for e in STATE["expenses"] if a <= e["date"][:10] < b and (g is None or str(e.get("group_id", 55)) == g)][int(q.get("offset", ["0"])[0]):]})
        if name == "_state": return self._send(200, STATE)
        self._send(404, {})
    def do_POST(self):
        name = urlparse(self.path).path.rsplit("/", 1)[-1]
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if name == "_fail": STATE["fail"] = data.get("an", True); return self._send(200, {})
        if name == "_reset": STATE["expenses"] = data.get("expenses", []); STATE["next"] = 1000; return self._send(200, {})
        if self.headers.get("Authorization") != "Bearer geheim": return self._send(401, {})
        if name == "create_expense":
            if STATE["fail"]: return self._send(200, {"expenses": [], "errors": {"base": ["Ungültige Aufteilung"]}})
            STATE["next"] += 1; e = {"id": STATE["next"], **data}; STATE["expenses"].append(e)
            return self._send(200, {"expenses": [e], "errors": {}})
        self._send(404, {})
ThreadingHTTPServer(("127.0.0.1", umgebung.SPLITWISE_PORT), H).serve_forever()
