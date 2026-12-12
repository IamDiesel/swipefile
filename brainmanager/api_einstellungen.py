"""Konten und Einstellungen: Zugaenge zu Mail und Kalender pflegen, Schalter der App, E-Mail-Versand.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_einstellungen.<name>.
"""

from __future__ import annotations

import time
from datetime import date

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from . import api as kern
from . import api_chat
from .core import aufgaben, chatmodelle, einstellungen, empfehlung, konten, modellwahl, vorgaenge
from .core import abschnitte, erinnerung, policy, verdichtung, vertraege
from .core.db import connect
from .modules.kalender import kalender
from .modules.mail import senden


def _account_specs() -> dict[str, tuple[dict, object]]:
    """Kontotyp -> (Beschreibung, Modul). Jedes Modul bringt seine Typen selbst mit."""
    return {spec["typ"]: (spec, module) for module in kern.modules.values()
            for spec in module.account_types()}


def _spec_or_404(kind: str) -> tuple[dict, object]:
    try:
        return _account_specs()[kind]
    except KeyError as exc:
        raise HTTPException(404, f"Unbekannter Kontotyp: {kind}") from exc


def _accounts_changed() -> None:
    kalender.reset_cache()
    kern._mail_state["letzter_abruf"] = 0.0   # neues Postfach: beim naechsten Oeffnen gleich abrufen


class AccountBody(BaseModel):
    typ: str
    werte: dict


@kern.app.get("/api/konten")
def accounts_list(user: str = Depends(kern.login)) -> dict:
    """Kontotypen aller Module und die angelegten Zugaenge, ohne geheime Werte."""
    specs = _account_specs()
    stored = [konten.public(entry, specs[entry["typ"]][0])
              for entry in konten.accounts() if entry.get("typ") in specs]
    fixed = [{"id": None, "quelle": "env", "werte": {}, "gesetzt": [], **entry}
             for module in kern.modules.values() for entry in module.fixed_accounts()]
    return {"typen": [{**spec, "modul": module.manifest.title,
                       "verbunden": module.connected(spec["typ"])}
                      for spec, module in specs.values()],
            "konten": stored + fixed, "schutz": konten.protection()}


@kern.app.post("/api/konten")
def accounts_create(body: AccountBody, user: str = Depends(kern.login)) -> dict:
    spec, _ = _spec_or_404(body.typ)
    try:
        entry = konten.save(spec, body.werte)
    except konten.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    _accounts_changed()
    return konten.public(entry, spec)


@kern.app.post("/api/konten/{account_id}")
def accounts_update(account_id: str, body: AccountBody, user: str = Depends(kern.login)) -> dict:
    """Aendert einen Zugang. Ein leer gelassenes Passwortfeld behaelt das gespeicherte Passwort."""
    spec, _ = _spec_or_404(body.typ)
    try:
        entry = konten.save(spec, body.werte, account_id)
    except konten.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    _accounts_changed()
    return konten.public(entry, spec)


@kern.app.delete("/api/konten/{account_id}")
def accounts_delete(account_id: str, user: str = Depends(kern.login)) -> dict:
    try:
        konten.delete(account_id)
    except konten.AccountError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    _accounts_changed()
    return {"id": account_id}


@kern.app.post("/api/konten/{account_id}/test")
def accounts_test(account_id: str, user: str = Depends(kern.login)) -> dict:
    """Prueft einen gespeicherten Zugang gegen den Dienst. Es wird nichts veraendert."""
    try:
        entry = konten.get(account_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    _, module = _spec_or_404(entry["typ"])
    try:
        return {"ok": True, "meldung": module.test_account(entry["typ"], entry.get("werte", {}))}
    except NotImplementedError as exc:
        return {"ok": None, "meldung": str(exc)}
    except Exception as exc:  # die Meldung des Dienstes soll in der Oberflaeche ankommen
        return {"ok": False, "meldung": str(exc)[:600]}


# ---- Einstellungen und E-Mail-Versand ----------------------------------------------------

class _Core:   # Schalter des Kerns gehoeren zu keinem Modul
    manifest = type("Manifest", (), {"title": "Allgemein"})


def _settings() -> dict[str, tuple[dict, object]]:
    second = einstellungen.setting(
        kern.SECOND_READ, "Zweite Lesung durch das große Modell",
        "An: Vermutet ein kleines Modell eine Aufgabe, findet aber keinen Satz, der sie verlangt, liest das große lokale Modell "
        "das Schreiben im Hintergrund noch einmal. Findet es den Satz, kommt eine Karte; sonst gilt das Schreiben als geprüft. "
        "Wirkt nur, wenn ein großes lokales Modell bereitsteht (Modell-Server) und das Schreiben nicht ohnehin von ihm gelesen wurde. "
        "Höchstens zwei Schreiben je Durchlauf.", default=True, group="Lokale KI: zweite Lesung")
    review = einstellungen.setting(
        kern.SCAN_REVIEW, "Trennung eines Stapels immer zeigen",
        "An: Nach dem Scannen siehst du, wie die KI den Stapel in Dokumente teilen würde, und kannst verbinden, trennen "
        "und Seiten weglassen, bevor etwas im Archiv landet. Aus: Die Prüfung kommt nur, wenn die KI an einer Stelle unsicher ist.",
        default=True, group="Scannen")
    out = {item["schluessel"]: (item, _Core)
           for item in [*policy.core_settings(), *chatmodelle.settings(), second, review]}
    out.update({item["schluessel"]: (item, module) for module in kern.modules.values()
                for item in module.settings()})
    return out


def _overruled(key: str) -> str:
    """Warum ein Schalter gerade nichts bewirkt (leer: er wirkt)."""
    if (key.startswith(("cloud.", "chat.cloud")) or key == policy.PROPOSE) and policy.cloud_blocked():
        return "Wirkungslos, solange der Onlinezugriff für Claude abgeschaltet ist."
    if key == policy.KNOWLEDGE_ALL and not einstellungen.get(policy.KNOWLEDGE):
        return "Wirkt erst, wenn der Online-Wissensspeicher eingeschaltet ist."
    return ""


class AllBody(BaseModel):
    wert: bool


@kern.app.post("/api/einstellungen/claude")
def settings_claude_all(body: AllBody, user: str = Depends(kern.login)) -> dict:
    """Setzt alle Freigaben fuer Claude auf einmal (ohne den Hauptschalter)."""
    changed = 0
    for key, (item, _) in _settings().items():
        if item.get("gruppe") not in policy.GROUPS or key == policy.BLOCKED:
            continue
        if body.wert and key in policy.ONLY_SINGLY:   # der lokale Wissensspeicher wird nie nebenbei freigegeben
            continue
        einstellungen.put(key, body.wert)
        changed += 1
    return {"geaendert": changed}


class SettingBody(BaseModel):
    schluessel: str
    wert: bool


@kern.app.get("/api/einstellungen")
def settings_list(user: str = Depends(kern.login)) -> list[dict]:
    rows = [{**item, "modul": module.manifest.title,
             "gruppe": item.get("gruppe") or module.manifest.title,
             "bereich": "claude" if item.get("gruppe") in policy.GROUPS else "",
             "ueberstimmt": _overruled(item["schluessel"]),
             "wert": einstellungen.get(item["schluessel"], item["standard"])}
            for item, module in _settings().values()]
    order = {group: n for n, group in enumerate(policy.GROUPS)}   # Claude zuerst, Module danach
    return sorted(rows, key=lambda row: order.get(row["gruppe"], len(order)))


def _task_models() -> dict:
    """Je Aufgabe: welches lokale Modell sie uebernimmt, was du gewaehlt hast und was zur Wahl steht."""
    found = api_chat._chat_models()
    local = [{"id": m["id"], "name": m["name"], "hinweis": m["hinweis"], "denken": m["faehigkeiten"]["aufwand"]}
             for m in found["modelle"] if m["ort"] == "lokal"]
    ids, standard = [m["id"] for m in local], f"ollama:{kern.ollama.chat_model}"
    tasks = []
    for key, task in modellwahl.TASKS.items():
        saved = modellwahl.stored(key)
        runs = modellwahl.chosen(key, ids, standard)
        levels = [] if key == "chat" else next((m["denken"] for m in local if m["id"] == runs), [])   # im Gespraech waehlst du die Stufe an der Eingabe
        tasks.append({"schluessel": key, "titel": task["titel"], "text": task["text"],
                      "wert": saved if saved in ids else "", "gespeichert": saved,
                      "vorgabe": modellwahl.default(key, ids, standard), "gilt": runs,
                      "denken": modellwahl.effort(key, [level["wert"] for level in levels]) or ("aus" if levels else ""),
                      "denkstufen": levels})
    return {"aufgaben": tasks, "modelle": local, "standard": standard,
            "fehlt": [item for item in found["gesperrt"] if "llama.cpp" in item["grund"]]}


@kern.app.get("/api/einstellungen/modelle")
def task_models_get(user: str = Depends(kern.login)) -> dict:
    """Welches lokale Modell welche Aufgabe uebernimmt (neue Schreiben, Mails, Vertraege, Gespraech)."""
    return _task_models()


class TaskModelBody(BaseModel):
    aufgabe: str
    wert: str | None = None     # Kennung eines lokalen Modells; "" = Voreinstellung; None = nicht aendern
    denken: str | None = None   # Denkstufe fuer diese Hintergrundaufgabe ("aus", "an", "medium", "high"); None = nicht aendern


@kern.app.post("/api/einstellungen/modelle")
def task_models_set(body: TaskModelBody, user: str = Depends(kern.login)) -> dict:
    if body.aufgabe not in modellwahl.TASKS:
        raise HTTPException(400, "Diese Aufgabe gibt es nicht.")
    if body.wert and not any(m["id"] == body.wert for m in _task_models()["modelle"]):
        raise HTTPException(400, "Dieses Modell steht gerade nicht zur Wahl.")
    if body.wert is not None:
        einstellungen.put(modellwahl.key(body.aufgabe), body.wert)
    if body.denken is not None:
        task = next(t for t in _task_models()["aufgaben"] if t["schluessel"] == body.aufgabe)
        if body.denken not in [level["wert"] for level in task["denkstufen"]]:
            raise HTTPException(400, "Diese Denkstufe kennt das Modell nicht, das die Aufgabe gerade übernimmt.")
        einstellungen.put(modellwahl.effort_key(body.aufgabe), body.denken)
    return _task_models()


class LocalBody(BaseModel):
    haltezeit: int | None = None
    bereit: int | None = None   # Minuten, die das Modell nach einer Antwort im Gespraech geladen bleibt
    kontext: int | None = None
    messung_leeren: bool = False
    verdichten_chat: str | None = None    # Vorgabe der Verdichtungsstufe im Chat (verdichtung.LEVELS)
    verdichten_karte: str | None = None   # ... und im Gespraech an einer Karte
    kurzfassungen: str | None = None      # Kurzfassungen langer Briefe: nachts, leerlauf, aus


def _local_settings() -> dict:
    from .ai import grafikkarte, messung, ollama as ollama_ai
    return {"haltezeit": int(ollama_ai.keep_alive().rstrip("m")), "haltezeit_wahl": list(ollama_ai.KEEP_CHOICES),
            "bereit": grafikkarte.ready_minutes(), "bereit_wahl": list(grafikkarte.READY_CHOICES),
            "kontext": ollama_ai.num_ctx(), "kontext_wahl": list(ollama_ai.CTX_CHOICES), "kontext_vorgabe": ollama_ai.NUM_CTX,
            "messung": messung.summary(),
            "verdichten": {"chat": verdichtung.default("chat"), "karte": verdichtung.default("karte"),
                           "stufen": verdichtung.levels(), "hinweis": verdichtung.NOTE},
            "kurzfassungen": {"wert": verdichtung.summaries(), "offen": _missing_summaries(),
                              "wahl": [{"wert": key, "erklaerung": verdichtung.SUMMARY_HELP[key]} for key in verdichtung.SUMMARY_CHOICES]}}


def _missing_summaries() -> int | None:
    try:
        with connect() as conn:
            return abschnitte.missing(conn)
    except Exception:
        return None


@kern.app.get("/api/einstellungen/lokal")
def local_get(user: str = Depends(kern.login)) -> dict:
    """Haltezeit und Kontextgroesse der Modelle in Ollama, dazu die Zeitmessung der letzten Anfragen je Modell."""
    return _local_settings()


@kern.app.post("/api/einstellungen/lokal")
def local_set(body: LocalBody, user: str = Depends(kern.login)) -> dict:
    from .ai import messung, ollama as ollama_ai
    if body.haltezeit is not None:
        if body.haltezeit not in ollama_ai.KEEP_CHOICES:
            raise HTTPException(400, "Diese Haltezeit steht nicht zur Wahl.")
        einstellungen.put(ollama_ai.KEEP_SETTING, str(body.haltezeit))
    if body.bereit is not None:
        from .ai import grafikkarte
        if body.bereit not in grafikkarte.READY_CHOICES:
            raise HTTPException(400, "Diese Bereitzeit steht nicht zur Wahl.")
        einstellungen.put(grafikkarte.READY_SETTING, str(body.bereit))
    if body.kontext is not None:
        if body.kontext not in ollama_ai.CTX_CHOICES:
            raise HTTPException(400, "Diese Kontextgröße steht nicht zur Wahl.")
        einstellungen.put(ollama_ai.CTX_SETTING, str(body.kontext))
    if body.messung_leeren:
        messung.clear()
    for where, value in (("chat", body.verdichten_chat), ("karte", body.verdichten_karte)):
        if value is not None:
            if value not in verdichtung.LEVELS:
                raise HTTPException(400, "Diese Verdichtungsstufe gibt es nicht.")
            einstellungen.put(verdichtung.SETTING[where], value)
    if body.kurzfassungen is not None:
        if body.kurzfassungen not in verdichtung.SUMMARY_CHOICES:
            raise HTTPException(400, "Diese Wahl gibt es nicht.")
        einstellungen.put(verdichtung.SUMMARIES, body.kurzfassungen)
    return _local_settings()


@kern.app.get("/api/einstellungen/kartenqualitaet")
def card_quality(user: str = Depends(kern.login)) -> list[dict]:
    """Je Lesemodell: was aus seinen Karten wurde. Gezaehlt wird, seit die App das Modell je Karte festhaelt."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return aufgaben.card_quality(conn)


@kern.app.post("/api/einstellungen")
def settings_set(body: SettingBody, user: str = Depends(kern.login)) -> dict:
    if body.schluessel not in _settings():
        raise HTTPException(404, f"Unbekannte Einstellung: {body.schluessel}")
    einstellungen.put(body.schluessel, body.wert)
    return {"schluessel": body.schluessel, "wert": body.wert}


@kern.app.get("/api/mail/absender")
def mail_senders(user: str = Depends(kern.login)) -> dict:
    """Konten, ueber die gesendet werden kann. Leer, solange das Versenden nicht freigegeben ist."""
    return {"erlaubt": senden.enabled(), "absender": senden.senders()}


class SendBody(BaseModel):
    empfehlung: dict
    konto: str
    kalender: str | None = None   # Zielkalender, wenn die Karte ausserdem einen Termin eintraegt
    nur_mail: bool = False        # die Aufgabe ist schon angenommen (Entwurf lag auf der To-do-Liste): nur noch die Mail geht raus


class DraftBody(BaseModel):
    an: str = ""
    betreff: str = ""
    text: str = ""


@kern.app.post("/api/aufgaben/{task_id}/senden")
def tasks_send(task_id: int, body: SendBody, user: str = Depends(kern.login)) -> dict:
    """Sendet die von dir gepruefte und bestaetigte E-Mail dieser Karte. Nur nach Freigabe in den
    Einstellungen; der Aufruf kommt aus dem Bestaetigungsdialog, nie von der KI."""
    rec = empfehlung.normalize(body.empfehlung, date.today())
    actions = empfehlung.actions_of(rec)
    if "email" not in actions:
        raise HTTPException(400, "Zu dieser Karte gehört keine E-Mail")
    if not senden.enabled():
        raise HTTPException(403, "Das Versenden ist in den Einstellungen nicht freigegeben")
    with connect() as conn:
        task = kern._task_or_404(conn, task_id)
        reply_to = ""
        if task.get("eintrag_id"):
            row = conn.execute("SELECT meta->>'message_id' FROM eintrag WHERE id = %s",
                               (task["eintrag_id"],)).fetchone()
            reply_to = (row[0] or "") if row else ""
        try:
            account = senden.send(body.konto, rec["email"]["an"], rec["email"]["betreff"],
                                  rec["email"]["text"], reply_to)
        except senden.SendError as exc:
            raise HTTPException(400, str(exc)) from exc
        note = f"Gesendet an {rec['email']['an']} über {account}: {rec['email']['betreff']}"
        hints = [f"Gesendet an {rec['email']['an']}."]
        # erst nach dem Versand: Scheitert er, ist auch noch kein Termin eingetragen. Lag der Entwurf
        # auf der To-do-Liste, ist der Termin schon beim Annehmen eingetragen worden.
        in_calendar = "termin" in actions and (body.nur_mail or kern._enter_event(task_id, rec, body.kalender, hints))
        aufgaben.execute(conn, task_id, rec, sent=note, in_calendar=in_calendar)
        if rec.get("vorgang"):
            vorgaenge.assign(conn, task_id, rec["vorgang"], task["kategorie"] or "")
        # Die Mail ist raus. Offen bleibt die Karte nur, wenn sie ausserdem ein To-do ist oder
        # der Termin noch nicht im Kalender steht.
        status = "angenommen" if "todo" in actions or ("termin" in actions and not in_calendar) else "erledigt"
        conn.execute("UPDATE aufgabe SET status = %s WHERE id = %s", (status, task_id))
        conn.commit()
        aufgaben.add_to_history(conn, task_id, "ki", note)
    result = {"id": task_id, "status": status, "aktionen": actions, "hinweis": " ".join(hints)}
    if "termin" in actions and not in_calendar:
        result["ics"] = f"/api/aufgaben/{task_id}/termin.ics"
    return result


@kern.app.post("/api/aufgaben/{task_id}/entwurf")
def tasks_draft(task_id: int, body: DraftBody, user: str = Depends(kern.login)) -> dict:
    """Speichert den von dir bearbeiteten E-Mail-Entwurf einer Aufgabe. Gesendet wird damit nichts."""
    with connect() as conn:
        task = kern._task_or_404(conn, task_id)
        rec = empfehlung.normalize(task["empfehlung"] or {}, date.today())
        if "email" not in empfehlung.actions_of(rec):
            raise HTTPException(400, "Zu dieser Aufgabe gehört keine E-Mail")
        if not body.text.strip():
            raise HTTPException(400, "Der E-Mail-Text ist leer.")
        rec["email"] = {"an": body.an.strip()[:320], "betreff": body.betreff.strip()[:300], "text": body.text.strip()[:20000]}
        aufgaben.save_recommendation(conn, task_id, rec)
        return aufgaben.get_task(conn, task_id)


# ---- Erinnerung per Mail an dich selbst (core/erinnerung.py) ---------------------------------------

_remind_state: dict = {"fehler": "", "versucht": 0.0}
REMIND_RETRY = 1800   # Sekunden: nach einem Fehlschlag erst wieder nach einer halben Stunde


def _remind_tick() -> str:
    """Vom Mail-Takt alle 20 Sekunden aufgerufen: sendet die taegliche Erinnerung, wenn sie dran ist."""
    if not einstellungen.get(erinnerung.SWITCH, False) or time.time() - _remind_state["versucht"] < REMIND_RETRY:
        return "aus"
    if not erinnerung.due(erinnerung.now_local(), einstellungen.get_text(erinnerung.LAST, "")):
        return "nicht_faellig"
    _remind_state["versucht"] = time.time()
    try:
        with connect() as conn:
            _reminder_schema(conn)
            out = erinnerung.run(conn, senden.send)
        _remind_state["fehler"] = ""
        return out
    except Exception as exc:   # auch SendError; der Takt darf nie stehen bleiben
        _remind_state["fehler"] = f"Erinnerung nicht gesendet: {exc}"[:300]
        return "fehler"


def _reminder_schema(conn) -> None:
    aufgaben.ensure_schema(conn)
    vertraege.ensure_schema(conn)


class ReminderBody(BaseModel):
    an: bool = False
    konto: str = ""
    adresse: str = ""


def _reminder_view() -> dict:
    with connect() as conn:
        _reminder_schema(conn)
        found = erinnerung.summary(conn, erinnerung.now_local().date())
        conn.commit()
    preview = erinnerung.compose(found, erinnerung.now_local().date())
    return {**erinnerung.settings(), "versand_erlaubt": senden.enabled(), "absender": senden.senders(), "fehler": _remind_state["fehler"],
            "vorschau": {"betreff": preview[0], "text": preview[1]} if preview else None}


@kern.app.get("/api/einstellungen/erinnerung")
def reminder_get(user: str = Depends(kern.login)) -> dict:
    """Die taegliche Erinnerung per Mail: Schalter, Konto, Empfaenger und wie die Mail heute aussaehe."""
    return _reminder_view()


@kern.app.post("/api/einstellungen/erinnerung")
def reminder_set(body: ReminderBody, user: str = Depends(kern.login)) -> dict:
    """Setzt die Erinnerung. Einschalten geht nur mit einem Konto, das senden kann, und einer gueltigen Adresse."""
    address = body.adresse.strip()
    if address and not senden.ADDRESS.match(address):
        raise HTTPException(400, "Die Adresse ist nicht gültig.")
    if body.an:
        if not senden.enabled():
            raise HTTPException(400, "Erst „E-Mails aus BrainManager versenden“ einschalten.")
        if not any(item["id"] == body.konto for item in senden.senders()):
            raise HTTPException(400, "Bitte ein Konto wählen, das senden kann.")
        if not address:
            raise HTTPException(400, "Bitte die Adresse eintragen, an die die Erinnerung gehen soll.")
    einstellungen.put(erinnerung.ACCOUNT, body.konto)
    einstellungen.put(erinnerung.TO, address)
    einstellungen.put(erinnerung.SWITCH, body.an)
    _remind_state.update(fehler="", versucht=0.0)
    return _reminder_view()


@kern.app.post("/api/einstellungen/erinnerung/probe")
def reminder_probe(user: str = Depends(kern.login)) -> dict:
    """Schickt die Erinnerung jetzt einmal zur Probe (nur bei eingeschaltetem Schalter); zaehlt nicht als die von heute."""
    if not einstellungen.get(erinnerung.SWITCH, False):
        raise HTTPException(400, "Die Erinnerung ist ausgeschaltet.")
    try:
        with connect() as conn:
            _reminder_schema(conn)
            out = erinnerung.run(conn, senden.send, force=True)
    except senden.SendError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ergebnis": out}
