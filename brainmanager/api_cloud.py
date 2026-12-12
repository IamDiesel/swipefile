"""Sicht fuer die Cloud-KI (Claude ueber MCP): Vorgaenge, Aufgaben und Vertraege, je nach Freigabe in den Einstellungen.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_cloud.<name>.
"""

from __future__ import annotations

from datetime import date

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from . import api as kern
from . import api_zahlungen
from .core import adressen, protokoll, aufgaben, wissen, vertraege, vorgaenge, schlagworte
from .core import policy
from .core import zahlungen
from .core.db import connect
from .core.policy import local_only_categories, redact


def _cloud_allowed(key: str, default: bool, name: str = "") -> None:
    if not policy.cloud_may(key, default):
        raise HTTPException(403, "In den Einstellungen nicht für Claude freigegeben" + (f" (Schalter „{name}“)" if name else ""))


PAYMENTS_NAME = "Claude darf Zahlungen und Splitwise-Karten lesen"
PROPOSE_NAME = "Claude darf Aufgaben, Verträge, Wissen und Splitwise-Karten vorschlagen"
SPLITWISE_NAME = "Claude darf Splitwise-Karten erledigen"


class CloudTask(BaseModel):
    titel: str
    faellig: date | None = None
    notiz: str = ""
    vorgang: str = ""


@kern.app.post("/cloud/aufgabe")
def cloud_propose_task(body: CloudTask, user: str = Depends(kern.login)) -> dict:
    """Claude schlaegt eine Aufgabe vor. Sie liegt danach als Karte im Eingang und gilt erst,
    wenn du sie annimmst."""
    _cloud_allowed(policy.PROPOSE, False)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            task_id = aufgaben.propose_external(conn, body.titel, body.faellig, body.notiz,
                                                body.vorgang)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OverflowError as exc:
            raise HTTPException(429, str(exc)) from exc
    return {"id": task_id, "status": "Vorschlag liegt im Eingang und wartet auf Bestätigung"}


def _cloud_item(row: dict, locked: set[str]) -> dict:
    """Ein Schreiben, wie Claude es sieht: geschwaerzt; aus gesperrten Kategorien nur die Nummer."""
    if row.get("kategorie") in locked:
        return {"aufgabe_id": row["aufgabe_id"], "nur_lokal": True, "kategorie": row["kategorie"]}
    out = {"aufgabe_id": row["aufgabe_id"], "nur_lokal": False, "art": row["quelle"], "titel": redact(row["titel"]),
           "absender": redact(row["absender"]), "datum": row["datum"], "schlagworte": row["schlagworte"]}
    if row.get("vorgang"):
        out["vorschlag_der_ki"] = redact(row["vorgang"])
    return out


@kern.app.get("/cloud/vorgangs-vorschlaege")
def cloud_suggestions(user: str = Depends(kern.login)) -> list[dict]:
    """Abgelegte Schreiben, zu denen die lokale KI einen Vorgang vorgeschlagen hat und die noch
    keinem Vorgang zugeordnet sind."""
    _cloud_allowed("cloud.vorgaenge", True)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        rows = vorgaenge.suggestions(conn, limit=300)
    locked = local_only_categories()
    return [_cloud_item(row, locked) for row in rows]


@kern.app.get("/cloud/ablage")
def cloud_filed(frage: str = "", schlagwort: str = "", tage: int | None = None, anzahl: int = 100,
                user: str = Depends(kern.login)) -> list[dict]:
    """Abgelegte Schreiben fuer Claude: nach Suchwoertern (Titel, Absender, Schlagworte), Schlagwort
    oder den letzten Tagen."""
    _cloud_allowed("cloud.vorgaenge", True)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        rows = schlagworte.filed(conn, tag=schlagwort.strip(), words=tuple(frage.split()[:6]),
                                 days=tage if tage is None else max(0, tage), limit=max(1, min(anzahl, 300)))
    locked = local_only_categories()
    return [_cloud_item(row, locked) for row in rows]


class CloudOrganize(BaseModel):
    aufgabe_ids: list[int]
    vorgang: str = ""
    ablehnen: bool = False
    schlagworte_hinzu: list[str] = []
    schlagworte_weg: list[str] = []


@kern.app.post("/cloud/ordnen")
def cloud_organize(body: CloudOrganize, user: str = Depends(kern.login)) -> dict:
    """Claude ordnet Schreiben: einem Vorgang zuordnen (er wird bei Bedarf angelegt), den Vorschlag
    der lokalen KI ablehnen, Schlagworte setzen oder entfernen. Gilt sofort; nur nach Freigabe."""
    _cloud_allowed(policy.ORGANIZE, False)
    if not body.aufgabe_ids:
        raise HTTPException(400, "aufgabe_ids fehlt")
    if not (body.vorgang.strip() or body.ablehnen or body.schlagworte_hinzu or body.schlagworte_weg):
        raise HTTPException(400, "Nichts zu tun: vorgang, ablehnen oder Schlagworte angeben")
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return _organize(conn, body.aufgabe_ids, body.vorgang, body.ablehnen, body.schlagworte_hinzu,
                         body.schlagworte_weg, local_only_categories())


def _organize(conn, task_ids: list[int], thread: str, decline: bool, add: list[str], remove: list[str],
              locked: set[str], source: str = "claude") -> dict:
    """Ordnet Schreiben: Vorgang, Vorschlag ablehnen, Schlagworte. locked: Kategorien, die der
    Auftraggeber nicht lesen darf und deshalb auch nicht ordnet (leer: du selbst). Der Stand davor
    wird festgehalten, damit sich die Aenderung in den Einstellungen zuruecknehmen laesst."""
    done = {"zugeordnet": 0, "abgelehnt": 0, "schlagworte_geaendert": 0, "uebersprungen": []}
    allowed = []
    for task_id in list(dict.fromkeys(task_ids))[:200]:
        try:
            task = aufgaben.get_task(conn, task_id)
        except LookupError:
            done["uebersprungen"].append({"aufgabe_id": task_id, "grund": "nicht gefunden"})
            continue
        if task["kategorie"] in locked:
            done["uebersprungen"].append({"aufgabe_id": task_id, "grund": "Kategorie nur lokal"})
            continue
        allowed.append(task)
    protokoll.ensure_schema(conn)
    before, since = protokoll.snapshot(conn, [task["id"] for task in allowed]), protokoll.started(conn)
    for task in allowed:
        if thread.strip():
            if vorgaenge.assign(conn, task["id"], thread, task["kategorie"] or "") is None:
                raise HTTPException(400, "Der Name des Vorgangs fehlt")
            done["zugeordnet"] += 1
        elif decline:
            vorgaenge.decline_suggestion(conn, task["id"])
            done["abgelehnt"] += 1
    if add or remove:
        done["schlagworte_geaendert"] = schlagworte.change_tags(conn, [task["id"] for task in allowed], add, remove)
    conn.commit()
    parts = tuple(part for part, touched in (("schlagworte", bool(add or remove)), ("vorgang", bool(thread.strip())),
                                             ("ablehnung", decline and not thread.strip())) if touched)
    done["aenderung_id"] = protokoll.record(conn, source, protokoll.describe(len(allowed), thread, decline, add, remove),
                                            before, since, thread, parts)
    return done


@kern.app.get("/api/aenderungen")
def changes_list(user: str = Depends(kern.login)) -> list[dict]:
    """Die letzten Sammelaenderungen durch Claude oder den Chat."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        protokoll.ensure_schema(conn)
        return protokoll.recent(conn)


@kern.app.post("/api/aenderungen/{change_id}/zuruecknehmen")
def changes_undo(change_id: int, user: str = Depends(kern.login)) -> dict:
    """Setzt Schlagworte und Vorgaenge der betroffenen Schreiben auf den Stand vor der Aenderung."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        protokoll.ensure_schema(conn)
        try:
            return {"zurueckgesetzt": protokoll.undo(conn, change_id)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@kern.app.post("/cloud/vertrag")
def cloud_propose_contract(body: dict, user: str = Depends(kern.login)) -> dict:
    """Claude schlaegt einen Vertrag vor. Er erscheint als Vorschlag im Reiter Vertraege; ein
    bestehender Vertrag wird dadurch nie ueberschrieben, nur um fehlende Angaben ergaenzt."""
    _cloud_allowed(policy.PROPOSE, False)
    contract = vertraege.normalize({**body, "ist_vertrag": True})
    if not contract:
        raise HTTPException(400, "Name oder Anbieter fehlt")
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        waiting = sum(c["status"] == "vorschlag" for c in vertraege.list_contracts(conn))
        if waiting >= aufgaben.MAX_EXTERNAL_OPEN:
            raise HTTPException(429, f"Es warten schon {waiting} Vertrags-Vorschläge")
        contract_id = vertraege.save(conn, contract, status="vorschlag", source="Claude (MCP)")
    return {"id": contract_id, "status": "Vorschlag wartet im Reiter Verträge auf Bestätigung"}


@kern.app.get("/cloud/vorgaenge")
def cloud_threads(user: str = Depends(kern.login)) -> list[dict]:
    """Vorgaenge mit Zahl der Eintraege. Gesperrte Kategorien erscheinen ohne Namen."""
    _cloud_allowed("cloud.vorgaenge", True)
    locked = local_only_categories()
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        rows = vorgaenge.overview(conn)
    return [{"id": r["id"], "nur_lokal": True, "kategorie": r["kategorie"]}
            if r["kategorie"] in locked else
            {"id": r["id"], "adresse": f"vorgang:{r['id']}", "nur_lokal": False, "name": redact(r["name"]),
             "kategorie": r["kategorie"], "status": r["status"], "eintraege": r["eintraege"],
             "offen": r["offen"], "von": r["von"], "bis": r["bis"]} for r in rows]


@kern.app.get("/cloud/vorgang/{thread_id}")
def cloud_thread(thread_id: int, user: str = Depends(kern.login)) -> dict:
    """Zeitleiste eines Vorgangs, geschwaerzt. Eintraege aus gesperrten Kategorien fehlen."""
    _cloud_allowed("cloud.vorgaenge", True)
    locked = local_only_categories()
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        data = kern._thread_errors(lambda: vorgaenge.timeline(conn, thread_id))
        if data["kategorie"] in locked:
            return {"id": thread_id, "nur_lokal": True, "kategorie": data["kategorie"]}
        doc_ids = [e["dokument_id"] for e in data["eintraege"] if e["dokument_id"]]
        cats = dict(conn.execute("SELECT paperless_id, coalesce(kategorie, 'Sonstiges') "
                                 "FROM dokument WHERE paperless_id = ANY(%s)", (doc_ids,)).fetchall())
    entries = [{"adresse": e["adresse"], "datum": e["datum"], "art": e["quelle"], "titel": redact(e["titel"]),
                "text": redact(e["text"])[:400], "absender": e["absender"],
                "status": e["status"], "auch_in": [o["name"] for o in e["auch_in"]]}
               for e in data["eintraege"] if cats.get(e["dokument_id"], "") not in locked]
    return {"id": thread_id, "adresse": f"vorgang:{thread_id}", "nur_lokal": False, "name": redact(data["name"]),
            "kategorie": data["kategorie"], "beschreibung": redact(data["beschreibung"]),
            "eintraege": entries, "ausgelassen": len(data["eintraege"]) - len(entries)}


def _cloud_task_rows(conn) -> list[dict]:
    """Angenommene Aufgaben, wie Claude sie sehen darf: ohne gesperrte Kategorien, geschwaerzt."""
    locked = local_only_categories()
    rows = aufgaben.list_tasks(conn, "angenommen")
    # Auch eine eigene Aufgabe bleibt verborgen, wenn sie an einem gesperrten Vorgang haengt
    hidden = {row[0] for row in conn.execute(
        "SELECT x.aufgabe_id FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
        "WHERE x.aufgabe_id IS NOT NULL AND v.kategorie = ANY(%s)", (sorted(locked),))}
    shown = [t for t in rows
             if (t["kategorie"] or "Sonstiges") not in locked and t["id"] not in hidden]
    threads = vorgaenge.of_tasks(conn, [t["id"] for t in shown])
    return [{"id": t["id"], "adresse": adressen.of_task(t), "titel": redact(t["titel"]), "faellig": t["faellig"],
             "geplant": t["geplant"], "absender": t["absender"], "kategorie": t["kategorie"],
             "wiederholung": t["wiederholung"] or "", "vorgaenge": threads.get(t["id"], [])}
            for t in shown]


@kern.app.get("/cloud/aufgaben")
def cloud_tasks(user: str = Depends(kern.login)) -> list[dict]:
    """Offene, angenommene Aufgaben ohne die aus gesperrten Kategorien."""
    _cloud_allowed("cloud.vorgaenge", True)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return _cloud_task_rows(conn)


@kern.app.get("/cloud/vertraege")
def cloud_contracts(user: str = Depends(kern.login)) -> dict:
    """Vertraege und Abos mit Kosten und Kuendigungsfristen. Standardmaessig gesperrt."""
    _cloud_allowed("cloud.vertraege", False)
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        vertraege.ensure_schema(conn)
        rows = vertraege.list_contracts(conn)
    shown = [{"adresse": f"vertrag:{c['id']}", "name": c["name"], "anbieter": c["anbieter"], "art": c["art"], "status": c["status"],
              "betrag_eur": c["betrag_eur"], "turnus": c["turnus"], "richtung": c["richtung"],
              "monatlich_eur": c["monatlich_eur"], "kuendigen_bis": c["kuendigen_bis"],
              "endet_am": c["endet_am"]} for c in rows if c["status"] != "vorschlag"]
    return {"vertraege": shown, "summe": vertraege.summary(rows)}


@kern.app.get("/cloud/adresse/{address}")
def cloud_address(address: str, user: str = Depends(kern.login)) -> dict:
    """Schlaegt eine Adresse fuer Claude nach, mit denselben Grenzen wie die uebrigen Abfragen: Briefe
    nur aus freigegebenen Kategorien und geschwaerzt, Vorgaenge, Aufgaben und Vertraege nur mit ihrer
    Freigabe. E-Mails, Termine und deine Kommentare bleiben auf diesem Rechner."""
    if adressen.UUID.match(address.strip().lower()):   # Zahlungen und Splitwise-Karten auch ueber ihre UUID
        with connect() as conn:
            address = adressen.resolve(conn, address)
    try:
        kind, ref = adressen.parse(address)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if kind == "brief":
        return kern.cloud_document(ref, user)
    if kind == "vorgang":
        return cloud_thread(ref, user)
    if kind == "aufgabe":
        found = [task for task in cloud_tasks(user) if task["id"] == ref]
        if not found:
            raise HTTPException(404, f"{address} ist keine angenommene Aufgabe oder nicht freigegeben.")
        return found[0]
    if kind == "vertrag":
        found = [contract for contract in cloud_contracts(user)["vertraege"] if contract["adresse"] == f"vertrag:{ref}"]
        if not found:
            raise HTTPException(404, f"{address} gibt es nicht oder er ist nur ein Vorschlag.")
        return found[0]
    if kind == "wissen":   # dieselben Grenzen wie bei der Wissenssuche
        reads = policy.claude_reads_knowledge()
        with connect() as conn:
            wissen.ensure_schema(conn)
            row = conn.execute("SELECT thema, text, ort, status FROM wissen WHERE id = %s", (ref,)).fetchone()
        if reads and row and row[3] == "aktiv" and (reads == "alles" or row[2] == "online"):
            return {"adresse": f"wissen:{ref}", "thema": redact(row[0]), "text": redact(row[1])}
        raise HTTPException(404, f"{address} gibt es nicht oder er ist für Claude nicht freigegeben.")
    if kind in ("zahlung", "splitwise"):   # nur mit der Freigabe fuer Zahlungen, geschwaerzt
        _cloud_allowed(policy.PAYMENTS, False, PAYMENTS_NAME)
        with connect() as conn:
            api_zahlungen._payments(conn)
            if kind == "splitwise":
                return api_zahlungen._cloud_card(api_zahlungen._card_or_404(conn, ref))
            try:
                return api_zahlungen._cloud_payment(zahlungen.get(conn, ref))
            except LookupError as exc:
                raise HTTPException(404, f"{address} gibt es nicht.") from exc
    return {"adresse": f"{kind}:{ref}", "nur_lokal": True,
            "hinweis": "E-Mails und Termine sind für Claude nicht freigegeben. Der Nutzer sieht sie in der App."}
