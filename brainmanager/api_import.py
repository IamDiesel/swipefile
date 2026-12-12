"""Import und Scanlauf: Ordner uebernehmen, Dateien hochladen, vom Handy teilen; Stapel aus dem Einzug scannen, trennen und ins Archiv legen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_import.<name>.
"""

from __future__ import annotations

from datetime import date, datetime
import threading
import time

from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from . import api as kern
from .ai.base import ProviderUnavailable
from .core import absender, anhaenge, aufgaben, einstellungen, importdienst, scanlauf, umbau
from .core.db import connect
from .modules.briefe import indexer, splitter
from .modules.briefe.escl import EsclScanner, ScannerError
from .modules.briefe.paperless import PaperlessClient


_import_lock = threading.Lock()
_import_state = {"laeuft": False, "meldung": ""}


def _paperless() -> PaperlessClient:
    token = kern.settings.paperless_token or kern._session.get("paperless_token", "")
    if not token:
        raise HTTPException(409, "Dafür braucht BrainManager einen Zugang zu Paperless. "
                                 "Bitte die Seite neu laden und anmelden.")
    return PaperlessClient(kern.settings.paperless_url, token)


def _index_one(conn, doc_id: int, category: str | None) -> None:
    """Steckbrief und Suchindex fuer ein eingelesenes Dokument (immer mit der lokalen KI)."""
    if indexer.is_indexed(conn, doc_id):   # ein anderer Lauf war schneller
        return
    if not _import_state.get("schema"):   # nur einmal: der Befehl sperrt die Tabellen kurz exklusiv
        absender.ensure_schema(conn)
        _import_state["schema"] = True
    client = _paperless()
    try:
        indexer.index_document(conn, kern.router, client.document(doc_id), client=client, category=category,
                               task=kern._document_task(conn, doc_id))
    except ProviderUnavailable as exc:
        if "nicht erreichbar" in str(exc):
            raise importdienst.NotNow(str(exc)) from exc
        raise


def _import_worker() -> None:
    """Arbeitet alle Import-Laeufe ab. Es laeuft immer nur einer dieser Arbeiter."""
    if not _import_lock.acquire(blocking=False):
        return
    _import_state.update(laeuft=True, meldung="")
    try:
        while True:
            with kern.gpu.background(), connect() as conn:   # der Import laesst einem laufenden Gespraech den Vortritt
                importdienst.ensure_schema(conn)
                client = _paperless()
                state = importdienst.step(conn, client, importdienst.root(), _index_one,
                                          indexer.try_lock, indexer.unlock)
                # Ein nachtraeglich neu getrennter Scan: Sind seine neuen Dokumente angekommen, gehen die ersetzten.
                if not _import_state.get("umbau"):   # nur einmal je Programmlauf
                    umbau.ensure_schema(conn)
                    _import_state["umbau"] = True
                if umbau.settle(conn, client.delete) and state == "leer":
                    state = "wartet"
            if state == "leer":
                break
            if state == "arbeit" and not kern._prepare_state["laeuft"]:   # Karten fuer das schon Ausgewertete
                threading.Thread(target=kern._prepare_all, daemon=True).start()
            time.sleep(0.2 if state == "arbeit" else 4)
    except Exception as exc:  # der Hintergrundlauf darf die App nie mitreissen
        _import_state["meldung"] = getattr(exc, "detail", None) or str(exc)[:200]
    finally:
        _import_state["laeuft"] = False
        _import_lock.release()
    if not _import_state["meldung"]:   # Karten fuer das Neue vorbereiten
        threading.Thread(target=kern._prepare_all, daemon=True).start()


def _kick_import() -> None:
    if not _import_state["laeuft"]:
        threading.Thread(target=_import_worker, daemon=True).start()


def _import_errors(run):
    try:
        return run()
    except importdienst.ImportProblem as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


def _server_folder_ready() -> bool:
    """Ob auf dem Server ein Importordner eingebunden ist, in dem etwas liegt."""
    base = importdienst.root()
    try:
        return base is not None and any(not entry.name.startswith(".") for entry in base.iterdir())
    except OSError:
        return False


class ImportSource(BaseModel):
    pfad: str
    kategorie: str | None = None


class FolderImport(BaseModel):
    quellen: list[ImportSource]
    auslassen: list[str] = []
    karten: str = "ab"            # immer | ab | nie
    jahr: int | None = None


@kern.app.get("/api/import")
def import_overview(user: str = Depends(kern.login)) -> dict:
    """Stand aller Laeufe. Die Oberflaeche fragt das regelmaessig ab, solange etwas laeuft."""
    from .core import kategorien
    with connect() as conn:
        importdienst.ensure_schema(conn)
        aufgaben.ensure_schema(conn)
        runs = importdienst.overview(conn)
        work = importdienst.has_work(conn)
        indexed = conn.execute("SELECT count(*) FROM dokument").fetchone()[0]
        files_missing = anhaenge.missing_count(conn)
    if work:
        _kick_import()
    unindexed = None
    try:   # was in Paperless liegt, aber noch keinen Steckbrief hat (z. B. frisch gescannt)
        in_flight = sum(run["zahlen"].get("eingelesen", 0) for run in runs)
        unindexed = max(0, _paperless().count() - indexed - in_flight)
    except Exception:
        pass
    return {"laeufe": runs, "arbeitet": _import_state["laeuft"], "meldung": _import_state["meldung"],
            "postfaecher": kern._mail_backlog(),
            "mail_anhaenge": {"offen": files_missing, "an_paperless": einstellungen.get(anhaenge.TO_PAPERLESS, True),
                              **{key: kern._attach_state[key] for key in ("laeuft", "geholt", "anhaenge", "meldung")}},
            "ordner_bereit": _server_folder_ready(), "unausgewertet": unindexed,
            "kategorien": kategorien.all_names(), "jahr": date.today().year,
            "dateitypen": [suffix.lstrip(".") for suffix in importdienst.UPLOAD_SUFFIXES]}


@kern.app.get("/api/import/ordner")
def import_browse(pfad: str = "", user: str = Depends(kern.login)) -> dict:
    base = importdienst.root()
    if base is None:
        raise HTTPException(409, "Es ist kein Importordner eingebunden (BM_IMPORT_DIR in der .env).")
    return _import_errors(lambda: importdienst.browse(base, pfad))


@kern.app.post("/api/import/ordner")
def import_folder(body: FolderImport, user: str = Depends(kern.login)) -> dict:
    """Legt einen Ordner-Lauf an und prueft ihn. Kopiert wird erst nach der Bestaetigung."""
    base = importdienst.root()
    if base is None:
        raise HTTPException(409, "Es ist kein Importordner eingebunden (BM_IMPORT_DIR in der .env).")
    _paperless()
    with connect() as conn:
        importdienst.ensure_schema(conn)
        run_id = _import_errors(lambda: importdienst.start_scan(
            conn, base, [source.model_dump() for source in body.quellen], body.auslassen, body.karten, body.jahr))
    _kick_import()
    return {"id": run_id}


@kern.app.get("/api/import/lauf/{run_id}")
def import_run(run_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        importdienst.ensure_schema(conn)
        aufgaben.ensure_schema(conn)
        return _import_errors(lambda: importdienst.details(conn, run_id))


@kern.app.post("/api/import/lauf/{run_id}/start")
def import_confirm(run_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        importdienst.ensure_schema(conn)
        _import_errors(lambda: importdienst.confirm(conn, run_id))
    _kick_import()
    return {"ok": True}


@kern.app.post("/api/import/lauf/{run_id}/abbrechen")
def import_cancel(run_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        importdienst.ensure_schema(conn)
        return {"entfallen": _import_errors(lambda: importdienst.cancel(conn, run_id))}


@kern.app.post("/api/import/auswerten")
def import_catch_up(user: str = Depends(kern.login)) -> dict:
    """Wertet aus, was in Paperless liegt, aber noch keinen Steckbrief hat."""
    documents = _paperless().documents()
    with connect() as conn:
        importdienst.ensure_schema(conn)
        run_id = importdienst.add_unindexed(conn, documents)
    if run_id:
        _kick_import()
    return {"id": run_id}


def _take_files(kind: str, files: list[tuple[str, bytes]], cards: str, category: str | None, merge: bool) -> dict:
    """Uebergibt hochgeladene Dateien an Paperless. merge: mehrere Fotos werden ein Dokument."""
    if not files:
        raise HTTPException(400, "Keine Datei erhalten.")
    if sum(len(data) for _, data in files) > importdienst.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Zu viel auf einmal: höchstens 200 MB je Durchgang.")
    client = _paperless()
    images = [(name, data) for name, data in files if name.lower().endswith(importdienst.IMAGE_SUFFIXES)]
    if merge and len(images) > 1:
        pdf = _import_errors(lambda: importdienst.images_to_pdf([data for _, data in images]))
        name = f"Fotos {datetime.now():%Y-%m-%d %H%M%S}.pdf"
        files = [(name, pdf)] + [item for item in files if item not in images]
    title = files[0][0] if len(files) == 1 else f"{len(files)} Dateien"
    with connect() as conn:
        importdienst.ensure_schema(conn)
        run_id = importdienst.new_run(conn, kind, title, {"karte": cards, "kategorie": category})
        taken = [_import_errors(lambda: importdienst.add_upload(conn, client.upload, run_id, name, data,
                                                                cards=cards, category=category))
                 for name, data in files]
    _kick_import()
    return {"id": run_id, "dateien": taken}


def _take_folder_files(files: list[tuple[str, bytes]], fields: dict[str, str]) -> dict:
    """Eine Lieferung aus einem im Browser gewaehlten Ordner. Die erste legt den Lauf an, weitere
    haengen sich mit dessen Nummer an. Pfade und Kategorien stehen als Listen passend zu den
    Dateien in den Feldern pfade und kategorien."""
    import json
    if not files:
        raise HTTPException(400, "Keine Datei erhalten.")
    if sum(len(data) for _, data in files) > importdienst.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Zu viel auf einmal: höchstens 200 MB je Lieferung.")
    try:
        paths = json.loads(fields.get("pfade") or "[]")
        categories = json.loads(fields.get("kategorien") or "[]")
        year = int(fields["jahr"]) if fields.get("jahr") else None
        run_id = int(fields["lauf"]) if fields.get("lauf") else None
        expected = int(fields.get("erwartet") or 0)
    except ValueError as exc:
        raise HTTPException(400, "Die Angaben zur Lieferung sind nicht lesbar.") from exc
    if len(paths) != len(files):
        raise HTTPException(400, "Zu jeder Datei gehört ein Pfad.")
    cards = fields.get("karte") or "ab"
    _import_errors(lambda: importdienst.card_rule(cards, year))
    client = _paperless()
    with connect() as conn:
        importdienst.ensure_schema(conn)
        if run_id is None:
            run_id = importdienst.new_run(conn, "ordner", "Ordner " + (fields.get("titel") or "vom Gerät")[:120],
                                          {"karte": cards, "karten_ab": year, "erwartet": expected}, status="empfaengt")
        elif not conn.execute("SELECT 1 FROM import_lauf WHERE id = %s AND status = 'empfaengt'", (run_id,)).fetchone():
            raise HTTPException(409, "Dieser Lauf nimmt keine Dateien mehr an.")
        taken = []
        for index, (_, data) in enumerate(files):
            category = (categories[index] if index < len(categories) else None) or None
            name = importdienst.folder_name(str(paths[index]), data, category)
            taken.append(_import_errors(lambda: importdienst.add_upload(
                conn, client.upload, run_id, name, data, cards=cards, year=year, category=category, source=str(paths[index]))))
    _kick_import()
    return {"id": run_id, "dateien": taken}


class KnownBody(BaseModel):
    dateien: list[dict]


@kern.app.post("/api/import/bekannt")
def import_known(body: KnownBody, user: str = Depends(kern.login)) -> dict:
    """Welche Dateien einer Ordnerauswahl schon uebernommen sind (an Pfad und Groesse erkannt)."""
    with connect() as conn:
        importdienst.ensure_schema(conn)
        return {"bekannt": importdienst.known_sources(conn, body.dateien[:50000])}


@kern.app.post("/api/import/lauf/{run_id}/komplett")
def import_complete(run_id: int, user: str = Depends(kern.login)) -> dict:
    """Der Browser meldet: Alle Dateien dieses Laufs sind uebertragen."""
    with connect() as conn:
        importdienst.ensure_schema(conn)
        importdienst.complete(conn, run_id)
    _kick_import()
    return {"ok": True}


# ---- Scanlauf: Stapel aus dem Einzug scannen, trennen, ins Archiv ---------------------------

_scanner_seen = {"until": 0.0, "state": {"erreichbar": False, "papier": False}, "host": ""}


def _scanner(fresh: bool = False) -> EsclScanner | None:
    """Der Scanner im Heimnetz. Im Container loest sich der Geraetename meist nur mit .local auf."""
    host = kern.settings.scanner_host.strip()
    names = list(dict.fromkeys([_scanner_seen["host"], host, host if "." in host else f"{host}.local"]))
    for name in filter(None, names):
        scanner = EsclScanner(name)
        if scanner.available():
            _scanner_seen["host"] = name
            return scanner
    return None


def _scanner_state() -> dict:
    """Erreichbar? Papier im Einzug? Kurz gemerkt, damit die Seite nicht bei jedem Abfragen wartet."""
    if time.monotonic() < _scanner_seen["until"]:
        return _scanner_seen["state"]
    state = {"erreichbar": False, "papier": False}
    try:
        scanner = _scanner()
        if scanner is not None:
            state = {"erreichbar": True, "papier": "ScannerAdfLoaded" in scanner.status()}
    except ScannerError:
        pass
    _scanner_seen.update(until=time.monotonic() + 8, state=state)
    return state


def _scan_deliver(conn, run_id: int) -> None:
    """Schneidet den Stapel nach dem Plan und uebergibt jedes Dokument an Paperless. Von da an
    laeuft es als Importlauf weiter: Einlesen, Steckbrief, Karte."""
    run = scanlauf.get(conn, run_id)
    parts = scanlauf.parts_of(scanlauf.plan_of(conn, run_id))
    if not parts:
        raise scanlauf.ScanProblem("Auf den Seiten war kein Text zu erkennen.")
    scanlauf.update(conn, run_id, status="uebergibt", fehler="")
    stamp = run["erstellt"]
    files = scanlauf.write_parts(scanlauf.folder(run_id) / "stapel.pdf", parts, f"{stamp[:10]} Lauf {run_id}")
    client = _paperless()
    importdienst.ensure_schema(conn)
    title = f"Scan vom {stamp[8:10]}.{stamp[5:7]}.{stamp[:4]} (Lauf {run_id}), {len(files)} Dokumente"
    import_id = importdienst.new_run(conn, "scan", title, {"karte": run["karten"], "kategorie": None})
    for name, data in files:
        importdienst.add_upload(conn, client.upload, import_id, name, data, cards=run["karten"])
    scanlauf.update(conn, run_id, status="fertig", import_lauf=import_id)
    scanlauf.clean_up(run_id)
    _kick_import()


def _scan_failed(run_id: int, exc: Exception) -> None:
    text = exc.detail if isinstance(exc, HTTPException) else str(exc)
    known = isinstance(exc, (scanlauf.ScanProblem, ScannerError, ProviderUnavailable, HTTPException,
                             importdienst.ImportProblem))
    try:
        with connect() as conn:
            scanlauf.update(conn, run_id, status="fehler",
                            fehler=text if known else f"Unerwarteter Fehler: {type(exc).__name__}: {text}")
    except Exception:
        pass


def _scan_work(run_id: int, from_scanner: bool, duplex: bool) -> None:
    """Der ganze Lauf im Hintergrund: scannen, lesen, trennen, bei klarer Lage gleich uebergeben."""
    path = scanlauf.folder(run_id)
    original = path / "stapel.pdf"
    try:
        with connect() as conn:
            if from_scanner:
                scanner = _scanner()
                if scanner is None:
                    raise scanlauf.ScanProblem("Der Scanner ist nicht erreichbar.")
                pages = scanner.scan_stack(original, duplex=duplex)
                _scanner_seen["until"] = 0.0
                scanlauf.update(conn, run_id, status="liest", seiten=pages)
            texts = scanlauf.read_pages(
                original, path,
                progress=lambda done, total: scanlauf.update(conn, run_id, gelesen=done, seiten=total))
            scanlauf.update(conn, run_id, status="trennt")
            plan = scanlauf.make_plan(texts, splitter.ai_decider(kern._local_extract(f"scan/{run_id}")), duplex)
            if not plan["inhalt"]:
                raise scanlauf.ScanProblem("Auf den Seiten war kein Text zu erkennen.")
            # Die Trennung ist ein Vorschlag: Du siehst sie, bevor etwas im Archiv landet. Nur wenn du das
            # abgeschaltet hast und die KI sich ueberall sicher ist, wird ohne Rueckfrage abgelegt.
            if scanlauf.questions(plan) or einstellungen.get(kern.SCAN_REVIEW, True):
                scanlauf.update(conn, run_id, plan=plan, status="pruefen")
            else:
                scanlauf.update(conn, run_id, plan=plan)
                _scan_deliver(conn, run_id)
    except Exception as exc:   # der Hintergrundlauf meldet jeden Fehler am Lauf, statt still zu sterben
        _scan_failed(run_id, exc)


def _scan_or_404(conn, run_id: int) -> dict:
    try:
        return scanlauf.get(conn, run_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


class ScanStart(BaseModel):
    beidseitig: bool = True
    karte: str = "immer"


@kern.app.get("/api/scan")
def scan_overview(user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        runs = scanlauf.recent(conn)
        changes = umbau.states(conn, [run["id"] for run in runs])
    for run in runs:
        run["umbau"] = changes.get(run["id"])   # der juengste nachtraegliche Umbau: wartet | fertig | fehler
        run["stapel_da"] = run["status"] == "fertig" and (scanlauf.folder(run["id"]) / "stapel.pdf").is_file()
    if any((run["umbau"] or {}).get("status") == "wartet" for run in runs):
        _kick_import()   # z. B. nach einem Neustart: Der Umbau wird vom Import-Arbeiter abgeschlossen
    return {"scanner": _scanner_state(), "laeufe": runs}


@kern.app.post("/api/scan/start")
def scan_start(body: ScanStart, user: str = Depends(kern.login)) -> dict:
    """Scannt den Stapel im Einzug und verarbeitet ihn im Hintergrund."""
    if body.karte not in ("immer", "nie"):
        raise HTTPException(400, "Unbekannte Regel für Karten.")
    _paperless()   # ohne Zugang zum Archiv gar nicht erst scannen
    _scanner_seen["until"] = 0.0
    state = _scanner_state()
    if not state["erreichbar"]:
        raise HTTPException(409, "Der Scanner ist nicht erreichbar. Ist er eingeschaltet und im Heimnetz?")
    if not state["papier"]:
        raise HTTPException(409, "Im Einzug liegt kein Papier.")
    with connect() as conn:
        if scanlauf.busy(conn):
            raise HTTPException(409, "Es läuft schon ein Scan. Bitte warten, bis er fertig ist.")
        run_id = scanlauf.create(conn, "scanner", body.beidseitig, body.karte)
    threading.Thread(target=_scan_work, args=(run_id, True, body.beidseitig), daemon=True).start()
    return {"id": run_id}


@kern.app.post("/api/scan/datei")
async def scan_file(request: Request, user: str = Depends(kern.login)) -> dict:
    """Ein vorhandenes Stapel-PDF trennen (Felder: datei, beidseitig 1|0, karte immer|nie)."""
    fields, files = await _read_form(request)
    cards = fields.get("karte") or "immer"
    if cards not in ("immer", "nie"):
        raise HTTPException(400, "Unbekannte Regel für Karten.")
    if len(files) != 1 or not files[0][0].lower().endswith(".pdf"):
        raise HTTPException(400, "Bitte genau ein PDF auswählen.")
    if len(files[0][1]) > importdienst.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Das PDF ist größer als 200 MB.")
    _paperless()
    duplex = fields.get("beidseitig") == "1"

    def take() -> int:
        with connect() as conn:
            if scanlauf.busy(conn):
                raise HTTPException(409, "Es läuft schon ein Scan. Bitte warten, bis er fertig ist.")
            run_id = scanlauf.create(conn, "datei", duplex, cards)
        path = scanlauf.folder(run_id)
        path.mkdir(parents=True, exist_ok=True)
        (path / "stapel.pdf").write_bytes(files[0][1])
        return run_id
    run_id = await run_in_threadpool(take)
    threading.Thread(target=_scan_work, args=(run_id, False, duplex), daemon=True).start()
    return {"id": run_id}


@kern.app.get("/api/scan/{run_id}/seite/{page}")
def scan_page(run_id: int, page: int, user: str = Depends(kern.login)) -> Response:
    """Vorschaubild einer Seite, solange der Lauf auf deine Entscheidung wartet."""
    file = scanlauf.folder(run_id) / f"seite-{page:03d}.jpg"
    if page < 1 or not file.is_file():
        raise HTTPException(404, "Zu dieser Seite gibt es kein Vorschaubild.")
    return Response(file.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


class ScanAnswers(BaseModel):
    antworten: dict[int, bool] = {}   # Seite (wie angezeigt) -> beginnt dort ein neues Dokument?


@kern.app.post("/api/scan/{run_id}/entscheiden")
def scan_decide(run_id: int, body: ScanAnswers, user: str = Depends(kern.login)) -> dict:
    """Deine Antworten auf die unsicheren Stellen. Ist nichts mehr offen, wird uebergeben."""
    with connect() as conn:
        run = _scan_or_404(conn, run_id)
        if run["status"] not in ("pruefen", "fehler"):
            raise HTTPException(409, "Dieser Lauf wartet nicht auf eine Entscheidung.")
        plan = scanlauf.decide(scanlauf.plan_of(conn, run_id), {page - 1: new for page, new in body.antworten.items()})
        if not plan.get("inhalt"):
            raise HTTPException(409, "Zu diesem Lauf gibt es nichts zu übergeben.")
        scanlauf.update(conn, run_id, plan=plan)
        if not scanlauf.questions(plan):
            try:
                _scan_deliver(conn, run_id)
            except Exception as exc:
                _scan_failed(run_id, exc)
        return scanlauf.get(conn, run_id)


class ScanCuts(BaseModel):
    schnitte: list[int] = []     # Seiten (wie angezeigt), mit denen ein neues Dokument beginnt
    weglassen: list[int] = []    # Seiten, die nicht ins Archiv sollen (z. B. durchscheinende Rueckseiten)
    behalten: list[int] = []     # als leer erkannte Seiten, die doch dazugehoeren


@kern.app.post("/api/scan/{run_id}/trennung")
def scan_arrange(run_id: int, body: ScanCuts, user: str = Depends(kern.login)) -> dict:
    """Deine geprüfte Trennung: genau so wird der Stapel geschnitten und ans Archiv uebergeben."""
    with connect() as conn:
        run = _scan_or_404(conn, run_id)
        if run["status"] != "pruefen":
            raise HTTPException(409, "Dieser Lauf wartet nicht auf deine Prüfung.")
        try:
            plan = scanlauf.arrange(scanlauf.plan_of(conn, run_id), {n - 1 for n in body.schnitte},
                                    {n - 1 for n in body.weglassen}, {n - 1 for n in body.behalten})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        scanlauf.update(conn, run_id, plan=plan)
        try:
            _scan_deliver(conn, run_id)
        except Exception as exc:
            _scan_failed(run_id, exc)
        return scanlauf.get(conn, run_id)


@kern.app.get("/api/scan/{run_id}/ablage")
def scan_filed(run_id: int, user: str = Depends(kern.login)) -> dict:
    """Ein abgelegter Scan zum nachtraeglichen Aendern: jede Seite, die Dokumente, die daraus im
    Archiv liegen, und was in BrainManager an ihnen haengt (Karte, Aufgabe, Vorgaenge, Vertrag ...)."""
    with connect() as conn:
        run = _scan_or_404(conn, run_id)
        if run["status"] != "fertig":
            raise HTTPException(409, "Nur ein abgelegter Scan lässt sich nachträglich anders trennen.")
        umbau.ensure_schema(conn)
        try:
            pages = scanlauf.previews(run_id)
            files = umbau.filed(conn, run_id)
        except (scanlauf.ScanProblem, umbau.UmbauProblem) as exc:
            raise HTTPException(409, str(exc)) from exc
        plan = {"duplex": run["duplex"], **scanlauf.plan_of(conn, run_id)}
        arts = umbau.artifacts(conn, [item["paperless_id"] for item in files if item["paperless_id"]])
        state = umbau.states(conn, [run_id]).get(run_id)
    documents = []
    for item in files:
        info = arts.get(item["paperless_id"], {}) if item["paperless_id"] else {}
        documents.append({"seiten": [n + 1 for n in item["seiten"]], "paperless_id": item["paperless_id"], "status": item["status"],
                          "titel": info.get("titel") or "", "absender": info.get("absender") or "", "aufgabe": info.get("aufgabe"),
                          "schlagworte": info.get("schlagworte") or [], "vorgaenge": info.get("vorgaenge") or [],
                          "vertrag": (info.get("vertrag") or {}).get("name"), "steuer": info.get("steuer") or []})
    busy = any(item["status"] in ("uebergeben", "wartet", "extern") for item in files)
    reason = ("Dieser Scan wird gerade neu getrennt." if state and state["status"] == "wartet"
              else "Das Archiv liest die Dokumente dieses Scans noch ein." if busy else "")
    return {"id": run_id, "seiten": pages, "trennung": scanlauf.review(plan, pages), "dokumente": documents,
            "aenderbar": not reason, "grund": reason}


class ScanRecut(ScanCuts):
    bestaetigt: bool = False   # ohne: nur zeigen, was passieren wuerde


@kern.app.post("/api/scan/{run_id}/umbau")
def scan_recut(run_id: int, body: ScanRecut, user: str = Depends(kern.login)) -> dict:
    """Trennt einen abgelegten Scan nachtraeglich anders. Ohne bestaetigt: die Vorschau, was ersetzt
    wird und was die neuen Dokumente uebernehmen. Mit bestaetigt: Die geaenderten Dokumente werden
    neu geschnitten und uebergeben; die ersetzten verschwinden, sobald die neuen im Archiv sind."""
    cuts, dropped, kept = ({n - 1 for n in body.schnitte}, {n - 1 for n in body.weglassen}, {n - 1 for n in body.behalten})
    with connect() as conn:
        _scan_or_404(conn, run_id)
        umbau.ensure_schema(conn)
        try:
            if not body.bestaetigt:
                return umbau.preview(conn, run_id, cuts, dropped, kept)
            out = umbau.start(conn, _paperless().upload, run_id, cuts, dropped, kept)
        except umbau.UmbauProblem as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    _kick_import()
    return out


@kern.app.post("/api/scan/{run_id}/verwerfen")
def scan_discard(run_id: int, user: str = Depends(kern.login)) -> dict:
    """Nimmt einen Lauf aus der Liste. Was schon im Archiv ist, bleibt dort; der gescannte Stapel
    bleibt als Datei liegen."""
    with connect() as conn:
        run = _scan_or_404(conn, run_id)
        if run["aktiv"]:
            raise HTTPException(409, "Der Lauf arbeitet noch.")
        scanlauf.update(conn, run_id, status="verworfen")
    scanlauf.clean_up(run_id)
    return {"id": run_id}


async def _read_form(request: Request) -> tuple[dict[str, str], list[tuple[str, bytes]]]:
    try:
        form = await request.form(max_files=80, max_fields=20)
    except AssertionError as exc:   # das Paket fuer Formulare fehlt (alter Stand des Dienstes)
        raise HTTPException(500, "Hochladen ist erst nach einem Neustart von BrainManager möglich.") from exc
    fields, files = {}, []
    for key, value in form.multi_items():
        if isinstance(value, str):
            fields[key] = value
        elif value.filename:
            files.append((value.filename, await value.read()))
    return fields, files


@kern.app.post("/api/import/dateien")
async def import_upload(request: Request, user: str = Depends(kern.login)) -> dict:
    """Dateien oder Fotos aus dem Browser. Formularfelder: dateien (mehrfach), karte (immer|nie),
    kategorie (leer: die KI entscheidet), zusammen (1: mehrere Fotos sind ein Dokument).
    Mit dem Feld pfade ist es eine Lieferung aus einem gewaehlten Ordner (siehe _take_folder_files)."""
    fields, files = await _read_form(request)
    if "pfade" in fields:   # Lieferung aus einem gewaehlten Ordner
        return await run_in_threadpool(_take_folder_files, files, fields)
    cards = fields.get("karte") or "immer"
    if cards not in ("immer", "nie"):
        raise HTTPException(400, "Unbekannte Regel für Karten.")
    return await run_in_threadpool(_take_files, "upload", files, cards, fields.get("kategorie") or None,
                                   fields.get("zusammen") == "1")


@kern.app.post("/api/import/geteilt")
async def import_shared(request: Request, user: str = Depends(kern.login)) -> Response:
    """Ziel fuer "Teilen" auf dem Handy (als installierte App). Dateien gehen in den Import,
    Text und Links oeffnen den Chat mit dem geteilten Inhalt."""
    fields, files = await _read_form(request)
    if files:
        only_images = all(name.lower().endswith(importdienst.IMAGE_SUFFIXES) for name, _ in files)
        await run_in_threadpool(_take_files, "geteilt", files, "immer", None, only_images)
        return RedirectResponse("/#import", status_code=303)
    text = "\n".join(part for part in (fields.get("title"), fields.get("text"), fields.get("url")) if part)
    # hinter dem # bleibt der Inhalt im Browser und erreicht weder Server noch Protokolle
    from urllib.parse import quote
    return RedirectResponse("/#teilen=" + quote(text[:4000]) if text else "/#import", status_code=303)
