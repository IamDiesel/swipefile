"""Prueft, ob eine schreibende Anfrage von der App selbst kommt, und begrenzt ihre Groesse.

Der Browser schickt die Anmeldung bei jeder Anfrage an die App mit, auch wenn eine fremde Seite
sie ausloest. Deshalb nimmt die App aendernde Anfragen nur an, wenn sie von ihrer eigenen Seite
stammen. Programme ohne Browser (der MCP-Server, Skripte) senden keine Herkunft und sind nicht
betroffen; sie brauchen ohnehin die Zugangsdaten.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

UNSAFE = ("POST", "PUT", "PATCH", "DELETE")
SHARE_TARGET = "/api/import/geteilt"     # das Teilen-Ziel: Der Browser selbst schickt die Datei, teils ohne Herkunft
UPLOADS = ("/api/import/dateien", SHARE_TARGET, "/api/scan/datei")   # Dateien: eigene Grenzen beim Lesen
WITH_IMAGES = ("/api/chat", "/api/auftrag")                           # Anfragen, die Bilder tragen duerfen
IMAGE_ENDINGS = ("/frage", "/online", "/ueberarbeiten", "/weitergabe", "/stapel")
JSON_LIMIT = 1024 * 1024
IMAGE_LIMIT = 30 * 1024 * 1024
FOREIGN = "Diese Anfrage kam nicht von BrainManager selbst und wurde abgelehnt."
TOO_LARGE = "Die Anfrage ist zu groß."


def _hosts(headers: Mapping[str, str]) -> set[str]:
    """Unter welchen Namen die App gerade angesprochen wird (auch hinter einem Proxy)."""
    own = {headers.get("host", ""), headers.get("x-forwarded-host", "")}
    own.update(urlsplit(item.strip()).netloc or item.strip() for item in os.environ.get("BM_ALLOWED_ORIGINS", "").split(","))
    return {name.lower() for name in own if name}


def check(method: str, path: str, headers: Mapping[str, str]) -> tuple[int, str] | None:
    """None: Die Anfrage darf weiter. Sonst (Statuscode, Meldung). `headers` mit klein
    geschriebenen Namen, wie Starlette sie liefert."""
    if method.upper() not in UNSAFE:
        return None
    origin = headers.get("origin", "").strip()
    if origin:
        if origin == "null":   # undurchsichtige Herkunft (z. B. eingebettete Seite): nur beim Teilen-Ziel
            if path != SHARE_TARGET:
                return 403, FOREIGN
        elif urlsplit(origin).netloc.lower() not in _hosts(headers):
            return 403, FOREIGN
    elif headers.get("sec-fetch-site", "").lower() == "cross-site":
        return 403, FOREIGN
    if not path.startswith(UPLOADS):
        limit = IMAGE_LIMIT if path in WITH_IMAGES or path.endswith(IMAGE_ENDINGS) else JSON_LIMIT
        length = headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            return 413, TOO_LARGE
    return None
