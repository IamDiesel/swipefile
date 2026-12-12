"""Zeitmessung der lokalen KI: je Anfrage, wie lange das Modell geladen, eingelesen und geschrieben hat.

Die Zahlen meldet der Modellserver selbst (Ollama bzw. llama.cpp). Sie bleiben nur im Arbeitsspeicher (die letzten
300 Anfragen) und enthalten keine Inhalte, nur Mengen und Zeiten. Damit laesst sich sehen, wo die Zeit bleibt und wie
nah die Anfragen an die Kontextgrenze kommen, statt zu raten.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any

KEEP = 300
_entries: deque[dict[str, Any]] = deque(maxlen=KEEP)
_lock = threading.Lock()


def record(provider: str, model: str, *, prompt_tokens: int = 0, prompt_seconds: float = 0.0, cached_tokens: int = 0,
           output_tokens: int = 0, output_seconds: float = 0.0, load_seconds: float = 0.0, context: int = 0) -> None:
    """Haelt eine Anfrage fest. Fehlende Angaben des Servers sind 0."""
    if not (prompt_tokens or output_tokens):
        return
    with _lock:
        _entries.append({"zeit": time.time(), "anbieter": provider, "modell": model or "", "prompt_token": int(prompt_tokens),
                         "prompt_sekunden": float(prompt_seconds), "aus_cache": int(cached_tokens), "ausgabe_token": int(output_tokens),
                         "ausgabe_sekunden": float(output_seconds), "laden_sekunden": float(load_seconds), "kontext": int(context)})


def from_ollama(model: str, data: dict[str, Any], context: int) -> None:
    """Ollama meldet Dauern in Nanosekunden."""
    ns = lambda key: (data.get(key) or 0) / 1e9
    record("ollama", model, prompt_tokens=data.get("prompt_eval_count") or 0, prompt_seconds=ns("prompt_eval_duration"),
           output_tokens=data.get("eval_count") or 0, output_seconds=ns("eval_duration"), load_seconds=ns("load_duration"), context=context)


def from_llamacpp(model: str, timings: dict[str, Any] | None, context: int = 0) -> None:
    """Der llama.cpp-Server meldet Millisekunden; prompt_n zaehlt nur neu eingelesene Token, cache_n die uebernommenen."""
    if not timings:
        return
    record("llamacpp", model, prompt_tokens=(timings.get("prompt_n") or 0) + (timings.get("cache_n") or 0),
           prompt_seconds=(timings.get("prompt_ms") or 0) / 1000, cached_tokens=timings.get("cache_n") or 0,
           output_tokens=timings.get("predicted_n") or 0, output_seconds=(timings.get("predicted_ms") or 0) / 1000, context=context)


def clear() -> None:
    with _lock:
        _entries.clear()


def summary() -> list[dict[str, Any]]:
    """Je Modell: Zahl der Anfragen, mittlere Dauer, Tempo beim Einlesen und Schreiben, wie oft neu geladen wurde und
    wie nah der groesste Prompt an die Kontextgrenze kam."""
    with _lock:
        entries = list(_entries)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for entry in entries:
        groups.setdefault((entry["anbieter"], entry["modell"]), []).append(entry)
    out = []
    for (provider, model), rows in groups.items():
        count = len(rows)
        read_tokens = sum(r["prompt_token"] - r["aus_cache"] for r in rows)
        read_seconds = sum(r["prompt_sekunden"] for r in rows)
        out_tokens, out_seconds = sum(r["ausgabe_token"] for r in rows), sum(r["ausgabe_sekunden"] for r in rows)
        load_seconds = sum(r["laden_sekunden"] for r in rows)
        biggest = max(r["prompt_token"] for r in rows)
        context = max(r["kontext"] for r in rows)
        out.append({
            "anbieter": provider, "modell": model, "anfragen": count, "seit": min(r["zeit"] for r in rows),
            "sekunden_mittel": round((read_seconds + out_seconds + load_seconds) / count, 1),
            "einlesen_mittel": round(read_seconds / count, 1), "schreiben_mittel": round(out_seconds / count, 1),
            "laden_mittel": round(load_seconds / count, 1),
            "einlesen_tempo": round(read_tokens / read_seconds) if read_seconds > 0.05 else None,
            "schreiben_tempo": round(out_tokens / out_seconds, 1) if out_seconds > 0.05 else None,
            "neu_geladen": sum(1 for r in rows if r["laden_sekunden"] > 1.0),
            "aus_cache_anteil": round(sum(r["aus_cache"] for r in rows) / max(1, sum(r["prompt_token"] for r in rows)), 2),
            "prompt_mittel": round(sum(r["prompt_token"] for r in rows) / count), "prompt_max": biggest, "kontext": context,
            "knapp": sum(1 for r in rows if r["kontext"] and r["prompt_token"] + r["ausgabe_token"] >= 0.9 * r["kontext"])})
    return sorted(out, key=lambda item: -item["anfragen"])
