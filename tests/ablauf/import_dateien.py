"""Dateien hochladen bis ins Archiv: uebergeben, eingelesen, ausgewertet; eine schon bekannte Datei wird als doppelt
erkannt. Paperless und die Auswertung durch die KI sind Attrappen im selben Prozess, alles andere ist die echte
Schnittstelle samt Hintergrundarbeiter."""
import hashlib, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.hilfen import umgebung
umgebung.einrichten("import_dateien", db="brainmanager_import_test")
umgebung.datenbank(neu=True)
from fastapi.testclient import TestClient
from brainmanager import api
from brainmanager.core.db import connect

api._prepare_all = lambda: None; api._mail_due = lambda: False; api.api_sicherung._backup_due = lambda: False
api.app.dependency_overrides[api.login] = lambda: "test"
ok = 0
def check(cond, label):
    global ok
    if not cond: print("FEHLER:", label); sys.exit(1)
    ok += 1


class Paperless:
    """Nimmt Dateien an wie Paperless: Jede bekommt eine Auftragsnummer; dieselben Bytes ein zweites Mal sind doppelt."""
    def __init__(self):
        self.tasks, self.docs, self.seen = {}, {}, {}
    def upload(self, name, data):
        digest = hashlib.sha256(data).hexdigest(); task = f"auftrag-{len(self.tasks) + 1}"
        if digest in self.seen:
            self.tasks[task] = {"stand": "fehler", "dokument": None, "doppelt": self.seen[digest], "meldung": "duplicate"}
        else:
            doc = 7000 + len(self.docs); self.docs[doc] = name; self.seen[digest] = doc
            self.tasks[task] = {"stand": "fertig", "dokument": doc, "doppelt": None, "meldung": ""}
        return task
    def task(self, task_id): return self.tasks.get(task_id)
    def documents(self): return []
    def names(self): return {name: doc for doc, name in self.docs.items()}
    def count(self): return len(self.docs)
    def delete(self, doc_id): self.docs.pop(doc_id, None)


paper, indexed = Paperless(), []
api.api_import._paperless = lambda: paper
api.api_import._index_one = lambda conn, doc_id, category: indexed.append((doc_id, category))   # statt Steckbrief und Suchindex
with connect() as conn:
    api._all_schemas(conn)   # was der Dienst beim Start tut
client = TestClient(api.app)

def wait_done(run_id, seconds=40):
    for _ in range(seconds * 4):
        run = client.get(f"/api/import/lauf/{run_id}").json()
        if run.get("status") in ("fertig", "abgebrochen"): return run
        time.sleep(0.25)
    return run

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
first = client.post("/api/import/dateien", files=[("dateien", ("rechnung.pdf", PDF + b"eins", "application/pdf")), ("dateien", ("brief.pdf", PDF + b"zwei", "application/pdf"))],
                    data={"karte": "nie", "kategorie": "Versicherung"})
check(first.status_code == 200 and len(first.json()["dateien"]) == 2, f"hochladen {first.status_code} {first.text[:200]}")
run = wait_done(first.json()["id"])
states = sorted(f["status"] for f in run["dateien"])
check(run["status"] == "fertig" and states == ["ausgewertet", "ausgewertet"], f"beide Dateien ausgewertet: {run['status']} {states} {[f.get('grund') for f in run['dateien']]}")
check(sorted(indexed) == [(7000, "Versicherung"), (7001, "Versicherung")] and paper.count() == 2, f"an Paperless uebergeben und ausgewertet: {indexed}")
check(all(f.get("paperless_id") in (7000, 7001) for f in run["dateien"]), "jede Datei kennt ihr Dokument im Archiv")
overview = client.get("/api/import").json()
check(any(r["id"] == first.json()["id"] and r["status"] == "fertig" for r in overview["laeufe"]), f"der Lauf steht in der Uebersicht: {[(r['id'], r['status']) for r in overview['laeufe']][:3]}")
# dieselbe Datei noch einmal: Paperless meldet sie als doppelt, nichts wird ein zweites Mal ausgewertet
again = client.post("/api/import/dateien", files=[("dateien", ("rechnung-kopie.pdf", PDF + b"eins", "application/pdf"))], data={"karte": "nie"})
check(again.status_code == 200, f"zweites hochladen {again.text[:200]}")
run2 = wait_done(again.json()["id"])
check([f["status"] for f in run2["dateien"]] == ["doppelt"] and len(indexed) == 2 and paper.count() == 2, f"doppelt erkannt: {[(f['status'], f.get('grund')) for f in run2['dateien']]}")
# falsche Eingaben
check(client.post("/api/import/dateien", files=[("dateien", ("x.pdf", PDF, "application/pdf"))], data={"karte": "manchmal"}).status_code == 400, "unbekannte Regel fuer Karten")
check(client.post("/api/import/dateien", data={"karte": "nie"}).status_code == 400, "ohne Datei")
check(client.get("/api/import/lauf/987654").status_code == 404, "unbekannter Lauf")
# der Scanlauf meldet ohne Scanner sauber, dass keiner da ist
scan = client.get("/api/scan")
check(scan.status_code == 200 and scan.json().get("scanner", {}).get("erreichbar") is False, f"scanlauf ohne scanner: {scan.status_code} {scan.text[:200]}")
with connect() as conn:
    check(conn.execute("SELECT count(*) FROM import_datei WHERE status = 'ausgewertet'").fetchone()[0] == 2, "zwei ausgewertete Dateien in der Datenbank")
print("import ok", ok)
