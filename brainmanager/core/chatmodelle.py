"""Welche Modelle im Gespraech zur Wahl stehen und was jedes kann.

Die Oberflaeche kennt keine Modellnamen. Sie fragt diesen Katalog und richtet sich nach den
gemeldeten Faehigkeiten: wie viele Bilder je Nachricht, ob das Modell Bilder selbst sieht oder
nur den daraus gelesenen Text bekommt, ob es Sprache annimmt oder ausgibt. Ein neuer Anbieter
braucht dafuer nur chat_models(); ein lokales Hilfsprogramm (wie die Texterkennung) kann eine
Faehigkeit ergaenzen, die das Modell selbst nicht hat.

Online-Modelle stehen erst zur Wahl, wenn du sie in den Einstellungen freigibst, und bekommen
Bilder nur mit einer zweiten Freigabe.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from . import einstellungen, policy

CLOUD = "chat.cloud"
CLOUD_IMAGES = "chat.cloud.bilder"
MAX_IMAGES = 4
MAX_CLOUD_IMAGE_BYTES = 3_500_000   # die Anthropic-API nimmt je Bild hoechstens 5 MB (Base64)
EFFORT_NAMES = {"": "Aufwand: Standard", "aus": "Denken: aus", "an": "Denken: an",
                "low": "Aufwand: niedrig", "medium": "Aufwand: mittel", "high": "Aufwand: hoch"}
EFFORT_HELP = {"": "Das Modell entscheidet selbst, wie lange es nachdenkt.",
               "aus": "Antwortet sofort, ohne vorher nachzudenken. Am schnellsten; reicht für die meisten Fragen.",
               "an": "Denkt vor der Antwort nach. Gründlicher bei verzwickten Fragen, dauert aber deutlich länger.",
               "low": "Denkt kurz nach. Etwas gründlicher, kaum langsamer.",
               "medium": "Denkt eine Weile nach (Qwen 4: bis etwa 300 Token, meist 5 bis 30 Sekunden länger).",
               "high": "Denkt gründlich nach (Qwen 4: bis etwa 1000 Token, bis zu anderthalb Minuten länger). "
                       "Hilft bei Fragen über mehrere Schreiben oder bei Rechnungen."}
_cache: dict[str, Any] = {"until": 0.0, "local": []}


def settings() -> list[dict[str, Any]]:
    return [
        einstellungen.setting(
            CLOUD, "Online-KI im Gespräch erlauben",
            "Aus: Das Gespräch auf der Startseite läuft nur mit lokalen Modellen. Ein: Du kannst "
            "dort Claude wählen. Was du dann schreibst, geht an Anthropic. Von deinen Aufgaben "
            "und Verträgen gehen nur die Titel mit, und nur soweit du sie unter „Was Claude "
            "lesen darf“ freigegeben hast.", group=policy.GROUP_CHAT),
        einstellungen.setting(
            CLOUD_IMAGES, "Bilder an die Online-KI senden",
            "Aus: Mit Claude lassen sich im Gespräch keine Bilder anhängen. Ein: Angehängte "
            "Bilder werden an Anthropic übertragen. Gilt nur zusammen mit dem Schalter darüber.",
            group=policy.GROUP_CHAT),
    ]


def _entry(provider: Any, raw: dict[str, Any], *, ocr: bool) -> dict[str, Any]:
    cloud = bool(provider.is_cloud)
    sees_tasks = sees_contracts = False
    sees = bool(raw.get("sehen"))
    notes = []
    if cloud:
        images = MAX_IMAGES if sees and einstellungen.get(CLOUD_IMAGES) else 0
        kind = "sehen" if images else ""
        sees_tasks = policy.cloud_may("cloud.vorgaenge", True)
        sees_contracts = policy.cloud_may("cloud.vertraege")
        known = " und ".join(filter(None, ["offene Aufgaben" if sees_tasks else "",
                                            "Verträge" if sees_contracts else "",
                                            {"online": "der Online-Wissensspeicher",
                                             "alles": "dein gesamtes Wissen"}.get(
                                                policy.claude_reads_knowledge(), "")]))
        notes.append("Online: Nachrichten gehen an Anthropic. "
                     + (f"Mitgeschickt wird, was du freigegeben hast: {known}."
                        if known else "Deine Aufgaben und Verträge kennt dieses Modell nicht."))
        notes.append("Sieht angehängte Bilder." if images else
                     "Bilder sind für die Online-KI nicht freigegeben (Einstellungen).")
    elif sees:
        images, kind = MAX_IMAGES, "sehen"
        notes.append("Läuft auf diesem Rechner und sieht angehängte Bilder direkt.")
    elif ocr:
        images, kind = MAX_IMAGES, "text"
        notes.append("Läuft auf diesem Rechner. Aus Bildern bekommt es nur den Text, den die "
                     "lokale Texterkennung liest.")
    else:
        images, kind = 0, ""
        notes.append("Läuft auf diesem Rechner. Bilder kann es nicht verarbeiten.")
    # Aufwand: was das Modell selbst anbietet. Online steht "Standard" davor (die Vorgabe des
    # Modells), lokal ist die erste Stufe ("aus") die Vorgabe.
    levels = [str(level) for level in raw.get("aufwand") or [] if str(level) in EFFORT_NAMES]
    if levels and cloud:
        levels = [""] + levels
    return {"id": f"{provider.name}:{raw['modell']}", "name": raw.get("name") or raw["modell"],
            "modell": raw["modell"], "ort": "online" if cloud else "lokal",
            "faehigkeiten": {"bilder": images, "bilder_art": kind,
                             "aufwand": [{"wert": level, "name": EFFORT_NAMES[level], "erklaerung": EFFORT_HELP.get(level, "")}
                                         for level in levels],
                             "sprache_ein": bool(raw.get("hoeren")),
                             "sprache_aus": bool(raw.get("sprechen")),
                             "stand": not cloud or sees_tasks or sees_contracts, "vorschlaege": True,
                             "kontext": int(raw.get("kontext") or 0)},   # Fenster in Token; 0: unbekannt
            "hinweis": " ".join(notes)}


def catalog(local: Any, cloud: Any | None, *, ocr: bool, cloud_ready: bool,
            now: Callable[[], float] = time.monotonic, more_local: tuple[Any, ...] = ()) -> dict[str, Any]:
    """Alle waehlbaren Modelle. Das lokale Standardmodell steht vorn. more_local: weitere lokale
    Anbieter (llama.cpp-Server); laeuft einer nicht, stehen seine Modelle unter "gesperrt"."""
    problem = ""
    if now() >= _cache["until"]:
        try:
            _cache.update(local=local.chat_models(), until=now() + 60)
        except Exception as exc:   # Ollama aus: die Liste bleibt leer, die Seite sagt warum
            _cache.update(local=[], until=0.0)
            problem = f"Die lokale KI ist nicht erreichbar ({exc})."[:200]
    models = [_entry(local, raw, ocr=ocr) for raw in _cache["local"]]
    locked = []   # was es gaebe, aber gerade nicht waehlbar ist, samt Grund fuer die Oberflaeche
    for provider in more_local:
        try:
            entries = [(_entry(provider, raw, ocr=ocr), raw) for raw in provider.chat_models()]
        except Exception:
            names = ", ".join(getattr(provider, "known", None) or []) or "Weitere lokale Modelle"
            locked.append({"name": names, "grund": "der llama.cpp-Server läuft nicht"})
            continue
        for entry, raw in entries:   # der Anbieter kennt seine Modelle: Sein Hinweis sagt, womit du rechnen musst
            sees = "Sieht angehängte Bilder direkt. " if entry["faehigkeiten"]["bilder_art"] == "sehen" else ""
            entry["hinweis"] = sees + (raw.get("hinweis") or "Läuft auf diesem Rechner über den llama.cpp-Server.")
            models.append(entry)
    if cloud is not None:
        if policy.cloud_blocked():
            locked.append({"name": "Claude", "grund": "Onlinezugriff ist abgeschaltet"})
        elif not einstellungen.get(CLOUD):
            locked.append({"name": "Claude", "grund": "in den Einstellungen freigeben"})
        elif not cloud_ready:
            locked.append({"name": "Claude", "grund": "kein Schlüssel hinterlegt"})
        else:
            models += [_entry(cloud, raw, ocr=ocr) for raw in cloud.chat_models()]
    return {"modelle": models, "standard": models[0]["id"] if models else "", "fehler": problem,
            "gesperrt": locked}


def find(models: dict[str, Any], model_id: str) -> dict[str, Any] | None:
    wanted = model_id or models["standard"]
    return next((m for m in models["modelle"] if m["id"] == wanted), None)


def reset_cache() -> None:
    _cache.update(until=0.0, local=[])
