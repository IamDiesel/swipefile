"""Dokumente aus Paperless-ngx lesen.

Uebergangsloesung ohne API-Token: liest ueber die Verwaltungskonsole im Container.
Sobald ein API-Token eingerichtet ist, ersetzt die REST-API diesen Weg und erlaubt
auch das Zurueckschreiben von Titel, Schlagworten und Feldern.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import httpx

from .steckbrief import Steckbrief

MARK = "BMJSON"
LIST_CODE = (
    "import json\n"
    "from documents.models import Document\n"
    "for d in Document.objects.order_by('id'):\n"
    f"    print('{MARK}' + json.dumps({{'id': d.id, 'datei': d.original_filename, "
    "'seiten': d.page_count, 'text': d.content}))\n"
)


@dataclass
class PaperlessDocument:
    id: int
    datei: str
    seiten: int | None
    text: str


def list_documents(compose_dir: Path) -> list[PaperlessDocument]:
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "paperless", "python3", "manage.py", "shell",
         "-c", LIST_CODE],
        cwd=compose_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"Paperless nicht lesbar: {result.stderr[-400:]}")
    return [PaperlessDocument(**json.loads(line[len(MARK):]))
            for line in result.stdout.splitlines() if line.startswith(MARK)]


def consume_now(compose_dir: Path) -> None:
    """Stoesst die Uebernahme des Eingangsordners sofort an.

    Der Ordner liegt auf einem Windows-Laufwerk; Paperless bekommt dort keine
    Dateiereignisse mit, deshalb wird nach jeder Uebergabe ausdruecklich ausgeloest.
    """
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "paperless", "python3", "manage.py",
         "document_consumer", "--oneshot"],
        cwd=compose_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"Paperless-Uebernahme fehlgeschlagen: {result.stderr[-400:]}")


def parse_task(payload) -> dict | None:
    """Liest den Stand eines Einlese-Auftrags aus der Antwort von Paperless. Versteht die
    aeltere Form (Liste, Status in Grossbuchstaben) und die neuere (Seiten, result_data).
    Ergebnis: {"stand": wartet|fertig|fehler, "dokument": id, "doppelt": id, "meldung": text}."""
    items = payload.get("results", []) if isinstance(payload, dict) else payload
    if not items:
        return None
    item = items[0]
    data = item.get("result_data") or {}
    status = str(item.get("status") or "").lower()
    ids = item.get("related_document_ids") or []
    document = item.get("related_document") or data.get("document_id") or (ids[0] if ids else None)
    duplicates = item.get("duplicate_documents") or []
    duplicate = data.get("duplicate_of") or (duplicates[0].get("id") if duplicates else None)
    message = str(item.get("result") or data.get("reason") or data.get("error_message") or "")
    if duplicate is None and "duplicate" in message.lower():
        found = re.search(r"#(\d+)", message)
        duplicate = int(found.group(1)) if found else 0
    if status == "success" and duplicate is None:
        return {"stand": "fertig", "dokument": int(document) if document else None, "doppelt": None, "meldung": message}
    if status in ("failure", "revoked") or duplicate is not None:
        return {"stand": "fehler", "dokument": None, "doppelt": duplicate, "meldung": message}
    return {"stand": "wartet", "dokument": None, "doppelt": None, "meldung": ""}


def safe_name(value: str, limit: int = 60) -> str:
    """Macht aus einem Feld einen Namen, der als Ordner- und Dateiname taugt."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', " ", value)
    return " ".join(cleaned.split())[:limit].strip(" .") or "Unbekannt"


class PaperlessClient:
    """REST-API des lokalen Paperless-ngx. Schreibt Steckbriefe als Metadaten zurueck."""

    # Lesbare Ablage: Jahr/Kategorie/Datum_Absender_Titel.pdf
    PATH_TEMPLATES = (
        "{{{{ created_year }}}}/{category}/{{{{ created }}}}_{{{{ correspondent }}}}_{{{{ title }}}}",
        "{{created_year}}/{category}/{{created}}_{{correspondent}}_{{title}}",  # aeltere Versionen
    )

    def __init__(self, url: str, token: str, timeout: float = 30.0):
        self._http = httpx.Client(
            base_url=url.rstrip("/") + "/api", timeout=timeout,
            headers={"Authorization": f"Token {token}", "Accept": "application/json"})
        self._cache: dict[tuple[str, str], int] = {}

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        response = self._http.request(method, path, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"Paperless {method} {path}: HTTP {response.status_code} "
                               f"{response.text[:200]}")
        return response

    def documents(self) -> list[PaperlessDocument]:
        found, path = [], "/documents/?page_size=100&ordering=id"
        while path:
            page = self._request("GET", path).json()
            found += [PaperlessDocument(d["id"], d.get("original_file_name") or "",
                                        d.get("page_count"), d.get("content") or "")
                      for d in page["results"]]
            path = (page.get("next") or "").split("/api", 1)[-1] if page.get("next") else ""
        return found

    def document(self, doc_id: int) -> PaperlessDocument:
        d = self._request("GET", f"/documents/{doc_id}/").json()
        return PaperlessDocument(d["id"], d.get("original_file_name") or "", d.get("page_count"),
                                 d.get("content") or "")

    def names(self) -> dict[str, int]:
        """Dateiname -> Dokumentnummer fuer alles im Archiv (ohne die Texte zu laden)."""
        found, path = {}, "/documents/?page_size=500&ordering=id&fields=id,original_file_name"
        while path:
            page = self._request("GET", path).json()
            for d in page["results"]:
                if d.get("original_file_name"):
                    found[d["original_file_name"]] = d["id"]
            path = (page.get("next") or "").split("/api", 1)[-1] if page.get("next") else ""
        return found

    def count(self) -> int:
        return int(self._request("GET", "/documents/", params={"page_size": 1}).json().get("count", 0))

    def upload(self, name: str, data: bytes) -> str:
        """Uebergibt eine Datei zum Einlesen. Gibt die Kennung des Auftrags zurueck, unter der
        task() spaeter meldet, was daraus geworden ist."""
        reply = self._request("POST", "/documents/post_document/", files={"document": (name, data)},
                              timeout=180)
        out = reply.json()
        return out if isinstance(out, str) else str(out.get("task_id") or "")

    def task(self, task_id: str) -> dict | None:
        """Stand eines Einlese-Auftrags, None solange Paperless ihn noch nicht kennt."""
        reply = self._request("GET", "/tasks/", params={"task_id": task_id},
                              headers={"Accept": "application/json; version=9"})
        return parse_task(reply.json())

    def _ensure(self, kind: str, name: str, extra: dict | None = None) -> int:
        """Holt die ID eines Eintrags (Absender, Typ, Schlagwort, Ablagepfad), legt ihn sonst an."""
        key = (kind, name.lower())
        if key in self._cache:
            return self._cache[key]
        hits = self._request("GET", f"/{kind}/", params={"name__iexact": name}).json()["results"]
        if hits:
            self._cache[key] = hits[0]["id"]
        else:
            created = self._request("POST", f"/{kind}/", json={"name": name, **(extra or {})})
            self._cache[key] = created.json()["id"]
        return self._cache[key]

    def _storage_path(self, category: str) -> int:
        key = ("storage_paths", category.lower())
        if key in self._cache:
            return self._cache[key]
        hits = self._request("GET", "/storage_paths/",
                             params={"name__iexact": category}).json()["results"]
        if hits:
            self._cache[key] = hits[0]["id"]
            return hits[0]["id"]
        error = ""
        for template in self.PATH_TEMPLATES:
            reply = self._http.post("/storage_paths/", json={
                "name": category, "path": template.format(category=category)})
            if reply.status_code < 400:
                self._cache[key] = reply.json()["id"]
                return self._cache[key]
            error = reply.text[:200]
        raise RuntimeError(f"Ablagepfad fuer {category} nicht anlegbar: {error}")

    def write_back(self, doc_id: int, brief: Steckbrief) -> None:
        tags = [self._ensure("tags", safe_name(tag, 40)) for tag in brief.schlagworte if tag.strip()]
        payload: dict = {
            "title": safe_name(brief.titel, 120),
            "tags": tags,
            "storage_path": self._storage_path(brief.kategorie),
        }
        if brief.absender:
            payload["correspondent"] = self._ensure("correspondents", safe_name(brief.absender))
        if brief.dokumenttyp:
            payload["document_type"] = self._ensure("document_types",
                                                    safe_name(brief.dokumenttyp, 40))
        if brief.datum:
            payload["created"] = brief.datum.isoformat()
        self._request("PATCH", f"/documents/{doc_id}/", json=payload)

    def correct(self, doc_id: int, title: str | None = None, category: str | None = None, kind: str | None = None) -> None:
        """Uebernimmt eine Korrektur aus BrainManager: Titel, Kategorie (Ablagepfad) und/oder Art (Dokumenttyp)."""
        payload: dict = {}
        if kind:
            payload["document_type"] = self._ensure("document_types", safe_name(kind, 40))
        if title:
            payload["title"] = safe_name(title, 120)
        if category:
            payload["storage_path"] = self._storage_path(category)
        if payload:
            self._request("PATCH", f"/documents/{doc_id}/", json=payload)

    def set_correspondent(self, doc_id: int, name: str) -> None:
        self._request("PATCH", f"/documents/{doc_id}/",
                      json={"correspondent": self._ensure("correspondents", safe_name(name))})

    def drop_correspondent_if_unused(self, name: str) -> bool:
        """Entfernt einen Absender-Eintrag nur, wenn kein Dokument mehr daran haengt."""
        hits = self._request("GET", "/correspondents/",
                             params={"name__iexact": safe_name(name)}).json()["results"]
        if not hits or hits[0].get("document_count", 1) != 0:
            return False
        self._request("DELETE", f"/correspondents/{hits[0]['id']}/")
        self._cache.pop(("correspondents", safe_name(name).lower()), None)
        return True

    def download(self, doc_id: int) -> bytes:
        """Die Datei eines Dokuments, wie Paperless sie archiviert hat (PDF mit Textebene)."""
        return self._request("GET", f"/documents/{doc_id}/download/", timeout=120).content

    def delete(self, doc_id: int) -> None:
        """Nimmt ein Dokument aus dem Archiv. Paperless legt es in seinen Papierkorb; von dort
        laesst es sich eine Zeit lang zurueckholen. Ein Dokument, das es nicht mehr gibt, ist kein Fehler."""
        response = self._http.request("DELETE", f"/documents/{doc_id}/")
        if response.status_code >= 400 and response.status_code != 404:
            raise RuntimeError(f"Paperless DELETE /documents/{doc_id}/: HTTP {response.status_code} {response.text[:200]}")

    def add_note(self, doc_id: int, text: str) -> None:
        """Haengt einen Vermerk an ein Dokument (in Paperless unter „Notizen“)."""
        self._request("POST", f"/documents/{doc_id}/notes/", json={"note": text[:2000]})

    def add_tag(self, doc_id: int, name: str) -> None:
        """Setzt ein Schlagwort zusaetzlich zu den vorhandenen."""
        tag = self._ensure("tags", safe_name(name, 40))
        current = self._request("GET", f"/documents/{doc_id}/").json().get("tags", [])
        if tag not in current:
            self._request("PATCH", f"/documents/{doc_id}/", json={"tags": [*current, tag]})
