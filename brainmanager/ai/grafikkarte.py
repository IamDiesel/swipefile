"""Eine Grafikkarte, mehrere lokale Modelle: Es rechnet immer nur eines.

Ollama und die llama.cpp-Server wissen nichts voneinander. Laedt einer sein Modell, waehrend der
andere die Karte noch belegt, landet es im Arbeitsspeicher und rechnet um ein Vielfaches langsamer.
Deshalb geht jede groessere lokale Anfrage hier durch: Sie wartet, bis die laufende fertig ist,
laesst die jeweils anderen ihr Modell entladen und rechnet dann allein.

Das Gespraech hat Vorrang. Nach einer Antwort bleibt sein Modell eine einstellbare Zeit geladen
(Einstellung READY_SETTING): Hintergrundarbeit, die ein anderes Modell braeuchte (Mails lesen,
Vertraege erkennen), wartet so lange, statt es zu verdraengen; die naechste Frage muss dann nicht
erst wieder laden. Danach, und nach Hintergrundarbeit schon nach drei Minuten, entlaedt die App die
grossen Modelle selbst: Sie belegen neben der Karte auch rund 20 GB Arbeitsspeicher.

Die Suche (Einbettungen) geht nicht hier durch: Sie ist klein und soll nie auf ein Gespraech warten.
Ihr Modell (keep) bleibt auch neben einem grossen Modell auf der Karte: Gemessen am 8.12.2026 mit Qwen 4
(Karte dann 5,8 von 6 GB) schrieb Qwen 4 genauso schnell, und jede Frage im Gespraech sparte gut eine
Sekunde, weil die Suche nicht erst laden musste.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator

from ..core import einstellungen

READY_SETTING = "ki.gespraech.bereit"   # so viele Minuten bleibt das Modell nach einer Antwort im Gespraech geladen
READY_DEFAULT = 5
READY_CHOICES = (0, 2, 5, 10, 15, 30)
BACKGROUND_KEEP = 180.0   # Sekunden: so lange bleibt ein grosses Modell nach Hintergrundarbeit geladen


def ready_minutes() -> int:
    try:
        minutes = int(einstellungen.get_text(READY_SETTING, str(READY_DEFAULT)))
    except ValueError:
        minutes = READY_DEFAULT
    return minutes if minutes in READY_CHOICES else READY_DEFAULT


class Grafikkarte:
    def __init__(self, ollama: Any, servers: Any | None, *, ready: Callable[[], float] | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 keep: tuple[str, ...] = ()):
        self.ollama, self.servers, self.keep = ollama, servers, keep
        self.ready = ready or (lambda: ready_minutes() * 60.0)
        self.clock, self.sleep = clock, sleep
        self._lock = threading.RLock()
        self._worker = threading.local()
        self._watching = False
        self._talk: tuple[Any, str, float] | None = None   # letztes Gespraech: Anbieter, Modell, Ende der Antwort
        self._held: float | None = None   # bis wann Hintergrundarbeit gerade wartet
        # Wann die grossen Modelle entladen werden. Nach dem Start einmal: Was vor einem Neustart geladen war, weiss die App nicht.
        self._release_at: float | None = clock() + BACKGROUND_KEEP if servers is not None else None

    def _name(self, provider: Any, model: str | None) -> str:
        return model or getattr(provider, "chat_model", "") or ""

    @contextmanager
    def background(self) -> Iterator[None]:
        """Kennzeichnet Hintergrundarbeit (Mails holen, Import, Vertraege erkennen): Was in diesem
        Abschnitt rechnet, laesst einem laufenden Gespraech den Vortritt. Alles andere, was du selbst
        anstoesst, wartet nie auf die Bereitzeit."""
        before = getattr(self._worker, "background", False)
        self._worker.background = True
        try:
            yield
        finally:
            self._worker.background = before

    def _wait_for_talk(self, provider: Any, model: str | None) -> None:
        try:
            while True:
                talk = self._talk
                if talk is None:
                    return
                who, name, ended = talk
                left = ended + self.ready() - self.clock()
                if left <= 0 or (provider is who and self._name(provider, model) == name):
                    return   # die Bereitzeit ist um, oder es ist ohnehin dasselbe Modell
                self._held = self.clock() + left
                self.sleep(min(left, 5.0))
        finally:
            self._held = None

    def waiting(self) -> int:
        """So viele Sekunden wartet Hintergrundarbeit noch darauf, dass das Gespraech sein Modell freigibt (0: wartet nicht)."""
        held = self._held
        return max(0, int(held - self.clock()) + 1) if held is not None else 0

    @contextmanager
    def use(self, provider: Any, model: str | None = None, *, talk: bool = False) -> Iterator[None]:
        """Fuer die Dauer einer Anfrage an `provider` (mit `model`) gehoert ihm die Karte.
        talk: eine Antwort im Gespraech; ihr Modell bleibt danach bereit."""
        if not talk and getattr(self._worker, "background", False):
            self._wait_for_talk(provider, model)
        with self._lock:
            if self.servers is not None:
                if provider is self.servers:
                    self.ollama.unload(keep=self.keep) if self.keep else self.ollama.unload()   # das Suchmodell bleibt
                    self.servers.unload(keep=model or "")
                elif provider is self.ollama:
                    self.servers.unload()
            try:
                yield
            finally:
                now = self.clock()
                if talk:
                    self._talk = (provider, self._name(provider, model), now)
                if self.servers is not None and provider is self.servers:
                    self._release_at = now + BACKGROUND_KEEP

    def quiet_for(self) -> float:
        """Sekunden seit dem Ende der letzten Antwort im Gespraech (sehr gross, wenn es noch keines gab)."""
        talk = self._talk
        return self.clock() - talk[2] if talk is not None else float("inf")

    def busy(self) -> bool:
        """Rechnet gerade ein lokales Modell (haelt jemand anderes die Karte)?"""
        if not self._lock.acquire(blocking=False):
            return True
        self._lock.release()
        return False

    def tidy(self) -> bool:
        """Entlaedt die grossen Modelle, wenn ihre Zeit um ist: drei Minuten nach Hintergrundarbeit, nach
        einem Gespraech erst mit dem Ende der Bereitzeit. Rechnet gerade etwas, passiert nichts."""
        due = self._release_at
        if self.servers is None or due is None:
            return False
        talk = self._talk
        if talk is not None and talk[0] is self.servers:
            due = max(due, talk[2] + self.ready())
        if self.clock() < due or not self._lock.acquire(blocking=False):
            return False
        try:
            self.servers.unload()
            self._release_at = None
        finally:
            self._lock.release()
        return True

    def watch(self, every: float = 15.0) -> None:
        """Startet den Aufraeumer im Hintergrund (einmal, beim Start der App)."""
        if self.servers is None or self._watching:
            return
        self._watching = True

        def loop() -> None:
            while True:
                time.sleep(every)
                try:
                    self.tidy()
                except Exception:   # der Aufraeumer darf nie sterben
                    pass
        threading.Thread(target=loop, daemon=True, name="grafikkarte").start()
