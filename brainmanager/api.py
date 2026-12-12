"""HTTP-Schnittstelle des Kerns.  Start:  uvicorn brainmanager.api:app --port 8000

/cloud/...  ist die Sicht fuer Cloud-KI (MCP): nur Steckbriefe, geschwaerzt, Kategorien
            der Klasse "nur lokal" ohne Inhalt. Dokumente selbst gibt es hier nie.
Jeder Zugriff braucht eine Anmeldung mit den Zugangsdaten von Paperless.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

from . import __version__
import os

from .ai import fortschritt
from .ai.base import DataClass, ProviderUnavailable
from .ai.claude import ClaudeProvider
from .ai.grafikkarte import Grafikkarte
from .ai.llamacpp import LlamaCppGroup
from .ai.ollama import OllamaProvider
from .ai.router import MODES, AIRouter
from .config import Settings
from .core import termine
from .core import abschnitte, arten, suchsprache, gespraeche, nachschlagen, verdichtung, sicherung, splitwisekarten, zahlungen, zuordnungsregeln
from .core import (absender, adressen, anhaenge, herkunft, kischlange, protokoll, regeln, steuer, aufgaben, auftrag, chatmodelle, einstellungen, importdienst, modellwahl, wissen, empfehlung, konten,
                   archiv, scanlauf, secrets, umbau, vertraege, vorgaenge, schlagworte)
from .core.db import connect, vector_literal
from .core.modules import load_modules
from .core import policy
from .core.policy import (ENTITY_INSTRUCTION, ENTITY_SCHEMA, Pseudonyms, cloud_view,
                          local_only_categories, redact)
from .core.search import search
from .modules.briefe import steckbrief
from .modules.briefe.paperless import PaperlessClient
from .modules.kalender import kalender
from .modules.kalender.caldav import CalendarError

log = logging.getLogger("brainmanager")
settings = Settings.load()
ollama = OllamaProvider(settings.ollama_url, settings.ollama_chat_model,
                        settings.ollama_embed_model)
# Fuer die Suche: Antwortet die lokale KI nicht in wenigen Sekunden (z. B. weil sie gerade Briefe
# liest), wird nur nach den Woertern gesucht, statt die ganze Suche minutenlang warten zu lassen.
# Weitere lokale Anbieter: llama.cpp-Server fuer die grossen Modelle (LLAMACPP_URL, mehrere durch
# Komma getrennt). Ohne die Angabe gibt es sie nicht.
llamacpp = LlamaCppGroup.from_urls(os.environ.get("LLAMACPP_URL", ""))
gpu = Grafikkarte(ollama, llamacpp, keep=(settings.ollama_embed_model,))   # es rechnet immer nur ein lokales Modell; die Suche bleibt


def _local_models() -> tuple[list[dict], str]:
    """Die lokalen Modelle, die gerade zur Wahl stehen, und die Kennung des Standardmodells."""
    return ([m for m in api_chat._chat_models()["modelle"] if m["ort"] == "lokal"], f"ollama:{ollama.chat_model}")


def _task_choice(task: str) -> dict | None:
    """Das Modell, das diese Aufgabe jetzt uebernimmt (Einstellungen, sonst Voreinstellung), als Eintrag
    der Modellliste. None: Die Liste ist gerade nicht zu bekommen; dann rechnet das Standardmodell."""
    local, standard = _local_models()
    wanted = modellwahl.chosen(task, [m["id"] for m in local], standard)
    return next((m for m in local if m["id"] == wanted), None)


def _task_model(task: str) -> dict | None:
    """Wie _task_choice, aber None auch fuer das Standardmodell."""
    model = _task_choice(task)
    return model if model and model["id"] != f"ollama:{ollama.chat_model}" else None


def _provider_of(model: dict):
    """Der Anbieter, bei dem dieses lokale Modell laeuft."""
    return llamacpp if llamacpp is not None and model["id"].startswith(f"{llamacpp.name}:") else ollama


def _task_effort(task: str, model: dict | None) -> str:
    """Die Denkstufe, mit der diese Hintergrundaufgabe rechnet ("" = ohne Nachdenken)."""
    return modellwahl.effort(task, [level["wert"] for level in model["faehigkeiten"]["aufwand"]]) if model else ""


def _reader(task: str = ""):
    """Wer diese Aufgabe rechnet: (Anbieter, Modell) oder, mit Nachdenken, (Anbieter, Modell, Stufe).
    None = das Standardmodell ohne Nachdenken."""
    model = _task_choice(task)
    effort = _task_effort(task, model)
    if model is None or (model["id"] == f"ollama:{ollama.chat_model}" and not effort):
        return None
    return (_provider_of(model), model["modell"], effort) if effort else (_provider_of(model), model["modell"])


def _reader_name(task: str = "") -> str:
    """Der Name des Modells, das diese Aufgabe gerade uebernimmt. Steht an jeder Karte."""
    model = _task_model(task)
    return model["modell"] if model else ollama.chat_model


def _document_task(conn, doc_id: int) -> str:
    """Zu welcher Aufgabe ein Dokument zaehlt: einzeln gescannt oder hochgeladen ("briefe"), oder
    aus einem Sammelimport oder Mail-Anhang ("mails")."""
    return modellwahl.task_for_import(importdienst.kind_of(conn, doc_id))


SCAN_REVIEW = "scan.pruefen"   # Einstellung: die Trennung eines Stapels immer erst zeigen, bevor abgelegt wird
SECOND_READ = "ki.zweitlesung"   # Einstellung: Das grosse lokale Modell liest nach, wenn das kleine keinen Beleg fand


def _second_reader():
    """(Aufruf, Modellname) fuer die zweite Lesung. None: Es gibt kein grosses lokales Modell, es
    ist gerade nicht erreichbar, oder du hast es abgeschaltet."""
    if llamacpp is None or not einstellungen.get(SECOND_READ, True):
        return None
    local, standard = _local_models()
    ids = [m["id"] for m in local]
    wanted = modellwahl.second(modellwahl.chosen("briefe", ids, standard), ids)
    model = next((m for m in local if m["id"] == wanted), None)
    if model is None:
        return None
    name = model["modell"]

    def extract(text, schema, *, instruction):
        with gpu.use(llamacpp, name):   # das grosse Modell braucht die Grafikkarte fuer sich
            return llamacpp.extract(text, schema, instruction=instruction, model=name)
    return extract, name


def _second_readings(conn, limit: int = 2) -> int:
    """Hoechstens `limit` zweite Lesungen je Durchlauf: Das grosse Modell ist langsam, und neue
    Post geht vor. Gibt zurueck, wie viele Karten daraus wurden."""
    reader = _second_reader()
    if reader is None:
        return 0
    extract, name = reader
    cards = 0
    for task_id in aufgaben.unproven(conn, name, limit):
        try:
            cards += aufgaben.second_reading(conn, extract, task_id, name) == "karte"
        except ProviderUnavailable:
            conn.rollback()
            break   # nicht erreichbar: beim naechsten Durchlauf wieder
        except Exception:
            conn.rollback()
            conn.execute("UPDATE aufgabe SET empfehlung = empfehlung || '{\"zweitlesung\": \"fehler\"}' WHERE id = %s", (task_id,))
            conn.commit()
    return cards


_search_ollama = OllamaProvider(settings.ollama_url, settings.ollama_chat_model, settings.ollama_embed_model, timeout=6.0)
router = AIRouter(
    local=ollama,
    cloud=ClaudeProvider(settings.anthropic_api_key, settings.claude_model),
    mode=settings.ai_mode if settings.ai_mode in MODES else "local",
)
router.reader = _reader   # das Modell je Aufgabe aus den Einstellungen
router.exclusive = gpu.use
modules = load_modules()


def sync_cloud_key() -> bool:
    """Uebernimmt einen abgelegten Schluessel und gibt ihn dem Claude-Anbieter.
    Gibt zurueck, ob ein Online-Zugang bereitsteht."""
    secrets.import_dropped_key()
    key = settings.anthropic_api_key or secrets.stored_key()
    if key and router.cloud is not None:
        router.cloud._key = key
    if policy.cloud_blocked():   # Hauptschalter: fuer die App gibt es dann keine Online-KI
        return False
    return router.cloud is not None and router.cloud.available()


sync_cloud_key()

app = FastAPI(title="BrainManager", version=__version__)
basic = HTTPBasic()
_logins: dict[str, float] = {}   # Hash der Zugangsdaten -> gueltig bis
_session: dict[str, str] = {}    # Zugang zu Paperless aus der letzten Anmeldung (nie gespeichert)
LOGIN_TTL = 600

DOC_COLUMNS = ["paperless_id", "titel", "absender", "dokumenttyp", "kategorie", "datum",
               "betrag_eur", "frist", "kurzfassung", "handlung"]


def login(credentials: HTTPBasicCredentials = Depends(basic)) -> str:
    """Prueft Benutzer und Passwort gegen Paperless; BrainManager speichert kein Passwort."""
    key = hashlib.sha256(f"{credentials.username}\0{credentials.password}".encode()).hexdigest()
    if _logins.get(key, 0) > time.time():
        return credentials.username
    try:
        reply = httpx.post(f"{settings.paperless_url.rstrip('/')}/api/token/", timeout=10,
                           data={"username": credentials.username,
                                 "password": credentials.password})
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Paperless nicht erreichbar, Anmeldung nicht pruefbar") from exc
    if reply.status_code != 200:
        time.sleep(1)  # bremst Ausprobieren
        raise HTTPException(401, "Anmeldung fehlgeschlagen",
                            headers={"WWW-Authenticate": "Basic"})
    _logins[key] = time.time() + LOGIN_TTL
    try:   # Paperless gibt bei der Anmeldung einen Zugangsschluessel zurueck; er bleibt nur im Arbeitsspeicher
        _session["paperless_token"] = reply.json().get("token") or _session.get("paperless_token", "")
    except ValueError:
        pass
    return credentials.username


class SwitchRequest(BaseModel):
    mode: str


@app.middleware("http")
async def own_requests_only(request, call_next):
    """Aendernde Anfragen nur von der App selbst und nicht beliebig gross (siehe core/herkunft.py)."""
    refused = herkunft.check(request.method, request.url.path, request.headers)
    if refused:
        return JSONResponse({"detail": refused[1]}, status_code=refused[0])
    return await call_next(request)


@app.middleware("http")
async def cloud_master_switch(request, call_next):
    """Hauptschalter: Bei "Kein Onlinezugriff fuer Claude" antwortet kein /cloud/-Endpunkt."""
    if request.url.path.startswith("/cloud/") and policy.cloud_blocked():
        return JSONResponse({"detail": "Der Onlinezugriff für Claude ist in den Einstellungen "
                                       "abgeschaltet."}, status_code=403)
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, object]:
    return {"status": "ok", "version": __version__, "online_ki": sync_cloud_key()}


@app.get("/ai/status")
def ai_status(user: str = Depends(login)) -> dict[str, object]:
    return {
        "mode": router.mode,
        "local": {"name": router.local.name, "available": router.local.available(),
                  "chat_model": settings.ollama_chat_model,
                  "embed_model": settings.ollama_embed_model},
        "cloud": {"name": router.cloud.name, "available": router.cloud.available(),
                  "model": settings.claude_model},
    }


@app.post("/ai/switch")
def ai_switch(request: SwitchRequest, user: str = Depends(login)) -> dict[str, str]:
    try:
        router.switch(request.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"mode": router.mode}


@app.get("/modules")
def list_modules(user: str = Depends(login)) -> list[dict[str, object]]:
    return [{**m.manifest.model_dump(mode="json"), "status": m.status()}
            for m in modules.values()]


# ---- Sicht fuer Cloud-KI -------------------------------------------------------------

@app.get("/cloud/suche")
def cloud_search(q: str, limit: int = 5, user: str = Depends(login)) -> list[dict]:
    """Suche im Archiv. Liefert geschwaerzte Steckbriefe, nie Dokumente."""
    with connect() as conn:
        hits = search(conn, q, ollama.embed, limit=max(1, min(limit, 10)))
    return [cloud_view(hit) for hit in hits]


@app.get("/cloud/dokument/{doc_id}")
def cloud_document(doc_id: int, user: str = Depends(login)) -> dict:
    with connect() as conn:
        row = conn.execute(f"SELECT {', '.join(DOC_COLUMNS)} FROM dokument "
                           "WHERE paperless_id = %s", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Dokument nicht gefunden")
    return cloud_view(dict(zip(DOC_COLUMNS, row)))


@app.get("/cloud/abschnitte/{doc_id}")
def cloud_passages(doc_id: int, q: str, user: str = Depends(login)) -> dict:
    """Bis zu drei kurze, geschwaerzte Textauszuege, die zur Frage passen."""
    with connect() as conn:
        row = conn.execute("SELECT kategorie FROM dokument WHERE paperless_id = %s",
                           (doc_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Dokument nicht gefunden")
        if (row[0] or "Sonstiges") in local_only_categories():
            return {"id": doc_id, "nur_lokal": True, "auszuege": []}
        rows = conn.execute(
            "SELECT text FROM abschnitt WHERE paperless_id = %s AND nr > 0 "
            "ORDER BY embedding <=> %s::vector LIMIT 3",
            (doc_id, vector_literal(ollama.embed([q])[0]))).fetchall()
    return {"id": doc_id, "nur_lokal": False,
            "auszuege": [redact(text)[:500] for (text,) in rows]}


@app.get("/cloud/absender")
def cloud_senders(user: str = Depends(login)) -> list[dict]:
    with connect() as conn:
        absender.ensure_schema(conn)
        return [{"name": name, "dokumente": count}
                for name, count, _ in absender.overview(conn)]


@app.get("/cloud/uebersicht")
def cloud_overview(user: str = Depends(login)) -> dict:
    with connect() as conn:
        rows = conn.execute("SELECT coalesce(kategorie, 'Sonstiges'), count(*) FROM dokument "
                            "GROUP BY 1 ORDER BY 1").fetchall()
    return {"dokumente": sum(count for _, count in rows),
            "kategorien": {name: count for name, count in rows},
            "nur_lokal": sorted(local_only_categories())}


# ---- Aufgaben und Swipe-Oberflaeche (nur fuer dich, im Heimnetz) ----------------------

WEB_DIR = Path(__file__).resolve().parent / "web"
_prepare_lock = threading.Lock()
_prepare_state = {"laeuft": False, "fehler": ""}


def _local_extract(source: str, task: str = ""):
    """Aufruf der lokalen KI. task: die Aufgabe, deren Modell rechnet ("briefe", "mails",
    "vertraege"); ohne Angabe das Standardmodell. Wer ihn mit offener Datenbankverbindung nutzt,
    ruft vorher conn.commit() auf, damit waehrend der Rechenzeit nichts gesperrt bleibt."""
    def extract(text, schema, *, instruction):
        # Briefe sind "nur lokal": Empfehlungen entstehen nie in der Cloud.
        return router.extract(text, schema, instruction=instruction,
                              data_class=DataClass.LOCAL_ONLY, source=source, task=task)
    return extract


MAIL_INTERVAL = 600   # Sekunden zwischen zwei automatischen Abrufen
_mail_state = {"letzter_abruf": 0.0, "fehler": "", "neu": 0}


def _mail_backlog() -> list[dict]:
    plugin = modules.get("mail")
    return plugin.backlog() if plugin is not None and hasattr(plugin, "backlog") else []


def _mail_due() -> bool:
    """Zeit fuer den naechsten Abruf: alle zehn Minuten, und zuegig hintereinander, solange ein
    Rueckblick aufzuholen ist."""
    plugin = modules.get("mail")
    wait = 15 if _mail_backlog() else MAIL_INTERVAL
    return (plugin is not None and plugin.status().get("zustand") == "bereit"
            and time.time() - _mail_state["letzter_abruf"] > wait)


def _sync_mail(conn) -> int:
    """Holt neue Mails (nur lesend) und speichert sie als Eintraege."""
    plugin = modules.get("mail")
    if plugin is None:
        return 0
    _mail_state["letzter_abruf"] = time.time()
    try:
        new = aufgaben.store_entries(conn, plugin.sync(aufgaben.known_entries(conn, "mail")))
    except Exception as exc:  # falsches Passwort, Server weg: melden, nicht abstuerzen
        _mail_state["fehler"] = f"Mail-Abruf fehlgeschlagen: {exc}"[:200]
        return 0
    failed = getattr(plugin, "errors", {})
    _mail_state.update(neu=new, fehler="Mail-Abruf fehlgeschlagen für " + "; ".join(
        f"{name} ({text})" for name, text in failed.items())[:300] if failed else "")
    return new


def _index_mails(conn, limit: int = 60) -> int:
    """Nimmt neue Mails in die Bedeutungssuche auf (Abschnitte mit Einbettung). Ist die lokale KI
    gerade nicht erreichbar, bleibt der Rest fuer den naechsten Durchlauf."""
    done = 0
    try:
        archiv.ensure_schema(conn)
        for entry_id in archiv.pending_mails(conn, limit):
            archiv.index_mail(conn, ollama.embed, entry_id)
            done += 1
    except Exception:
        conn.rollback()
    return done


def _deliver_attachments(conn) -> int:
    """Gibt PDF-Anhaenge aus Mails an Paperless und vermerkt dort, aus welcher Mail sie stammen.
    Ohne Zugang zu Paperless (nach einem Neustart, bis du dich anmeldest) wartet beides."""
    done = 0
    try:
        waiting, notes = anhaenge.waiting(conn), anhaenge.unnoted(conn)
        conn.commit()
        token = settings.paperless_token or _session.get("paperless_token", "")
        if not token or not (waiting or notes):
            return 0
        client = PaperlessClient(settings.paperless_url, token)
        client.count()   # nicht erreichbar: jetzt nichts anfangen, sonst gaelte jede Datei als abgelehnt
        if waiting:
            importdienst.ensure_schema(conn)
            run_id = importdienst.daily_run(conn, "mail", f"Anhänge aus Mails vom {date.today():%d.%m.%Y}",
                                            {"karte": "nie"})
            for item in waiting:
                try:
                    data = anhaenge.read(item["digest"])
                except OSError:
                    anhaenge.handed(conn, item["id"], "abgelehnt", None)
                    continue
                out = importdienst.add_upload(conn, client.upload, run_id, item["name"], data, cards="nie",
                                              source=anhaenge.source_label(item))
                anhaenge.handed(conn, item["id"], out["status"], out["id"])
                done += 1
            api_import._kick_import()
        for item in notes:
            client.add_note(item["paperless_id"], anhaenge.note_text(item))
            client.add_tag(item["paperless_id"], anhaenge.TAG)
            anhaenge.noted(conn, item["id"])
    except Exception:
        conn.rollback()
    return done


_attach_state = {"laeuft": False, "geholt": 0, "anhaenge": 0, "meldung": "", "stopp": False}


def _fetch_attachments(conn, rows: list[tuple[int, str]]) -> dict[int, list | str]:
    """Holt die Anhaenge der genannten Mails aus dem Postfach nach und legt sie ab. Gibt je Mail
    zurueck, was kam: die Zahl neuer Anhaenge oder den Grund, warum es keine gibt."""
    plugin = modules.get("mail")
    if plugin is None or not hasattr(plugin, "files_for"):
        raise HTTPException(409, "Mail ist nicht eingerichtet.")
    found = plugin.files_for([extern for _, extern in rows])
    to_paperless = einstellungen.get(anhaenge.TO_PAPERLESS, True)
    out: dict[int, list | str] = {}
    for entry_id, extern in rows:
        result = found.get(extern, "")
        try:
            new = anhaenge.take(conn, entry_id, result, to_paperless)
            if new:
                archiv.forget_mail(conn, entry_id)   # die Suche nimmt die Mail mit ihren Anhaengen neu auf
                conn.commit()
            out[entry_id] = result if isinstance(result, str) else new
        except OSError as exc:
            conn.rollback()
            out[entry_id] = f"Die Ablage für Anhänge ist nicht beschreibbar: {exc}"[:200]
    return out


def _backfill_attachments() -> None:
    """Holt im Hintergrund die Anhaenge aelterer Mails nach, in kleinen Schueben und je Postfach
    mit einer Anmeldung. Laeuft, bis nichts mehr offen ist oder du anhaeltst."""
    tried: set[int] = set()
    try:
        while not _attach_state["stopp"]:
            with connect() as conn:
                rows = anhaenge.missing(conn, 15, tried)
                conn.commit()
                if not rows:
                    break
                tried.update(entry_id for entry_id, _ in rows)
                results = _fetch_attachments(conn, rows)
                _attach_state["geholt"] += len(rows)
                _attach_state["anhaenge"] += sum(n for n in results.values() if isinstance(n, int))
                _deliver_attachments(conn)
            time.sleep(2)   # dem Anbieter Luft lassen
    except Exception as exc:
        _attach_state["meldung"] = (getattr(exc, "detail", None) or str(exc))[:200]
    finally:
        _attach_state.update(laeuft=False, stopp=False)
    if not _prepare_state["laeuft"]:
        threading.Thread(target=_prepare_all, daemon=True).start()


IDLE_SECONDS = 600   # so lange kein Gespraech, dann gilt die Karte als frei fuer Arbeit, die warten kann


def _idle() -> bool:
    """Leerlauf: seit zehn Minuten keine Antwort im Gespraech, kein Import, kein Auftrag in der KI-Schlange."""
    return (gpu.quiet_for() > IDLE_SECONDS and not api_import._import_state.get("laeuft")
            and not api_schlange._ki_state.get("laeuft"))


def _prepare_all() -> None:
    """Holt im Hintergrund neue Mails und bereitet Empfehlungen fuer alles Neue vor."""
    if not _prepare_lock.acquire(blocking=False):
        return
    _prepare_state.update(laeuft=True, fehler="")
    try:
        with gpu.background(), connect() as conn:   # Hintergrundarbeit: laesst einem laufenden Gespraech den Vortritt
            aufgaben.ensure_schema(conn)
            if _mail_due():
                _sync_mail(conn)
            _deliver_attachments(conn)
            # Nach Modell gebuendelt (10.12.2026): Jeder Wechsel laedt das Modell neu, Qwen 4 braucht dafuer 1 bis 4 Minuten.
            # Erst alles fuer das grosse Modell (neue Schreiben, zweite Lesung), dann die Mails, dann die kleinen Aufgaben.
            for doc_id in aufgaben.pending_documents(conn):
                task = _document_task(conn, doc_id)
                aufgaben.prepare(conn, _local_extract(f"aufgaben/{doc_id}", task), doc_id, model=_reader_name(task))
            _second_readings(conn)   # was das kleine Modell ohne Beleg ablegte, liest das grosse nach
            # Mails warten, solange ein Import laeuft: Er liest mit einem anderen Modell, und beide wuerden sich die Karte
            # abwechselnd wegnehmen. Der Import stoesst diesen Lauf an, wenn er fertig ist.
            if not api_import._import_state.get("laeuft"):
                for entry_id in aufgaben.pending_entries(conn):
                    aufgaben.prepare_entry(conn, _local_extract(f"eintrag/{entry_id}", "mails"), entry_id, model=_reader_name("mails"))
            _index_mails(conn)
            # Zum Schluss: Abos und Vertraege in den neuen Schreiben erkennen (als Vorschlag)
            vertraege.ensure_schema(conn)
            for kind, ref in vertraege.unchecked(conn):
                brief, text = (aufgaben.document_context(conn, ref) if kind == "dokument"
                               else aufgaben.entry_context(conn, ref))
                vertraege.detect(conn, _local_extract(f"vertraege/{kind}/{ref}", "vertraege"), kind, ref,
                                 brief, text)
            umbau.inherit(conn)   # neu getrennte Scans: Schlagworte, Vorgaenge und Vertrag der ersetzten Dokumente nachtragen
            _apply_assign_rules(conn)   # deine Zuordnungsregeln auf neue Schreiben anwenden
            mode = verdichtung.summaries()   # Kurzfassungen je Abschnitt sehr langer Briefe (kleines Standardmodell)
            if (mode == "leerlauf" and _idle()) or (mode in ("leerlauf", "nachts") and abschnitte.night()):
                abschnitte.summarize(conn, _local_extract("abschnitte"))
            if api_sicherung._backup_due():
                api_sicherung._backup_state["versucht"] = time.time()
                try:   # einmal am Tag den Stand sichern, ohne Zugaenge
                    sicherung.create(conn, accounts=False, attachments=True, kind="auto")
                    api_sicherung._backup_state["fehler"] = ""
                except OSError as exc:
                    api_sicherung._backup_state["fehler"] = f"Automatische Sicherung fehlgeschlagen: {exc}"[:300]
    except Exception as exc:  # der Hintergrundlauf darf die App nie mitreissen
        _prepare_state["fehler"] = str(exc)[:200]
    finally:
        _prepare_state["laeuft"] = False
        _prepare_lock.release()


class Decision(BaseModel):
    aktion: str
    titel: str | None = None
    faellig: date | None = None
    notiz: str | None = None
    grund: str | None = None
    tage: int = 7
    bis: date | None = None   # "spaeter" bis zu diesem Tag statt in `tage` Tagen


class Recommendation(BaseModel):
    empfehlung: dict
    kalender: str | None = None   # Kennung des Zielkalenders fuer einen Termin


class Message(BaseModel):
    text: str
    rat: bool = False   # True: der Text ist der Rat einer zweiten KI, kein eigener Wunsch
    modell: str = ""    # aus der Chatleiste; leer: das Standardmodell
    aufwand: str = ""
    bilder: list[str] = []
    fortschritt: str | None = None   # Kennung, unter der das Chatfenster den Stand der Anfrage abfragt
    verdichten: str = ""   # Verdichtungsstufe (verdichtung.LEVELS); leer: die Vorgabe aus den Einstellungen


def _ai_problem(name: str, exc: Exception) -> HTTPException:
    """Die Meldung, wenn ein Modell im Gespraech nicht antwortet: abgebrochen, nicht erreichbar oder
    eine unbrauchbare Antwort sind drei verschiedene Dinge."""
    text = str(exc)
    if text == "Abgebrochen.":
        return HTTPException(409, "Abgebrochen.")
    if "nicht erreichbar" in text or "llama.cpp-Server" in text:
        return HTTPException(502, f"{name} ist nicht erreichbar: {text}")
    return HTTPException(502, f"{name}: {text}")


def _card_extract(source: str, message: Message):
    """Die lokale KI fuer das Gespraech zu einer Karte, mit dem Modell, dem Aufwand und den Bildern
    aus der Chatleiste. Schreiben bleiben auf diesem Rechner: Online-Modelle stehen hier nicht zur
    Wahl, dafuer gibt es "Online fragen" mit Vorschau."""
    if not (message.modell or message.aufwand or message.bilder):
        return _local_extract(source)
    model = chatmodelle.find(api_chat._chat_models(), message.modell)
    if model is None or model["ort"] != "lokal":
        raise HTTPException(400, "Zu einer Karte antwortet nur ein Modell auf diesem Rechner. "
                                 "Für die Online-KI gibt es „Online fragen“.")
    can = model["faehigkeiten"]
    if len(message.bilder) > can["bilder"]:
        raise HTTPException(400, f"{model['name']} nimmt keine Bilder an." if not can["bilder"]
                            else f"{model['name']} nimmt höchstens {can['bilder']} Bilder je Nachricht.")
    if message.aufwand and message.aufwand not in [level["wert"] for level in can["aufwand"]]:
        raise HTTPException(400, f"{model['name']} kennt diese Aufwandsstufe nicht.")
    try:
        pictures = [auftrag.decode_image(data) for data in message.bilder]
        seen, attached = "", None
        if pictures and can["bilder_art"] == "text":
            seen = "\n\n".join(auftrag.read_image(raw, suffix) for raw, suffix in pictures)
        elif pictures:
            attached = [(raw, auftrag.MEDIA_TYPES[suffix]) for raw, suffix in pictures]
    except auftrag.OrderError as exc:
        raise HTTPException(400, str(exc)) from exc
    provider = _provider_of(model)
    router._note(provider, DataClass.LOCAL_ONLY, "karte", source)

    def extract(text, schema, *, instruction, images=None):   # images: Seiten, die das Modell nachgeschlagen hat
        if seen.strip():
            text = f"ANHANG DES EMPFAENGERS (Text aus einem Bild):\n{seen[:3000]}\n\n{text}"
        try:
            with gpu.use(provider, model["modell"], talk=True):   # ein Gespraech an der Karte: Das Modell bleibt danach bereit
                return provider.extract(text, schema, instruction=instruction, images=[*(attached or []), *(images or [])] or None,
                                        model=model["modell"], effort=message.aufwand)
        except ProviderUnavailable as exc:
            raise _ai_problem(model["name"], exc) from exc
    return extract


def _task_or_404(conn, task_id: int) -> dict:
    try:
        return aufgaben.get_task(conn, task_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


def _web_stand() -> str:
    """Kennung fuer den Stand der Oberflaeche: aendert sich, sobald sich eine ihrer Dateien aendert."""
    files = sorted(p for p in WEB_DIR.iterdir() if p.suffix in (".html", ".js", ".css"))
    return hashlib.sha1("|".join(f"{p.name}:{p.stat().st_mtime_ns}:{p.stat().st_size}" for p in files).encode()).hexdigest()[:12]


@app.get("/", response_class=HTMLResponse)
def web_app(user: str = Depends(login)) -> HTMLResponse:
    """Das Geruest der Oberflaeche. Es traegt den Stand, mit dem es ausgeliefert wurde: Daran merkt eine lange offene
    Seite (ein Reiter am Handy), dass der Dienst inzwischen neuer ist, und laedt neu statt mit altem Code weiterzulaufen."""
    page = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(page.replace("</head>", f'<meta name="bm-stand" content="{_web_stand()}">\n</head>', 1), headers={"Cache-Control": "no-cache"})


STARTED = datetime.now().astimezone()


def _code_version() -> dict:
    """Der Commit, mit dem der Dienst laeuft, aus dem eingebundenen .git gelesen (im Container gibt es kein git).
    Fehlt das Verzeichnis, bleibt die Angabe leer."""
    root = WEB_DIR.parent.parent / ".git"
    try:
        head = (root / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:]
            file = root / ref
            if file.is_file():
                commit, when = file.read_text(encoding="utf-8").strip(), file.stat().st_mtime
            else:   # der Zweig steht nur in packed-refs
                commit = next(line.split()[0] for line in (root / "packed-refs").read_text(encoding="utf-8").splitlines() if line.endswith(" " + ref))
                when = (root / "packed-refs").stat().st_mtime
        else:
            commit, when = head, (root / "HEAD").stat().st_mtime
        return {"version": commit[:7], "version_vom": datetime.fromtimestamp(when).astimezone().isoformat(timespec="seconds")}
    except (OSError, StopIteration, IndexError):
        return {"version": "", "version_vom": ""}


@app.get("/api/stand")
def web_stand(user: str = Depends(login)) -> dict:
    """stand: Kennung der Oberflaeche (daran merkt eine offene Seite ein Update). version: der Commit des Dienstes."""
    return {"stand": _web_stand(), **_code_version(), "seit": STARTED.isoformat(timespec="seconds")}


WEB_FILE = re.compile(r"[a-z]+\.(js|css)")
WEB_TYPES = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}


@app.get("/web/{name}")
def web_file(name: str, request: Request, user: str = Depends(login)) -> Response:
    """Stile und Skripte der Oberflaeche, je Bereich eine Datei. Der Browser fragt jedes Mal nach,
    laedt aber nur neu, was sich geaendert hat: So passen Seite und Skripte nach einem Update zusammen."""
    path = WEB_DIR / name
    if not WEB_FILE.fullmatch(name) or not path.is_file():
        raise HTTPException(404, "Diese Datei gibt es nicht.")
    data = path.read_bytes()
    headers = {"ETag": '"' + hashlib.sha1(data).hexdigest()[:16] + '"', "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type=WEB_TYPES[name.rsplit(".", 1)[1]], headers=headers)


@app.get("/api/aufgaben")
def tasks_list(status: str = "offen", user: str = Depends(login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        vertraege.ensure_schema(conn)
        pending = unchecked = 0
        if status == "offen":
            vertraege.remind_due(conn)   # naht eine Kuendigungsfrist, entsteht jetzt die Karte
            pending = len(aufgaben.pending_documents(conn)) + len(aufgaben.pending_entries(conn))
            unchecked = len(vertraege.unchecked(conn))
        files = bool(settings.paperless_token or _session.get("paperless_token")) and anhaenge.work_waiting(conn)
        if (pending or unchecked or files or _mail_due() or api_sicherung._backup_due()) and not _prepare_state["laeuft"]:
            threading.Thread(target=_prepare_all, daemon=True).start()
        try:
            tasks = aufgaben.list_tasks(conn, status)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        busy: set[int] = set()
        if status == "offen":   # was bei der KI liegt, kommt erst fertig zurueck auf den Stapel
            busy = kischlange.active_tasks(conn)
            tasks = [task for task in tasks if task["id"] not in busy]
            results = kischlange.last_results(conn, [task["id"] for task in tasks])
            for task in tasks:
                task["ki_auftrag"] = results.get(task["id"])
        api_artefakte._task_goals(conn, tasks)
    return {"aufgaben": tasks, "in_vorbereitung": pending, "bei_der_ki": len(busy), "wartet_sekunden": gpu.waiting(),
            "fehler": _prepare_state["fehler"] or _mail_state["fehler"]}


@app.post("/api/aufgaben/{task_id}/entscheidung")
def tasks_decide(task_id: int, decision: Decision, user: str = Depends(login)) -> dict:
    days = (decision.bis - date.today()).days if decision.bis else decision.tage
    if not 1 <= days <= 3650:
        raise HTTPException(400, "Die Wiedervorlage muss zwischen morgen und in zehn Jahren liegen.")
    with connect() as conn:
        try:
            out = aufgaben.decide(conn, task_id, decision.aktion, titel=decision.titel,
                                  faellig=decision.faellig, notiz=decision.notiz,
                                  grund=decision.grund, tage=days)
            if out["status"] == "verworfen":   # dreimal hintereinander nur abgelegt: einmal fragen
                out["regel_frage"] = regeln.after_left_swipe(conn, task_id)
            if decision.aktion == "zuruecksetzen":
                # Liegt die Karte wieder offen im Eingang, gehoert ihr Termin nicht mehr in den Kalender. Eine
                # Aufgabe, die nur zurueck nach "Heute" geht, war schon angenommen: Ihr Termin bleibt.
                out["hinweis"] = _withdraw_event(conn, task_id) if out["status"] == "offen" else ""
            return out
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@app.post("/api/aufgaben/{task_id}/ausfuehren")
def tasks_execute(task_id: int, body: Recommendation, user: str = Depends(login)) -> dict:
    """Fuehrt die von dir gepruefte Empfehlung aus."""
    rec = empfehlung.normalize(body.empfehlung, date.today())
    with connect() as conn:
        task = _task_or_404(conn, task_id)
        hints = []
        tax = rec["aktion"] == "vormerken_steuer" or empfehlung.also_tax(rec)
        if tax and task["dokument_id"]:
            tag = f"Steuer {rec['vormerken']['steuerjahr']}"
            token = settings.paperless_token or _session.get("paperless_token", "")   # wie beim Import: auch der Zugang aus der Anmeldung zaehlt
            try:
                if not token:
                    raise RuntimeError("kein Zugang")
                PaperlessClient(settings.paperless_url, token).add_tag(task["dokument_id"], tag)
                hints.append(f"Schlagwort „{tag}“ in Paperless gesetzt.")
            except Exception:   # Paperless nicht erreichbar oder ohne Zugang: Die Vormerkung in BrainManager gilt trotzdem
                hints.append(f"In BrainManager als „{tag}“ vorgemerkt; in Paperless ließ sich das Schlagwort nicht setzen.")
        actions = empfehlung.actions_of(rec)
        in_calendar = "termin" in actions and _enter_event(task_id, rec, body.kalender, hints)
        result = aufgaben.execute(conn, task_id, rec, in_calendar=in_calendar)
        if actions == ["termin"] and in_calendar:
            # Der Termin steht im Kalender; damit ist die Karte erledigt und nicht mehr im Plan.
            # Mit einem To-do oder einem offenen E-Mail-Entwurf bleibt sie als Aufgabe stehen.
            conn.execute("UPDATE aufgabe SET status = 'erledigt' WHERE id = %s", (task_id,))
            conn.commit()
            result["status"] = "erledigt"
        if rec.get("vorgang"):   # deine Bestaetigung der Karte bestaetigt auch den Vorgang
            vorgaenge.assign(conn, task_id, rec["vorgang"], task["kategorie"] or "")
    if "termin" in actions and not in_calendar:
        result["ics"] = f"/api/aufgaben/{task_id}/termin.ics"
    result["hinweis"] = " ".join(hints)
    return result


def _enter_event(task_id: int, rec: dict, wanted: str | None, hints: list[str]) -> bool:
    """Traegt den Termin der Karte in den Kalender ein. False: Es gibt keinen beschreibbaren
    Kalender oder es ging schief; dann bekommst du den Termin als Datei."""
    found, _ = kalender.calendars()
    writable = {cal["id"]: cal["name"] for cal in found if cal["schreibbar"]}
    target = wanted if wanted in writable else kalender.default_target(found)
    if wanted and wanted not in writable:
        hints.append("Der gewählte Kalender ist nicht (mehr) beschreibbar.")
    if not target:
        return False
    uid = f"brainmanager-aufgabe-{task_id}"
    try:
        with connect() as conn:
            before = (conn.execute("SELECT kalender FROM aufgabe WHERE id = %s", (task_id,)).fetchone() or [""])[0]
        if before and before != target:   # diesmal ein anderer Kalender: im alten steht der Termin nicht mehr
            try:
                kalender.remove_event(before, uid)
            except CalendarError:
                hints.append("Im vorher gewählten Kalender ließ sich der alte Termin nicht entfernen.")
        state = kalender.put_event(target, rec["termin"], uid)
    except CalendarError as exc:
        hints.append(f"{exc}. Du bekommst den Termin als Datei.")
        return False
    with connect() as conn:   # merken, wo der Termin steht: fuer "Rueckgaengig" und fuer eine spaetere Aenderung
        conn.execute("UPDATE aufgabe SET kalender = %s WHERE id = %s", (target, task_id))
        conn.commit()
    hints.append(f"Termin in „{writable[target]}“ eingetragen." if state == "neu" else
                 f"Der Termin in „{writable[target]}“ ist auf den neuen Stand gebracht.")
    return True


def _withdraw_event(conn, task_id: int) -> str:
    """Nach "Rueckgaengig": Nimmt den Termin, den die Karte eingetragen hat, wieder aus dem
    Kalender. Gibt einen Satz fuer die Oberflaeche zurueck, leer wenn nichts zu tun war."""
    row = conn.execute("SELECT kalender FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
    if not row or not row[0]:
        return ""
    conn.execute("UPDATE aufgabe SET kalender = '' WHERE id = %s", (task_id,))
    conn.commit()
    try:
        gone = kalender.remove_event(row[0], f"brainmanager-aufgabe-{task_id}")
    except CalendarError as exc:
        return f"Der Termin steht noch im Kalender: {exc}"
    return "Der Termin ist wieder aus dem Kalender genommen." if gone else ""


@app.get("/api/aufgaben/{task_id}/termin.ics")
def tasks_ics(task_id: int, user: str = Depends(login)) -> Response:
    with connect() as conn:
        rec = _task_or_404(conn, task_id)["empfehlung"] or {}
    if not (rec.get("termin") or {}).get("datum"):
        raise HTTPException(404, "Zu dieser Aufgabe gibt es keinen Termin")
    return Response(empfehlung.to_ics(rec["termin"], str(task_id)), media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="termin-{task_id}.ics"'})


@app.get("/api/ki/fortschritt/{token}")
def ai_progress(token: str, user: str = Depends(login)) -> dict:
    """Was die Anfrage mit dieser Kennung gerade tut: liest, denkt nach (mit den letzten Gedanken),
    schreibt. Die Kennung schickt das Chatfenster mit seiner Frage mit."""
    state = fortschritt.read(token)
    if state is None:
        raise HTTPException(404, "Zu dieser Anfrage ist kein Stand bekannt.")
    return state


@app.post("/api/ki/fortschritt/{token}/abbrechen")
def ai_cancel(token: str, user: str = Depends(login)) -> dict:
    """Bricht die laufende Anfrage ab. Ein lokales Modell hoert dann auf zu rechnen."""
    return {"abgebrochen": fortschritt.cancel(token)}


@app.post("/api/aufgaben/{task_id}/frage")
def tasks_question_tracked(task_id: int, message: Message, user: str = Depends(login)) -> dict:
    with fortschritt.track(message.fortschritt):
        return tasks_question(task_id, message, user)


def tasks_question(task_id: int, message: Message, user: str) -> dict:
    """Rueckfrage; die lokale KI kennt das Schreiben, ihren Vorschlag und den Verlauf."""
    question = message.text.strip()[:500]
    if not question:
        raise HTTPException(400, "Leere Frage")
    with connect() as conn:
        task = _task_or_404(conn, task_id)
        brief, text = aufgaben.task_context(conn, task)
        # die Karte kennt nicht nur ihr eigenes Schreiben: Was die Frage im ganzen Archiv findet, geht mit
        found = aufgaben.card_archive(conn, question, task, _search_ollama.embed, always=True)
        conn.commit()
        asked: list[str] = []
        def lookup(request: dict) -> str:   # das Modell schlaegt selbst nach (die Karte rechnet immer lokal)
            asked.extend(nachschlagen.label(request))   # der Hinweis bleibt unter der Antwort stehen, ueber alle Runden
            fortschritt.report("schlaegt", note="Hat in deinen Unterlagen nachgeschlagen: " + ", ".join(asked))
            return api_chat.look_up(request, size, question, condense, condensed)
        ref = f"brief:{task['dokument_id']}" if task.get("dokument_id") else f"mail:{task['eintrag_id']}" if task.get("eintrag_id") else ""
        chosen = chatmodelle.find(api_chat._chat_models(), message.modell) if message.modell else None
        size = nachschlagen.sizes(int(chosen["faehigkeiten"].get("kontext") or 0) if chosen and chosen["ort"] == "lokal" else 0)
        choice = verdichtung.chosen(message.verdichten, "karte")
        condense, condensed = verdichtung.condenses(choice), []
        room = size["card"] - (1900 if found else 400)
        if task.get("dokument_id") and len(text) > room:   # zu langes Schreiben: verdichtet nach der Frage statt abgeschnitten
            with connect() as inner:
                text = nachschlagen.letter(inner, task["dokument_id"], room, question, _search_ollama.embed, condense, condensed) or text
        level = verdichtung.effective(choice, condensed=bool(condensed), question=question, effort=message.aufwand)
        out = empfehlung.discuss(_card_extract(f"aufgaben/{task_id}/frage", message), text, brief,
                                 task["empfehlung"], task["verlauf"], question,
                                 today=date.today(), archive=found, lookup=lookup, ref=ref,
                                 pages=bool(chosen) and chosen["ort"] == "lokal" and api_chat.sees(chosen), sizes=size,
                                 focus=verdichtung.focus_allowed(level),
                                 focus_first=[note["adresse"] for note in condensed] if level == "3" else None)
        out["verdichten"] = {"stufe": level, "gewaehlt": choice, "verdichtet": condensed}
        aufgaben.add_to_history(conn, task_id, "du", question)
        aufgaben.add_to_history(conn, task_id, "ki", out["antwort"])
    return out


@app.post("/api/aufgaben/{task_id}/weitergabe")
def tasks_share_preview(task_id: int, message: Message, user: str = Depends(login)) -> dict:
    """Bereitet den Text fuer eine Online-KI vor: lokal anonymisiert, zur Ansicht. Es wird
    hier nichts gesendet."""
    with connect() as conn:
        task = _task_or_404(conn, task_id)
        if (task["kategorie"] or "Sonstiges") in local_only_categories():
            return {"gesperrt": True, "text": "", "ersetzt": 0,
                    "hinweis": f"Kategorie „{task['kategorie']}“ ist als nur lokal eingestuft."}
        brief, text = aufgaben.task_context(conn, task)
        prompt = empfehlung.cloud_prompt(brief, text, task["empfehlung"], message.text.strip())
        entities = _local_extract(f"aufgaben/{task_id}/anonymisieren")(
            text[:6000], ENTITY_SCHEMA, instruction=ENTITY_INSTRUCTION)
        pseudo = Pseudonyms(aufgaben.load_pseudonyms(conn, task_id))
        safe = pseudo.apply(prompt, entities)
        aufgaben.save_pseudonyms(conn, task_id, pseudo.mapping)
    return {"gesperrt": False, "text": safe, "ersetzt": len(pseudo.mapping),
            "online_bereit": sync_cloud_key(),
            "hinweis": ""}


@app.post("/api/aufgaben/{task_id}/online")
def tasks_ask_online(task_id: int, message: Message, user: str = Depends(login)) -> dict:
    """Sendet GENAU den von dir freigegebenen Text an die Online-KI und setzt in der Antwort
    die Platzhalter lokal wieder ein."""
    approved = message.text.strip()
    if not approved:
        raise HTTPException(400, "Kein Text freigegeben")
    with connect() as conn:
        task = _task_or_404(conn, task_id)
        if (task["kategorie"] or "Sonstiges") in local_only_categories():
            raise HTTPException(403, "Kategorie ist als nur lokal eingestuft")
        if not sync_cloud_key():
            raise HTTPException(409, "Kein Online-Zugang eingerichtet (ANTHROPIC_API_KEY fehlt)")
        try:
            reply = router.chat(approved, data_class=DataClass.CLOUD_ASK, prefer="cloud",
                                cloud_approved=True, source=f"aufgaben/{task_id}/online")
        except ProviderUnavailable as exc:
            raise HTTPException(502, str(exc)) from exc
        reply = Pseudonyms(aufgaben.load_pseudonyms(conn, task_id)).restore(reply)
        aufgaben.add_to_history(conn, task_id, "du", "An die Online-KI gegeben (anonymisiert)")
        aufgaben.add_to_history(conn, task_id, "online", reply)
        # Den Rat gleich als Vorschlag der Karte voreinstellen; das Umformen macht die lokale KI
        brief, text = aufgaben.task_context(conn, task)
        rec = empfehlung.recommend(_local_extract(f"aufgaben/{task_id}/online-uebernehmen"),
                                   text, brief, today=date.today(), advice=reply,
                                   previous=task["empfehlung"])
        aufgaben.save_recommendation(conn, task_id, rec)
        aufgaben.add_to_history(conn, task_id, "ki", "Vorschlag nach dem Rat der Online-KI neu "
                                                       "vorbereitet. Wischen führt ihn aus.")
        return {"antwort": reply, "aufgabe": aufgaben.get_task(conn, task_id)}


@app.post("/api/aufgaben/{task_id}/ueberarbeiten")
def tasks_revise_tracked(task_id: int, message: Message, user: str = Depends(login)) -> dict:
    with fortschritt.track(message.fortschritt):
        return tasks_revise(task_id, message, user)


def tasks_revise(task_id: int, message: Message, user: str) -> dict:
    """Aenderungswunsch: die KI bereitet die Empfehlung mit deinem Hinweis neu vor."""
    wish = message.text.strip()[:3000 if message.rat else 500]
    if not wish:
        raise HTTPException(400, "Leerer Aenderungswunsch")
    with connect() as conn:
        _task_or_404(conn, task_id)
        return aufgaben.revise(conn, _card_extract(f"aufgaben/{task_id}/ueberarbeiten", message), task_id, wish,
                               advice=message.rat, embed=_search_ollama.embed)


# ---- Warteschlange der KI: steht in api_schlange.py und wird am Ende dieser Datei eingebunden ----


# ---- Mail und Kalender: steht in api_mail_kalender.py und wird am Ende dieser Datei eingebunden ----


# ---- Abos, Mitgliedschaften, Vertraege: steht in api_vertraege.py und wird am Ende dieser Datei eingebunden ----


# ---- Kontenverwaltung: Zugaenge der Module in der Oberflaeche pflegen: steht in api_einstellungen.py und wird am Ende dieser Datei eingebunden ----


# ---- Heute, eigene Aufgaben, Suche --------------------------------------------------------

class OwnTask(BaseModel):
    titel: str
    faellig: date | None = None
    geplant: date | None = None
    notiz: str = ""
    vorgang: str = ""
    wiederholung: str = ""


class PlanBody(BaseModel):
    tag: date | None = None


@app.post("/api/aufgaben")
def tasks_create(body: OwnTask, user: str = Depends(login)) -> dict:
    """Eigene Aufgabe anlegen; sie steht sofort im Plan."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            task_id = aufgaben.create_own(conn, body.titel, body.faellig, body.notiz, body.geplant)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if body.vorgang.strip():
            vorgaenge.assign(conn, task_id, body.vorgang)
        if body.wiederholung:
            _thread_errors(lambda: aufgaben.set_repeat(conn, task_id, body.wiederholung))
    return {"id": task_id}


@app.post("/api/aufgaben/{task_id}/ueberspringen")
def tasks_skip(task_id: int, user: str = Depends(login)) -> dict:
    """Legt die Karte ans Ende des Stapels."""
    with connect() as conn:
        try:
            aufgaben.skip(conn, task_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"id": task_id}


class TaskEdit(BaseModel):
    titel: str
    faellig: date | None = None
    geplant: date | None = None
    notiz: str = ""
    wiederholung: str = ""


@app.post("/api/aufgaben/{task_id}/bearbeiten")
def tasks_edit(task_id: int, body: TaskEdit, user: str = Depends(login)) -> dict:
    """Aufgabe von Hand aendern: Titel, Faelligkeit, geplanter Tag, Notiz, Wiederholung."""
    with connect() as conn:
        try:
            aufgaben.edit(conn, task_id, title=body.titel, due=body.faellig, planned=body.geplant,
                          note=body.notiz)
            aufgaben.set_repeat(conn, task_id, body.wiederholung)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return aufgaben.get_task(conn, task_id)


@app.post("/api/aufgaben/{task_id}/stapel")
def tasks_restack(task_id: int, message: Message, user: str = Depends(login)) -> dict:
    """Gibt eine angenommene Aufgabe zurueck in den Stapel. Die lokale KI ueberlegt sich in ihrer
    Warteschlange eine neue Bearbeitung; du entscheidest danach wie bei jeder Karte."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        if _task_or_404(conn, task_id)["id"] in kischlange.active_tasks(conn):
            raise HTTPException(409, "Zu dieser Karte arbeitet die KI schon.")
        aufgaben.restack(conn, task_id, message.text)
        api_schlange._ki_enqueue(conn, task_id, "stapel", Message(text=message.text.strip()[:500]))
    return {"id": task_id, "status": "offen"}


@app.post("/api/aufgaben/{task_id}/planen")
def tasks_plan(task_id: int, body: PlanBody, user: str = Depends(login)) -> dict:
    with connect() as conn:
        try:
            aufgaben.plan(conn, task_id, body.tag)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"id": task_id, "geplant": body.tag.isoformat() if body.tag else None}


@app.get("/api/heute")
def today_view(user: str = Depends(login)) -> dict:
    """Die Startseite: was auf dich wartet, was heute und diese Woche ansteht."""
    today = date.today()
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        vertraege.ensure_schema(conn)
        vertraege.remind_due(conn)
        busy = kischlange.active_tasks(conn)   # was bei der KI liegt, wartet noch nicht auf dich
        waiting = sum(task["id"] not in busy for task in aufgaben.list_tasks(conn, "offen"))
        pending = len(aufgaben.pending_documents(conn)) + len(aufgaben.pending_entries(conn))
        fresh = pending
        pending += len(busy)
        if (fresh or vertraege.unchecked(conn) or _mail_due() or api_sicherung._backup_due()) and not _prepare_state["laeuft"]:
            threading.Thread(target=_prepare_all, daemon=True).start()
        accepted = aufgaben.list_tasks(conn, "angenommen")
        threads = vorgaenge.of_tasks(conn, [task["id"] for task in accepted])
        contracts = vertraege.list_contracts(conn, today)
        thread_hints = len(vorgaenge.suggestions(conn, limit=500, known_only=True))   # nur was zu einem laufenden Vorgang passen koennte
        filed_today, unsure_today = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE coalesce(empfehlung->>'vermutung', '') <> '') "
            "FROM aufgabe WHERE status = 'abgelegt' AND erstellt::date = current_date").fetchone()
        wissen.ensure_schema(conn)
        knowledge = wissen.counts(conn)
        splitwisekarten.ensure_schema(conn)
        payments_open = splitwisekarten.count_open(conn)
        # Fristen aus abgelegten Briefen: auch die der letzten 30 Tage, falls eine unbemerkt verstrichen ist
        letter_due = [f for f in termine.deadlines(conn, (today - timedelta(days=30)).isoformat(), (today + timedelta(days=31)).isoformat(), today)
                      if f["art"] == "brief"]
    groups: dict[str, list] = {"ueberfaellig": [], "heute": [], "woche": [], "spaeter": [],
                               "ohne_tag": []}
    for task in accepted:
        task["vorgaenge"] = threads.get(task["id"], [])
        day = task["geplant"] or task["faellig"]
        key = ("ohne_tag" if not day else "ueberfaellig" if day < today.isoformat()
               else "heute" if day == today.isoformat()
               else "woche" if day <= (today + timedelta(days=7)).isoformat() else "spaeter")
        groups[key].append(task)
    for rows in groups.values():
        rows.sort(key=lambda task: (task["geplant"] or task["faellig"] or "", task["id"]))
    return {"datum": today.isoformat(), "eingang": waiting, "in_vorbereitung": pending, "wartet_sekunden": gpu.waiting(),
            "fehler": _prepare_state["fehler"] or _mail_state["fehler"], **groups,
            "fristen": [c for c in contracts if c["status"] == "aktiv"
                        and c["tage_bis_frist"] is not None and c["tage_bis_frist"] <= 30],
            "brief_fristen": letter_due, "splitwise": payments_open,
            "vertrags_vorschlaege": sum(c["status"] == "vorschlag" for c in contracts),
            "vorgangs_vorschlaege": thread_hints, "abgelegt_heute": filed_today, "abgelegt_unsicher": unsure_today,
            "wissen": knowledge}


def _excerpt(text: str, words: list[str], size: int = 220) -> str:
    """Ein Stueck des Textes rund um das erste Suchwort, in einer Zeile."""
    flat = " ".join((text or "").split())
    at = min((pos for pos in (flat.lower().find(word.lower()) for word in words) if pos >= 0), default=0)
    start = max(0, at - size // 3)
    return ("… " if start else "") + flat[start:start + size] + (" …" if start + size < len(flat) else "")


DOC_TEXT = ("coalesce(d.titel,'') || ' ' || coalesce(d.absender,'') || ' ' || coalesce(d.kurzfassung,'') || ' ' || coalesce(d.dokumenttyp,'') || ' ' || coalesce(d.art_frei,'') "
            "|| ' ' || coalesce((SELECT string_agg(s.text, ' ' ORDER BY s.nr) FROM abschnitt s WHERE s.paperless_id = d.paperless_id), '')")


def _docs_by_syntax(conn, query: suchsprache.Query) -> tuple[list[dict], str]:
    """Briefe zu einer Suche mit Wortfolge, Ausschluss, ODER, * oder Filtern: Bedingungen ueber den ganzen Text, die
    Reihenfolge nach Bedeutung (sofern die lokale KI erreichbar ist), sonst nach Datum."""
    found = suchsprache.where(DOC_TEXT, query, sender="d.absender", year="d.datum", category="d.kategorie", kind="(coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, ''))")
    if found is None:
        return [], ""
    rank, hint = {}, ""
    if query.terms:
        try:
            rank = {d["paperless_id"]: n for n, d in enumerate(search(conn, query.plain, _search_ollama.embed, limit=80, pool=80))}
        except Exception:
            conn.rollback()
            hint = "Die lokale KI ist gerade beschäftigt oder nicht erreichbar; sortiert ist nach Datum statt nach Bedeutung."
    where, params = found
    rows = conn.execute(f"SELECT d.paperless_id, d.titel, d.absender, d.datum, d.kategorie, coalesce(d.kurzfassung, ''), {DOC_TEXT} "
                        f"FROM dokument d WHERE {where} ORDER BY d.datum DESC NULLS LAST LIMIT 300", params).fetchall()
    rows.sort(key=lambda r: rank.get(r[0], len(rank) + 1))   # stabil: ohne Rang bleibt die Datumsfolge
    terms = [term.replace("*", "") for term in query.terms]
    return [{"id": r[0], "titel": r[1], "absender": r[2], "datum": r[3].isoformat() if r[3] else None, "kategorie": r[4],
             "auszug": _excerpt(r[6], terms) if terms else r[5]} for r in rows[:12]], hint


def _rows_where(conn, sql: str, found: tuple[str, list] | None) -> list[tuple]:
    """Fuehrt eine Bereichsabfrage aus; ohne Bedingung (unpassender Filter) bleibt der Bereich leer."""
    if found is None:
        return []
    return conn.execute(sql.format(where=found[0]), found[1]).fetchall()


@app.get("/api/suche")
def app_search(q: str, user: str = Depends(login)) -> dict:
    """Sucht ueber alles: Dokumente, Mails, Aufgaben, Vertraege, Vorgaenge, Notizen und Zahlungen.
    Versteht die Suchsprache (core/suchsprache.py): "Wortfolge", -Ausschluss, ODER, *, absender:, jahr:, kategorie:, art:."""
    query = suchsprache.parse(q.strip()[:300])
    if not query.groups and not query.filtered:
        raise HTTPException(400, "Bitte mindestens zwei Zeichen eingeben")
    words = [term.replace("*", "") for term in query.terms]
    hint = ""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        vertraege.ensure_schema(conn)
        if query.special:
            docs, hint = _docs_by_syntax(conn, query)
        else:
            try:
                docs = [{"id": d["paperless_id"], "titel": d["titel"], "absender": d["absender"],
                         "datum": d["datum"].isoformat() if d["datum"] else None,
                         "kategorie": d["kategorie"], "auszug": d["abschnitt"]}
                        for d in search(conn, query.plain, _search_ollama.embed, limit=12)]
            except Exception:  # lokale KI nicht erreichbar: ohne Bedeutungssuche, nur nach Woertern
                conn.rollback()
                hint = "Die lokale KI ist gerade beschäftigt oder nicht erreichbar; gesucht wurde nur nach den Wörtern selbst."
                where, params = suchsprache.like("coalesce(d.titel,'') || ' ' || coalesce(d.absender,'') || ' ' || coalesce(d.kurzfassung,'')", query)
                docs = [{"id": r[0], "titel": r[1], "absender": r[2],
                         "datum": r[3].isoformat() if r[3] else None, "kategorie": r[4],
                         "auszug": r[5] or ""}
                        for r in conn.execute(
                            "SELECT d.paperless_id, d.titel, d.absender, d.datum, d.kategorie, "
                            f"d.kurzfassung FROM dokument d WHERE {where} ORDER BY d.datum DESC "
                            "NULLS LAST LIMIT 12", params).fetchall()]
        found = suchsprache.where("e.titel || ' ' || e.absender || ' ' || e.text", query, sender="e.absender", year="e.empfangen")
        mails = [{"id": r[4], "titel": r[0], "absender": r[1], "datum": r[2].date().isoformat() if r[2] else None,
                  "auszug": _excerpt(r[3], words) if query.special else r[3][:200]} for r in _rows_where(conn,
            "SELECT e.titel, e.absender, e.empfangen, e.text, e.id FROM eintrag e "
            "WHERE e.modul = 'mail' AND {where} ORDER BY e.empfangen DESC NULLS LAST LIMIT 12", found)]
        # Aufgaben und Karten: auch nach Absender und Titel des Schreibens, aus dem sie stammen.
        # coalesce ist hier Pflicht: Ein einziges leeres Feld machte sonst die ganze Zeile unauffindbar.
        found = suchsprache.where("a.titel || ' ' || coalesce(a.notiz, '') || ' ' || coalesce(a.grund, '') || ' ' || coalesce(d.titel, '') "
                                  "|| ' ' || coalesce(d.absender, '') || ' ' || coalesce(e.titel, '') || ' ' || coalesce(e.absender, '') "
                                  "|| ' ' || array_to_string(a.schlagworte, ' ')", query,
                                  sender="coalesce(d.absender, e.absender)", year="coalesce(d.datum, e.empfangen::date, a.erstellt::date)",
                                  category="d.kategorie", kind="(coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, ''))")
        tasks = [{"id": r[0], "titel": r[1], "status": r[2],
                  "faellig": r[3].isoformat() if r[3] else None, "dokument_id": r[4], "eintrag_id": r[5],
                  "absender": r[6], "schlagworte": list(r[7] or []), "quelle_titel": r[8]} for r in _rows_where(conn,
            "SELECT a.id, a.titel, a.status, a.faellig, a.paperless_id, a.eintrag_id, coalesce(d.absender, e.absender, ''), "
            "a.schlagworte, coalesce(d.titel, e.titel, '') "
            "FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id "
            "WHERE {where} AND a.status <> 'verworfen' ORDER BY a.status = 'offen' DESC, a.id DESC LIMIT 20", found)]
        found = suchsprache.where("v.name || ' ' || v.anbieter || ' ' || v.konto || ' ' || v.notiz", query, sender="v.anbieter")
        contracts = [{"id": r[0], "name": r[1], "anbieter": r[2], "status": r[3]} for r in _rows_where(conn,
            "SELECT v.id, v.name, v.anbieter, v.status FROM vertrag v WHERE {where} ORDER BY lower(v.name) LIMIT 8", found)]
        found = suchsprache.where("v.name || ' ' || v.beschreibung || ' ' || coalesce(x.titel,'') || ' ' || coalesce(x.text,'')", query,
                                  category="v.kategorie")
        threads = [{"id": r[0], "name": r[1], "kategorie": r[2]} for r in _rows_where(conn,
            "SELECT DISTINCT v.id, v.name, v.kategorie FROM vorgang v LEFT JOIN vorgang_eintrag x "
            "ON x.vorgang_id = v.id WHERE {where} ORDER BY v.name LIMIT 8", found)]
        # Notizen: was du selbst in einen Vorgang geschrieben hast (auch Ergebnisse und Termine von Hand)
        found = suchsprache.where("x.titel || ' ' || x.text", query, year="x.datum")
        notes = [{"id": r[0], "adresse": f"notiz:{r[0]}", "vorgang_id": r[1], "vorgang": r[2], "art": r[3], "titel": r[4],
                  "datum": r[6].isoformat() if r[6] else None, "auszug": _excerpt(r[5], words)} for r in _rows_where(conn,
            "SELECT x.id, x.vorgang_id, v.name, x.art, x.titel, x.text, x.datum FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
            "WHERE x.aufgabe_id IS NULL AND x.vertrag_id IS NULL AND {where} ORDER BY coalesce(x.geaendert, x.erstellt) DESC LIMIT 12", found)]
        api_zahlungen._payments(conn)
        found = suchsprache.where(zahlungen.SEARCH_TEXT, query, sender="z.empfaenger", year="z.datum")
        payments = []
        for row in (zahlungen.rows(conn, found[0], tuple(found[1]), "ORDER BY datum DESC, id DESC LIMIT 12") if found else []):
            item = zahlungen.public(row)
            card = conn.execute("SELECT id, stand FROM splitwise_karte WHERE zahlung_id = %s", (row["id"],)).fetchone()
            item["karte"] = {"adresse": f"splitwise:{card[0]}", "stand": card[1]} if card else None
            payments.append(item)
    return {"frage": query.label(), "hinweis": hint, "syntax": query.special, "hilfe": suchsprache.HELP, "dokumente": docs, "mails": mails,
            "aufgaben": tasks, "vertraege": contracts, "vorgaenge": threads, "notizen": notes, "zahlungen": payments}


# ---- Vorgaenge -----------------------------------------------------------------------------

class ThreadBody(BaseModel):
    name: str
    kategorie: str = ""
    beschreibung: str = ""


class ThreadEntry(BaseModel):
    art: str = "notiz"
    titel: str = ""
    text: str = ""
    datum: date | None = None


class AssignBody(BaseModel):
    aufgabe_id: int
    vorgang: str = ""
    ablehnen: bool = False
    vertrag: int | None = None   # statt eines Vorgangs: Das Schreiben gehoert zu diesem Vertrag oder Abo


def _thread_errors(run):
    try:
        return run()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/vorgaenge")
def threads_list(user: str = Depends(login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        # Vorschlaege gibt es nur noch fuer vorhandene, laufende Vorgaenge; die Seite zeigt sie im Vorgang.
        # alt_vorschlaege und klein sind das Angebot zum Aufraeumen: Vorschlaege ohne passenden Vorgang und
        # Vorgaenge, die eher ein Schlagwort sind.
        return {"vorgaenge": vorgaenge.overview(conn), "vorschlaege": vorgaenge.suggestions(conn, limit=500, known_only=True),
                "alt_vorschlaege": len(vorgaenge.stale(conn)), "klein": vorgaenge.small(conn),
                "kategorien": list(api_artefakte.policy_categories())}


@app.post("/api/vorgaenge/alt-vorschlaege/verwerfen")
def threads_decline_stale(user: str = Depends(login)) -> dict:
    """Verwirft alle Vorgangs-Vorschlaege, deren Vorgang es nicht gibt. Die Schreiben bleiben abgelegt."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return {"verworfen": vorgaenge.decline_stale(conn)}


@app.post("/api/vorgaenge/{thread_id}/zu-schlagwort")
def threads_to_tag(thread_id: int, user: str = Depends(login)) -> dict:
    """Macht aus einem Vorgang ein Schlagwort an seinen Schreiben und loescht den Vorgang."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            return vorgaenge.to_tag(conn, thread_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


# ---- Adressen und Verknuepfungen: jedes Artefakt ist ansprechbar und kann an einem anderen haengen: steht in api_artefakte.py und wird am Ende dieser Datei eingebunden ----


# ---- Sicherung der App-Daten: erstellen, taeglich, herunterladen, wiederherstellen: steht in api_sicherung.py und wird am Ende dieser Datei eingebunden ----

def _all_schemas(conn: psycopg.Connection) -> None:
    """Legt jede Tabelle an, die BrainManager kennt, auch die, die sonst erst bei der ersten Nutzung entstehen
    (Zahlungen, Splitwise-Karten, Wissen, Steuer ...). So ueberspringt eine Wiederherstellung, etwa auf einem neuen
    Rechner, keine Tabelle der Sicherung."""
    aufgaben.ensure_schema(conn, force=True)
    vertraege.ensure_schema(conn, force=True)
    steps = [lambda: wissen.ensure_schema(conn, force=True), lambda: importdienst.ensure_schema(conn, force=True)]
    steps += [lambda m=module: m.ensure_schema(conn, force=True) for module in (absender, archiv, protokoll, scanlauf, steuer, umbau, vorgaenge,
                                                                    schlagworte, regeln, zuordnungsregeln, splitwisekarten, gespraeche, abschnitte, arten)]
    for step in steps:
        try:
            step()
        except psycopg.Error:   # eine Tabelle, die hier nicht angelegt werden kann, meldet die Wiederherstellung als uebersprungen
            conn.rollback()


# ---- Zuordnungsregeln: anwenden --------------------------------------------------------------

def _apply_assign_rules(conn, rule_id: int | None = None, include_old: bool = False) -> int:
    """Ordnet zu, was deine Zuordnungsregeln verlangen. Jede Zuordnung steht im Protokoll der Regel; was du danach von
    Hand loest, ordnet die Regel nicht noch einmal zu."""
    done = 0
    for number, source, target in zuordnungsregeln.due(conn, rule_id, include_old):
        try:
            api_artefakte._link(conn, source, target)
            done += 1
        except (ValueError, LookupError):
            conn.rollback()
        zuordnungsregeln.note(conn, number, source)
    return done


class AssignRuleBody(BaseModel):
    absender: str
    name: str = ""
    ziel: str
    regel: str             # aktiv | nicht_fragen | aufheben
    vorhandene: bool = False   # bei "aktiv": auch die bisherigen Schreiben des Absenders gleich zuordnen


# ---- Zahlungen und Splitwise: steht in api_zahlungen.py und wird am Ende dieser Datei eingebunden ----


# ---- Zuordnungsregeln und Vorgaenge: zuordnen, Zeitleiste, Eintraege ------------------------------

@app.get("/api/zuordnungsregeln")
def assign_rules_list(user: str = Depends(login)) -> list[dict]:
    """Deine Regeln, welche Absender von selbst einem Vorgang oder Vertrag zugeordnet werden."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return zuordnungsregeln.all_rules(conn)


@app.post("/api/zuordnungsregeln")
def assign_rules_put(body: AssignRuleBody, user: str = Depends(login)) -> dict:
    with connect() as conn:
        api_vertraege._contracts(conn)
        try:
            rule_id = zuordnungsregeln.put(conn, body.absender, body.name, body.ziel, body.regel)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        done = _apply_assign_rules(conn, rule_id, include_old=True) if rule_id and body.regel == "aktiv" and body.vorhandene else 0
    return {"ok": True, "id": rule_id, "zugeordnet": done}


@app.post("/api/vorgaenge/zuordnen")
def threads_assign(body: AssignBody, user: str = Depends(login)) -> dict:
    """Haengt eine Karte an einen Vorgang oder lehnt den Vorschlag der KI ab."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        task = _task_or_404(conn, body.aufgabe_id)
        if body.vertrag is not None:
            # Das Schreiben haengt kuenftig am Vertrag; der Vorschlag fuer einen Vorgang ist damit erledigt.
            kind, ref = ("dokument", task["dokument_id"]) if task["dokument_id"] else ("eintrag", task["eintrag_id"])
            if not ref:
                raise HTTPException(400, "Zu dieser Aufgabe gibt es kein Schreiben, das an einem Vertrag hängen könnte.")
            api_vertraege._contracts(conn)
            try:
                out = vertraege.attach(conn, kind, ref, body.vertrag)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            if (task["empfehlung"] or {}).get("vorgang"):
                vorgaenge.decline_suggestion(conn, body.aufgabe_id)
            return {"aufgabe_id": body.aufgabe_id, "vorgang_id": None, "vertrag_id": out["vertrag_id"], "vertrag": out["name"],
                    "regel_frage": zuordnungsregeln.question_after(conn, f"aufgabe:{body.aufgabe_id}", f"vertrag:{out['vertrag_id']}")}
        if body.ablehnen:
            vorgaenge.decline_suggestion(conn, body.aufgabe_id)
            return {"aufgabe_id": body.aufgabe_id, "vorgang_id": None}
        thread_id = vorgaenge.assign(conn, body.aufgabe_id, body.vorgang, task["kategorie"] or "")
        if thread_id is None:
            raise HTTPException(400, "Der Name des Vorgangs fehlt")
        question = zuordnungsregeln.question_after(conn, f"aufgabe:{body.aufgabe_id}", f"vorgang:{thread_id}")
    return {"aufgabe_id": body.aufgabe_id, "vorgang_id": thread_id, "regel_frage": question}


@app.delete("/api/vorgaenge/eintrag/{entry_id}")
def threads_entry_remove(entry_id: int, user: str = Depends(login)) -> dict:
    with connect() as conn:
        _thread_errors(lambda: vorgaenge.remove_entry(conn, entry_id))
    return {"id": entry_id}


@app.get("/api/vorgaenge/{thread_id:int}")
def threads_timeline(thread_id: int, q: str = "", user: str = Depends(login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        data = _thread_errors(lambda: vorgaenge.timeline(conn, thread_id, q))
        data["offen"] = vorgaenge.open_tasks(conn, thread_id)   # Aufgaben und Fristen, oben im Vorgang
        api_artefakte._task_goals(conn, data["offen"])
        # was zu diesem Vorgang passen koennte, steht hier und nicht als Stapel auf der Startseite
        data["vorschlaege"] = [hint for hint in vorgaenge.suggestions(conn, limit=500, known_only=True) if hint["vorgang_id"] == thread_id]
        return data


@app.post("/api/vorgaenge/{thread_id:int}")
def threads_update(thread_id: int, body: dict, user: str = Depends(login)) -> dict:
    with connect() as conn:
        _thread_errors(lambda: vorgaenge.update(conn, thread_id, body))
    return {"id": thread_id}


@app.delete("/api/vorgaenge/{thread_id:int}")
def threads_delete(thread_id: int, user: str = Depends(login)) -> dict:
    with connect() as conn:
        _thread_errors(lambda: vorgaenge.delete(conn, thread_id))
    return {"id": thread_id}


@app.post("/api/vorgaenge/{thread_id}/eintrag")
def threads_entry_add(thread_id: int, body: ThreadEntry, user: str = Depends(login)) -> dict:
    """Notiz, Ergebnis oder Termin von Hand in die Zeitleiste eintragen."""
    with connect() as conn:
        entry_id = _thread_errors(lambda: vorgaenge.add_entry(
            conn, thread_id, body.art, body.titel, body.text, body.datum))
        found = api_notizen.mentions(conn, entry_id)   # Adressen im Text werden zu Verweisen
    return {"id": entry_id, "adresse": adressen.make("notiz", entry_id), **found}


# ---- Sicht fuer Cloud-KI: Vorgaenge, Aufgaben, Vertraege (je nach Freigabe): steht in api_cloud.py und wird am Ende dieser Datei eingebunden ----


# ---- Wissen: steht in api_wissen.py und wird am Ende dieser Datei eingebunden ----


# ---- Kategorien ----------------------------------------------------------------------------

class CategoryBody(BaseModel):
    name: str
    beschreibung: str = ""


@app.get("/api/kategorien")
def categories_list(user: str = Depends(login)) -> list[dict]:
    from .core import kategorien
    own, locked = kategorien.custom_names(), local_only_categories()
    return [{"name": name, "beschreibung": text, "eigen": name in own, "gesperrt": name in locked}
            for name, text in kategorien.described()]


@app.post("/api/kategorien")
def categories_add(body: CategoryBody, user: str = Depends(login)) -> dict:
    """Eigene Kategorie anlegen. Sie ist fuer Claude gesperrt, bis du sie freigibst."""
    from .core import kategorien
    try:
        return kategorien.add(body.name, body.beschreibung)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/kategorien/{name}")
def categories_remove(name: str, user: str = Depends(login)) -> dict:
    """Entfernt eine eigene Kategorie, solange kein Dokument und kein Vorgang sie nutzt."""
    from .core import kategorien
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        used = conn.execute("SELECT (SELECT count(*) FROM dokument WHERE kategorie = %s) + "
                            "(SELECT count(*) FROM vorgang WHERE kategorie = %s)",
                            (name, name)).fetchone()[0]
    if used:
        raise HTTPException(409, f"„{name}“ wird noch von {used} Dokumenten oder Vorgängen genutzt")
    try:
        kategorien.remove(name)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"name": name}


# ---- Wiederholung, Vertrag am Vorgang, Dokument korrigieren --------------------------------

class RepeatBody(BaseModel):
    turnus: str = ""


class NameBody(BaseModel):
    vorgang: str


class DocumentFix(BaseModel):
    titel: str | None = None
    kategorie: str | None = None
    art: str | None = None   # eine der festen Arten (core/arten.py)


@app.get("/api/dokument/{doc_id}/korrektur")
def document_fix_options(doc_id: int, user: str = Depends(login)) -> dict:
    """Was "Korrigieren" zeigt: die feste Art des Dokuments, seine genaue Bezeichnung und die Auswahl."""
    with connect() as conn:
        row = conn.execute("SELECT coalesce(dokumenttyp, ''), coalesce(art_frei, '') FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Dokument nicht gefunden")
    return {"art": row[0], "art_frei": row[1], "arten": [{"name": name, "erklaerung": text} for name, text in arten.ARTEN.items()]}


@app.post("/api/aufgaben/{task_id}/wiederholung")
def tasks_repeat(task_id: int, body: RepeatBody, user: str = Depends(login)) -> dict:
    """Legt fest, dass sich die Aufgabe wiederholt (leer: nicht mehr). Nach dem Erledigen
    entsteht die naechste von selbst."""
    with connect() as conn:
        _thread_errors(lambda: aufgaben.set_repeat(conn, task_id, body.turnus))
    return {"id": task_id, "wiederholung": body.turnus}


@app.post("/api/vertraege/{contract_id}/vorgang")
def contracts_thread(contract_id: int, body: NameBody, user: str = Depends(login)) -> dict:
    with connect() as conn:
        api_vertraege._contracts(conn)
        row = conn.execute("SELECT name FROM vertrag WHERE id = %s", (contract_id,)).fetchone()
        if not row:
            raise HTTPException(404, f"Vertrag {contract_id} nicht gefunden")
        thread_id = vorgaenge.assign_contract(conn, contract_id, row[0], body.vorgang)
        if thread_id is None:
            raise HTTPException(400, "Der Name des Vorgangs fehlt")
    return {"id": contract_id, "vorgang_id": thread_id}


@app.post("/api/dokument/{doc_id}")
def document_fix(doc_id: int, body: DocumentFix, user: str = Depends(login)) -> dict:
    """Korrigiert Titel, Kategorie und/oder Art eines Dokuments, in BrainManager und in Paperless."""
    title = (body.titel or "").strip()[:200] or None
    category = (body.kategorie or "").strip() or None
    kind = (body.art or "").strip() or None
    if category and category not in api_artefakte.policy_categories():
        raise HTTPException(400, f"Unbekannte Kategorie: {category}")
    if kind and kind not in arten.ARTEN:
        raise HTTPException(400, f"Unbekannte Art: {kind}")
    if not (title or category or kind):
        raise HTTPException(400, "Nichts zu ändern")
    with connect() as conn:
        row = conn.execute(
            "UPDATE dokument SET titel = coalesce(%s, titel), kategorie = coalesce(%s, kategorie), dokumenttyp = coalesce(%s, dokumenttyp), "
            "aktualisiert = now() WHERE paperless_id = %s RETURNING titel, kategorie, dokumenttyp",
            (title, category, kind, doc_id)).fetchone()
        if not row:
            raise HTTPException(404, "Dokument nicht gefunden")
        conn.commit()
    hint = ""
    if settings.paperless_token:
        try:
            PaperlessClient(settings.paperless_url, settings.paperless_token).correct(
                doc_id, title, category, kind)
        except Exception as exc:  # die Korrektur gilt hier trotzdem; Paperless holt man nach
            hint = f"In BrainManager korrigiert; Paperless hat die Änderung nicht angenommen ({exc})."[:300]
    else:
        hint = "In BrainManager korrigiert; kein Paperless-Zugang eingerichtet."
    return {"id": doc_id, "titel": row[0], "kategorie": row[1], "art": row[2], "hinweis": hint}


# ---- Auftrag an die KI: steht in api_chat.py und wird am Ende dieser Datei eingebunden ----

def _embed_or_none():
    """Vektoren fuer die Wissenssuche; ohne erreichbare lokale KI zaehlen nur die Woerter."""
    return ollama.embed


# ---- Steuerunterlagen je Jahr: steht in api_steuer.py und wird am Ende dieser Datei eingebunden ----


# ---- Import: Ordner uebernehmen, hochladen, vom Handy teilen: steht in api_import.py und wird am Ende dieser Datei eingebunden ----


# ---- App-Huelle und Start des Dienstes: Manifest, Symbole, was beim Start laeuft --------------

MANIFEST = {
    "name": "BrainManager", "short_name": "BrainManager", "lang": "de", "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#F4F6F9", "theme_color": "#F4F6F9",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}],
    "share_target": {"action": "/api/import/geteilt", "method": "POST", "enctype": "multipart/form-data",
                     "params": {"title": "title", "text": "text", "url": "url",
                                "files": [{"name": "dateien", "accept": ["application/pdf", "image/*"]}]}},
}


@app.get("/manifest.webmanifest")
def web_manifest() -> JSONResponse:
    """Macht BrainManager auf dem Handy installierbar. Enthaelt nichts Persoenliches."""
    return JSONResponse(MANIFEST, media_type="application/manifest+json")


@app.get("/icon-{size}.png")
def web_icon(size: int) -> Response:
    if size not in (180, 192, 512):
        raise HTTPException(404, "Diese Größe gibt es nicht.")
    import io
    from PIL import Image, ImageDraw
    unit = size / 100
    image = Image.new("RGB", (size, size), "#0B8F7A")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([30 * unit, 22 * unit, 70 * unit, 78 * unit], radius=5 * unit, fill="#FFFFFF")   # ein Blatt
    for row in (38, 50, 62):
        draw.rounded_rectangle([38 * unit, row * unit, (62 if row < 62 else 52) * unit, (row + 4) * unit], radius=2 * unit, fill="#0B8F7A")
    out = io.BytesIO()
    image.save(out, format="PNG")
    return Response(out.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.on_event("startup")
def _watch_graphics_card() -> None:
    """Der Aufraeumer entlaedt die grossen Modelle, wenn ihre Zeit um ist (ai/grafikkarte.py)."""
    gpu.watch()


@app.on_event("startup")
def _secure_accounts() -> None:
    """Gibt es einen Schluessel in der .env, liegt die Datei mit den Zugangsdaten ab jetzt verschluesselt da."""
    try:
        if konten.secure():
            log.info("Zugangsdaten verschluesselt abgelegt")
    except Exception:
        log.exception("Zugangsdaten konnten nicht verschluesselt werden; die Datei bleibt, wie sie war")


@app.on_event("startup")
def _prepare_database() -> None:
    """Legt alle Tabellen an, bevor die erste Anfrage kommt (core/tabellen.py). Anfragen aendern danach keine
    Tabellen mehr: Zwei, die es gleichzeitig taeten, kaemen sich in die Quere."""
    try:
        with connect() as conn:
            _all_schemas(conn)   # jede Tabelle, auch die, die frueher erst bei der ersten Nutzung entstand
            schlagworte.backfill(conn)   # schon abgelegte Mails bekommen einmalig ihre automatischen Schlagworte
            steckbrief.tidy_kinds(conn)   # Nummern aus der Art schon abgelegter Schreiben (gibt es danach nicht mehr: kostet nichts)
            einstellungen.drop_obsolete()   # Einstellungen ohne Wirkung (ki.lesemodell)
            scanlauf.interrupted(conn)   # ein Scan, der beim Neustart lief, kann nicht weiterlaufen
        api_import._import_state["schema"] = True
    except Exception:
        pass   # Datenbank noch nicht da: dann legt die erste Anfrage an, wie bisher


def _resume_import() -> None:
    """Nach einem Neustart: angefangene Laeufe fortsetzen (braucht den Paperless-Zugang aus der .env)."""
    time.sleep(8)
    try:
        if not settings.paperless_token:
            return
        with connect() as conn:
            importdienst.ensure_schema(conn)
            work = importdienst.has_work(conn)
        if work:
            api_import._kick_import()
    except Exception:
        pass   # Datenbank noch nicht da: der naechste Aufruf der Import-Seite stoesst es an


threading.Thread(target=_resume_import, daemon=True).start()


def _resume_queue() -> None:
    """Auftraege an die KI, die beim Neustart warteten oder mittendrin waren, laufen weiter."""
    time.sleep(12)
    try:
        with connect() as conn:
            aufgaben.ensure_schema(conn)
            work = kischlange.waiting(conn)
        if work:
            api_schlange._ki_kick()
    except Exception:
        pass   # Datenbank noch nicht da: die naechste Abfrage der Schlange stoesst es an


threading.Thread(target=_resume_queue, daemon=True).start()


def _mail_ticker() -> None:
    """Holt neue Mails auch dann, wenn die Oberflaeche gerade nicht offen ist."""
    time.sleep(45)
    while True:
        try:
            api_einstellungen._remind_tick()   # taegliche Erinnerung per Mail ab 8 Uhr (nur mit deinem Schalter)
        except Exception:
            pass
        try:
            if _mail_due() and not _prepare_state["laeuft"]:
                _prepare_all()
        except Exception:
            pass
        time.sleep(20)


threading.Thread(target=_mail_ticker, daemon=True).start()


# ---- Teile der Schnittstelle (je Bereich eine Datei) -------------------------------------------
# Jeder Teil meldet seine Endpunkte an der App oben an und holt sich, was er vom Kern braucht, ueber kern.<name>.
# Die Reihenfolge ist die, in der die Endpunkte angemeldet werden (tests/ablauf/routen.py prueft, dass keiner einen anderen abfaengt).
from . import (api_schlange, api_mail_kalender, api_vertraege, api_einstellungen, api_artefakte, api_sicherung,   # noqa: E402,F401
               api_zahlungen, api_cloud, api_wissen, api_chat, api_steuer, api_import, api_notizen)
