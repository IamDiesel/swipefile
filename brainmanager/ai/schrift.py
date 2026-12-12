"""Fremde Schriftzeichen in Antworten lokaler Modelle.

Manche Modelle (bekannt von Qwen 4) streuen in laengere deutsche Antworten einzelne chinesische
Woerter ein. Hier steht die Pruefung dafuer: Zeichen einer anderen Schrift, die im Eingegebenen
nicht vorkommen, gelten als Ausrutscher. Der Anbieter fragt dann einmal neu; bleibt es dabei,
werden die Zeichen entfernt, statt sie dir zu zeigen oder in eine Karte zu schreiben.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

log = logging.getLogger("brainmanager.ai")

# Kyrillisch, Hebraeisch, Arabisch, Thai, Kana, Han (samt Satzzeichen und breiten Formen), Hangul
FOREIGN = re.compile(r"[Ѐ-ӿ֐-ۿ฀-๿　-ヿ㐀-䶿一-鿿"
                     r"가-힯＀-￯]")
HINT = (" Schreibe ausschließlich in der Sprache und Schrift des Eingegebenen (lateinische Buchstaben)."
        " Keine chinesischen oder anderen fremden Schriftzeichen.")
hits: list[str] = []   # was die Pruefung in diesem Lauf aufgefangen hat (fuer Messungen und Tests)


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def foreign(answer: Any, given: str = "") -> set[str]:
    """Zeichen fremder Schrift in der Antwort, die im Eingegebenen nicht stehen. Ein Name in
    kyrillischer Schrift aus dem Schreiben selbst ist also kein Ausrutscher."""
    known = set(FOREIGN.findall(given))
    return {char for text in _strings(answer) for char in FOREIGN.findall(text)} - known


def strip(answer: Any, chars: set[str]) -> Any:
    """Die Antwort ohne diese Zeichen; Luecken, die dabei entstehen, werden geschlossen."""
    if isinstance(answer, str):
        if not any(char in answer for char in chars):
            return answer
        cleaned = "".join(char for char in answer if char not in chars)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        return re.sub(r" +([.,;:!?])", r"\1", cleaned).strip()
    if isinstance(answer, dict):
        return {key: strip(item, chars) for key, item in answer.items()}
    if isinstance(answer, list):
        return [strip(item, chars) for item in answer]
    return answer


def checked(first: Any, given: str, again: Callable[[], Any], model: str = "") -> Any:
    """Die Antwort, wenn sie sauber ist. Sonst die eines zweiten Anlaufs (again), und wenn auch der
    fremde Zeichen enthaelt oder scheitert: die erste Antwort ohne diese Zeichen."""
    bad = foreign(first, given)
    if not bad:
        return first
    hits.append(model)
    del hits[:-200]
    log.warning("Fremde Schriftzeichen in der Antwort von %s: %d Zeichen; zweiter Anlauf", model or "?", len(bad))
    try:
        second = again()
    except Exception:   # der zweite Anlauf ist eine Zugabe: scheitert er, bleibt die erste Antwort
        second = None
    if second is not None and not foreign(second, given):
        return second
    return strip(first, bad)
