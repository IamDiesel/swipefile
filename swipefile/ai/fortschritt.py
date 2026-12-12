"""Was eine laufende KI-Anfrage gerade tut, fuer die Anzeige in den Chatfenstern.

Die Oberflaeche schickt mit ihrer Frage eine Kennung mit und fragt waehrenddessen nach dem Stand:
liest das Modell noch, denkt es nach (mit den letzten Gedanken), schreibt es schon? Ueber dieselbe
Kennung laesst sich die Anfrage abbrechen. Alles bleibt im Arbeitsspeicher dieses Dienstes und
verfaellt nach einer Viertelstunde; gespeichert wird nichts.
"""

from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,48}$")
KEEP_SECONDS = 900
TAIL = 280   # so viele Zeichen der letzten Gedanken sieht die Oberflaeche

_lock = threading.Lock()
_runs: dict[str, dict[str, Any]] = {}
_local = threading.local()


class Cancelled(Exception):
    """Du hast die Anfrage abgebrochen."""


@contextmanager
def track(token: str | None) -> Iterator[None]:
    """Alles, was in diesem Block (und in diesem Thread) an die KI geht, meldet seinen Stand
    unter der Kennung. Ohne brauchbare Kennung passiert nichts."""
    if not token or not TOKEN.match(token):
        yield
        return
    now = time.time()
    with _lock:
        for key in [key for key, run in _runs.items() if now - run["geaendert"] > KEEP_SECONDS]:
            del _runs[key]
        _runs[token] = {"phase": "start", "beginn": now, "geaendert": now, "modell": "", "denken": "", "denkzeichen": 0,
                        "zeichen": 0, "hinweis": "", "abbrechen": False, "fertig": False}
    _local.token = token
    try:
        yield
    finally:
        _local.token = None
        with _lock:
            if token in _runs:
                _runs[token].update(fertig=True, geaendert=time.time())


def active() -> bool:
    return getattr(_local, "token", None) is not None


def report(phase: str | None = None, *, model: str | None = None, thinking: str = "", written: int = 0,
           note: str | None = None) -> None:
    """Meldet den Stand der Anfrage dieses Threads. thinking: neu dazugekommene Gedanken;
    written: neu geschriebene Zeichen der Antwort; note: ein Satz, der auch nach der Antwort stehen bleibt."""
    token = getattr(_local, "token", None)
    if token is None:
        return
    with _lock:
        run = _runs.get(token)
        if run is None:
            return
        if phase:
            run["phase"] = phase
        if model:
            run["modell"] = model
        if thinking:
            run["denkzeichen"] += len(thinking)
            run["denken"] = (run["denken"] + thinking)[-TAIL * 2:]
        if written:
            run["zeichen"] += written
        if note is not None:
            run["hinweis"] = note
        run["geaendert"] = time.time()


def cancelled() -> bool:
    token = getattr(_local, "token", None)
    if token is None:
        return False
    with _lock:
        return bool(_runs.get(token, {}).get("abbrechen"))


def cancel(token: str) -> bool:
    with _lock:
        run = _runs.get(token)
        if run is None or run["fertig"]:
            return False
        run["abbrechen"] = True
        return True


def read(token: str) -> dict[str, Any] | None:
    with _lock:
        run = _runs.get(token)
        if run is None:
            return None
        tail = " ".join(run["denken"].split())[-TAIL:]
        return {"phase": run["phase"], "sekunden": round(time.time() - run["beginn"]), "modell": run["modell"],
                "denken": tail, "denkzeichen": run["denkzeichen"], "zeichen": run["zeichen"], "hinweis": run["hinweis"],
                "fertig": run["fertig"], "abgebrochen": run["abbrechen"]}
