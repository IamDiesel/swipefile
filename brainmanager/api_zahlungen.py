"""Zahlungen und Splitwise: Kontoauszug einlesen, Zahlungen ablegen, Splitwise-Karten vorlegen, entscheiden und uebertragen; dazu die Sicht fuer Claude.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_zahlungen.<name>.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta

import psycopg
from fastapi import Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from . import api as kern
from .core import adressen, amazon, aufgaben, einstellungen, policy, splitwisekarten, zahlungen
from .core.db import connect
from .core.policy import redact
from .modules.splitwise import splitwise


# Zahlungen: alle gebuchten Umsaetze aus dem Kontoauszug, abgelegt und durchsuchbar (core/zahlungen.py).
# Splitwise: die Karten zu Amazon-Zahlungen ab dem Stichtag, zum Wischen (core/splitwisekarten.py). Geteilt wird in einer
# Splitwise-Gruppe oder mit einer Person; uebertragen wird nur mit dem Schalter in den Einstellungen.

def _payments(conn: psycopg.Connection) -> None:
    """Die Tabellen fuer Zahlungen und Karten. Angelegt werden sie beim Start (core/tabellen.py); hier wird nur geprueft."""
    splitwisekarten.ensure_schema(conn)


def _splitwise_state() -> dict:
    """Ob Splitwise bereit ist und wohin geteilt wird. Die Mitglieder sind zwischengespeichert, damit die Karte ohne
    Abfrage zeichnen kann; beim Uebertragen holt BrainManager sie frisch."""
    import json as _json
    cfg = splitwise.config()
    target = einstellungen.get_text(splitwise.TARGET)
    kind, _, ref = target.partition(":")
    try:
        members = _json.loads(einstellungen.get_text(splitwise.MEMBERS) or "[]")
    except ValueError:
        members = []
    me = einstellungen.get_text(splitwise.ME)
    ready_target = kind in ("gruppe", "freund") and ref.isdigit() and me.isdigit() and members
    return {"eingerichtet": cfg.ready, "uebertragen": einstellungen.get(splitwise.SETTING),
            "ziel": {"art": kind, "id": int(ref), "name": einstellungen.get_text(splitwise.TARGET_NAME)} if ready_target else None,
            "ich": int(me) if me.isdigit() else None, "mitglieder": members if ready_target else []}


def _splitwise_error(exc: Exception) -> HTTPException:
    return HTTPException(502, str(exc))


_reconcile_state: dict = {"zeit": 0.0, "fehler": "", "ergebnis": None}


def _reconcile_now(conn: psycopg.Connection, force: bool = False) -> dict | None:
    """Gleicht alle offenen Karten mit Splitwise ab: eine Abfrage fuer den ganzen Zeitraum, hoechstens alle 5 Minuten."""
    state = _splitwise_state()
    if not (state["eingerichtet"] and state["ziel"]):
        return None
    if not force and time.time() - _reconcile_state["zeit"] < 300:
        return _reconcile_state["ergebnis"]
    _reconcile_state["zeit"] = time.time()
    span = splitwisekarten.reconcile_span(conn)
    if not span:   # keine offenen Karten: nichts abzugleichen, das ist kein Fehler
        _reconcile_state.update(fehler="", ergebnis={"sicher": 0, "unsicher": 0, "keiner": 0, "offen": 0})
        return _reconcile_state["ergebnis"]
    target = state["ziel"]
    try:
        with splitwise.Client(splitwise.config()) as client:
            expenses = client.expenses_between(*span, group_id=target["id"] if target["art"] == "gruppe" else None,
                                               friend_id=target["id"] if target["art"] == "freund" else None)
    except splitwise.SplitwiseError as exc:
        _reconcile_state["fehler"] = str(exc)
        return None
    _reconcile_state.update(fehler="", ergebnis=splitwisekarten.reconcile(conn, expenses))
    return _reconcile_state["ergebnis"]


def _cards_fresh(conn: psycopg.Connection, force: bool = False) -> dict | None:
    """Vor dem Zeigen der Karten: Bestellungen aus neuen Mails ergaenzen, fehlende Karten anlegen, mit Splitwise abgleichen."""
    zahlungen.enrich(conn)
    splitwisekarten.make_cards(conn)
    return _reconcile_now(conn, force)


# Aeltere Amazon-Mails: Der normale Abruf schaut nur ein paar Tage zurueck. Fuer Karten ab dem Stichtag werden die
# Bestell- und Versandmails von Amazon gezielt nachgeholt (nur lesend, ohne Karte im Eingang), damit auf der Karte
# steht, was bestellt wurde.
_amazon_mails: dict = {"laeuft": False, "gesucht_ab": None, "gesucht_bis": None, "neu": 0, "gefunden": 0, "fehler": ""}
AMAZON_SEARCHED = "splitwise.mails_ab"   # so weit zurueck wurde schon gesucht (bleibt ueber einen Neustart)
AMAZON_UNTIL = "splitwise.mails_bis"     # an diesem Tag wurde zuletzt gesucht
_amazon_lock = threading.Lock()
AMAZON_LEAD = 7   # so viele Tage vor dem Stichtag: bestellt wird vor der Abbuchung


def _cards_without_order(conn: psycopg.Connection) -> int:
    """Offene Splitwise-Karten, bei denen noch nicht bekannt ist, was bestellt wurde."""
    return conn.execute("SELECT count(*) FROM splitwise_karte k JOIN zahlung z ON z.id = k.zahlung_id "
                        "WHERE k.stand = 'offen' AND jsonb_array_length(coalesce(z.bestellung->'artikel', '[]'::jsonb)) = 0").fetchone()[0]


def _amazon_mail_job(since: date) -> None:
    if not _amazon_lock.acquire(blocking=False):
        return
    _amazon_mails.update(laeuft=True, fehler="", ab=since.isoformat())
    try:
        plugin = kern.modules.get("mail")
        if plugin is None or not hasattr(plugin, "fetch_from"):
            raise RuntimeError("Es ist kein Postfach eingerichtet.")
        with connect() as conn:
            known = aufgaben.known_entries(conn, "mail")
            before = _cards_without_order(conn)
        entries, errors = plugin.fetch_from(amazon.SENDERS, since, date.today() + timedelta(days=1), known)
        with connect() as conn:
            new = aufgaben.store_entries(conn, entries)
            _payments(conn)
            zahlungen.enrich(conn)
            splitwisekarten.make_cards(conn)   # Beschreibungen mit Produktnamen
            found = max(0, before - _cards_without_order(conn))
        earliest = min(filter(None, [since.isoformat(), _amazon_mails.get("gesucht_ab") or einstellungen.get_text(AMAZON_SEARCHED, "")]))
        _amazon_mails.update(neu=new, gefunden=found, fehler="; ".join(f"{name}: {text}" for name, text in errors.items())[:300])
        if not errors:   # nur dann gilt der Zeitraum als durchsucht
            _amazon_mails.update(gesucht_ab=earliest, gesucht_bis=date.today().isoformat())
            einstellungen.put(AMAZON_SEARCHED, earliest)
            einstellungen.put(AMAZON_UNTIL, date.today().isoformat())
        if new and not kern._prepare_state["laeuft"]:
            threading.Thread(target=kern._prepare_all, daemon=True).start()   # als "nur Archiv" ablegen, ohne KI
    except Exception as exc:
        _amazon_mails["fehler"] = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        _amazon_mails["laeuft"] = False
        _amazon_lock.release()


def _amazon_mails_start(conn: psycopg.Connection, force: bool = False) -> None:
    """Startet das Nachholen, wenn offene Karten ohne Bestellung da sind und der Zeitraum noch nicht durchsucht ist:
    weiter zurueck (frueherer Stichtag) oder die Zeit seit der letzten Suche, wenn die laenger her ist, als der normale
    Mailabruf zurueckschaut."""
    if _amazon_mails["laeuft"]:
        return
    since = amazon.search_from(splitwisekarten.cutoff() - timedelta(days=AMAZON_LEAD),
                               _amazon_mails["gesucht_ab"] or einstellungen.get_text(AMAZON_SEARCHED, "") or None,
                               _amazon_mails.get("gesucht_bis") or einstellungen.get_text(AMAZON_UNTIL, "") or None, date.today(), force)
    _amazon_mails["gesucht_ab"] = _amazon_mails["gesucht_ab"] or einstellungen.get_text(AMAZON_SEARCHED, "") or None
    if since is None:
        return
    plugin = kern.modules.get("mail")
    if plugin is None or plugin.status().get("zustand") != "bereit":
        return
    if _cards_without_order(conn) or force:
        _amazon_mails["laeuft"] = True   # gleich sichtbar, nicht erst, wenn der Faden laeuft
        threading.Thread(target=_amazon_mail_job, args=(since,), daemon=True).start()


@kern.app.get("/api/zahlungen")
def payments_list(q: str = "", richtung: str = "", monat: str = "", splitwise: str = "", limit: int = 100, offset: int = 0,
                  user: str = Depends(kern.login)) -> dict:
    """Alle Zahlungen zum Blaettern und Filtern, neueste zuerst. splitwise: drin | offen | nicht | ohne."""
    words = [word for word in q.strip()[:200].split() if word][:6]
    with connect() as conn:
        _payments(conn)
        out = zahlungen.listing(conn, words=words, direction=richtung, month=monat, limit=limit, offset=offset, card=splitwise)
        ids = [p["id"] for p in out["zahlungen"]]
        cards = dict(conn.execute("SELECT zahlung_id, id FROM splitwise_karte WHERE zahlung_id = ANY(%s)", (ids,)).fetchall()) if ids else {}
        states = dict(conn.execute("SELECT id, stand FROM splitwise_karte WHERE zahlung_id = ANY(%s)", (ids,)).fetchall()) if ids else {}
        links = adressen.links_of_many(conn, [p["adresse"] for p in out["zahlungen"]])
    for payment in out["zahlungen"]:
        card = cards.get(payment["id"])
        payment["karte"] = {"adresse": f"splitwise:{card}", "stand": states.get(card)} if card else None
        payment["haengt_an"] = links.get(payment["adresse"], [])
    return out


@kern.app.post("/api/zahlungen/import")
async def payments_import(request: Request, user: str = Depends(kern.login)) -> dict:
    """Ein CSV-Export des Kontos (Feld: datei). Alle gebuchten Umsaetze werden abgelegt; zu Amazon-Zahlungen ab dem Stichtag
    entstehen Splitwise-Karten, die gleich mit Splitwise abgeglichen werden."""
    fields, files = await kern.api_import._read_form(request)
    if len(files) != 1:
        raise HTTPException(400, "Bitte genau eine CSV-Datei wählen.")
    name, data = files[0]
    force = fields.get("doppelte") == "einlesen"   # vermutlich doppelte Buchungen trotzdem einlesen

    def work() -> dict:
        with connect() as conn:
            _payments(conn)
            try:
                out = zahlungen.import_csv(conn, name, data, force)
            except zahlungen.CsvError as exc:
                raise HTTPException(400, str(exc)) from exc
            out["karten"] = splitwisekarten.make_cards(conn)
            out["abgleich"] = _reconcile_now(conn, force=True)
            out["abgleich_fehler"] = _reconcile_state["fehler"]
            return out
    return await run_in_threadpool(work)


class ManualPayment(BaseModel):
    datum: str
    betrag: str
    empfaenger: str = ""
    zweck: str = ""
    splitwise: bool = False          # gleich als Splitwise-Karte in den Stapel legen
    teilbetrag: str | None = None
    notiz: str | None = None


def _manual_payment(conn: psycopg.Connection, body: ManualPayment, by: str) -> dict:
    """Traegt eine Zahlung von Hand ein und legt sie auf Wunsch gleich als Splitwise-Karte vor. ValueError bei Unsinn."""
    row = zahlungen.add_manual(conn, body.datum, body.betrag, body.empfaenger, body.zweck)
    out = {"ok": True, "zahlung": zahlungen.public(row), "karte": None}
    if body.splitwise:
        try:
            card, _new = splitwisekarten.offer(conn, row["id"], by, note=body.notiz or body.zweck or None, part=body.teilbetrag or None)
        except ValueError:   # der Teilbetrag passt nicht: die Zahlung wieder herausnehmen, nichts Halbes hinterlassen
            zahlungen.delete_manual(conn, row["id"])
            raise
        try:
            _reconcile_now(conn, True)
        except Exception:
            pass
        out["karte"] = _card_out(conn, splitwisekarten.get(conn, card["id"]))
    return out


@kern.app.post("/api/zahlungen")
def payment_add(body: ManualPayment, user: str = Depends(kern.login)) -> dict:
    """Eine Zahlung von Hand eintragen, die nicht im Kontoauszug steht (z. B. bar bezahlt)."""
    with connect() as conn:
        _payments(conn)
        try:
            return _manual_payment(conn, body, "ich")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


@kern.app.delete("/api/zahlungen/{ref}")
def payment_delete(ref: str, user: str = Depends(kern.login)) -> dict:
    """Loescht eine von Hand eingetragene Zahlung (nicht die aus dem Kontoauszug)."""
    with connect() as conn:
        _payments(conn)
        try:
            zahlungen.delete_manual(conn, ref)
        except LookupError as exc:
            raise HTTPException(404, "Diese Zahlung gibt es nicht.") from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@kern.app.post("/api/zahlungen/import/{import_id}/rueckgaengig")
def payments_import_undo(import_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        _payments(conn)
        try:
            gone = zahlungen.undo_import(conn, import_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"ok": True, "entfernt": gone, "behalten": conn.execute("SELECT count(*) FROM zahlung WHERE import_id = %s", (import_id,)).fetchone()[0]}


@kern.app.get("/api/zahlungen/{ref}")
def payment_get(ref: str, user: str = Depends(kern.login)) -> dict:
    """Eine Zahlung ueber Nummer oder UUID, mit ihrer Splitwise-Karte."""
    with connect() as conn:
        _payments(conn)
        try:
            row = zahlungen.get(conn, ref)
        except (LookupError, ValueError) as exc:
            raise HTTPException(404, "Diese Zahlung gibt es nicht.") from exc
        card = splitwisekarten.rows(conn, "k.zahlung_id = %s", (row["id"],))
    return {**zahlungen.public(row), "karte": splitwisekarten.public(card[0]) if card else None}


@kern.app.get("/api/splitwise")
def cards_list(user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        _payments(conn)
        _cards_fresh(conn)
        _amazon_mails_start(conn)
        out = splitwisekarten.overview(conn)
        for key in ("offen", "vorgemerkt", "entschieden"):
            _with_receipts(conn, out[key])
    out["splitwise"] = _splitwise_state()
    out["abgleich_fehler"] = _reconcile_state["fehler"]
    out["mails"] = dict(_amazon_mails)
    return out


@kern.app.get("/api/splitwise/mails")
def cards_mails_state(user: str = Depends(kern.login)) -> dict:
    """Wie weit das Nachholen aelterer Amazon-Mails ist."""
    return dict(_amazon_mails)


class MailSearchBody(BaseModel):
    erneut: bool = True


@kern.app.post("/api/splitwise/mails")
def cards_mails_search(body: MailSearchBody, user: str = Depends(kern.login)) -> dict:
    """Sucht jetzt im Postfach nach den Amazon-Mails ab dem Stichtag (nur lesend)."""
    plugin = kern.modules.get("mail")
    if plugin is None or plugin.status().get("zustand") != "bereit":
        raise HTTPException(400, "Es ist kein Postfach eingerichtet.")
    with connect() as conn:
        _payments(conn)
        _amazon_mails_start(conn, force=body.erneut)
    return dict(_amazon_mails)


@kern.app.post("/api/splitwise/abgleichen")
def cards_reconcile(user: str = Depends(kern.login)) -> dict:
    """Jetzt alle offenen Karten mit Splitwise abgleichen."""
    with connect() as conn:
        _payments(conn)
        result = _cards_fresh(conn, force=True)
    if _reconcile_state["fehler"]:
        raise HTTPException(502, _reconcile_state["fehler"])
    if result is None:
        state = _splitwise_state()
        raise HTTPException(400, "Zum Abgleichen fehlt " + ("der API-Schlüssel unter „Konten“." if not state["eingerichtet"] else "noch die Gruppe oder Person, mit der du teilst."))
    return result


class CutoffBody(BaseModel):
    tag: date


@kern.app.post("/api/splitwise/stichtag")
def cards_cutoff(body: CutoffBody, user: str = Depends(kern.login)) -> dict:
    """Ab welchem Tag Zahlungen eine Splitwise-Karte bekommen. Offene Karten davor verschwinden."""
    with connect() as conn:
        _payments(conn)
        out = splitwisekarten.set_cutoff(conn, body.tag)
    _reconcile_state["zeit"] = 0.0
    return {**out, "stichtag": body.tag.isoformat()}


class CardDecision(BaseModel):
    aktion: str                      # teilen | nicht | schon_drin | zurueck
    beschreibung: str = ""
    zahler: int | None = None        # wer bezahlt hat; leer: ich
    modus: str = "gleich"            # gleich | voll | prozent
    voll: int | None = None          # bei "voll": wer den vollen Betrag schuldet
    prozent: dict[str, str] | None = None   # bei "prozent": Splitwise-Kennung -> Prozent
    trotzdem: bool = False           # teilen, obwohl Splitwise eine gleiche Ausgabe hat
    splitwise_id: int | None = None  # bei "schon_drin": welche Ausgabe in Splitwise es ist
    notiz: str | None = None         # was es war; leer: unveraendert
    teilbetrag: str | None = None    # nur so viel teilen ("60,00"); "" = der ganze Betrag; leer: unveraendert


class CardFields(BaseModel):
    beschreibung: str | None = None
    notiz: str | None = None
    teilbetrag: str | None = None


class CardOffer(CardFields):
    belege: list[str] = []           # Briefe und Mails (brief:12, mail:88), die als Beleg an die Karte gehaengt werden


def _with_receipts(conn: psycopg.Connection, cards: list[dict]) -> list[dict]:
    """Haengt an jede Karte ihre Belege: was ueber eine Verknuepfung an ihr haengt (Briefe, Mails)."""
    for card in cards:
        card["belege"] = [{key: item.get(key) for key in ("adresse", "art", "art_name", "titel", "absender", "datum", "verknuepfung_id")}
                          for item in adressen.linked_to(conn, card["adresse"])]
    return cards


def _card_out(conn: psycopg.Connection, row: dict) -> dict:
    return _with_receipts(conn, [splitwisekarten.public(row)])[0]


RECEIPT_KINDS = ("brief", "mail", "eintrag")


def _attach_receipts(conn: psycopg.Connection, card_id: int, addresses: list[str]) -> list[str]:
    """Haengt Briefe und Mails als Beleg an eine Karte. Was es nicht gibt oder kein Schreiben ist, wird uebergangen."""
    done = []
    for address in addresses[:5]:
        try:
            out = kern.api_artefakte._link(conn, str(address).strip(), f"splitwise:{card_id}")
            done.append(str(address).strip())
        except (ValueError, LookupError):
            continue
    return done


def _card_or_404(conn: psycopg.Connection, ref: str | int) -> dict:
    try:
        return splitwisekarten.get(conn, ref)
    except (LookupError, ValueError) as exc:
        raise HTTPException(404, "Diese Splitwise-Karte gibt es nicht.") from exc


def _members_now(client, state: dict) -> list[dict]:
    """Die Beteiligten, frisch aus Splitwise: die Gruppe oder ich und der Freund. Ich stehe vorne."""
    me = client.me()
    target = state["ziel"]
    if target["art"] == "gruppe":
        members = client.group(target["id"])["mitglieder"]
    else:
        friend = next((f for f in client.friends() if f["id"] == target["id"]), None)
        if not friend:
            raise splitwise.SplitwiseError("Diese Person ist in Splitwise nicht (mehr) unter deinen Freunden.")
        members = [me, friend]
    if me["id"] not in [m["id"] for m in members]:
        raise splitwise.SplitwiseError("Du bist in dieser Splitwise-Gruppe nicht (mehr) Mitglied.")
    return sorted(members, key=lambda m: m["id"] != me["id"])


def _transfer(conn: psycopg.Connection, row: dict, description: str, how: dict, force: bool, by: str = "ich") -> dict:
    """Legt die Ausgabe in Splitwise an, mit dem Teilbetrag, wenn es einen gibt. Findet die Pruefung eine gleiche
    Ausgabe, wird nichts angelegt."""
    state = _splitwise_state()
    target = state["ziel"]
    amount = splitwisekarten.amount_of(row)
    with splitwise.Client(splitwise.config()) as client:
        members = _members_now(client, state)
        shares = splitwisekarten.split(amount, members, members[0]["id"], how)
        if not force:
            same = splitwisekarten.matches(row, client.expenses_near(row["datum"], group_id=target["id"] if target["art"] == "gruppe" else None,
                                                                     friend_id=target["id"] if target["art"] == "freund" else None))
            if same:
                return {"ok": False, "doppelt": same[:5], "karte": splitwisekarten.public(row)}
        made = client.create(cost=amount, description=description, day=row["datum"], shares=shares,
                             group_id=target["id"] if target["art"] == "gruppe" else 0, currency=row["waehrung"] or "EUR")
    done = splitwisekarten.decide(conn, row["id"], "geteilt", description=description, how=how, shares=shares,
                                  target=f"{target['art']}:{target['id']}", splitwise_id=made["id"], by=by)
    return {"ok": True, "uebertragen": True, "karte": _card_out(conn, done)}


def _card_decide(conn: psycopg.Connection, row: dict, body: CardDecision, by: str = "ich") -> dict:
    """Eine Entscheidung zu einer Karte, aus der Oberflaeche oder von Claude. ValueError bei Unsinn.
    Notiz und Teilbetrag, wenn mitgeschickt, gelten vor der Entscheidung."""
    if body.notiz is not None or body.teilbetrag is not None:
        row = splitwisekarten.update_fields(conn, row["id"], note=body.notiz if body.notiz is not None else splitwisekarten.KEEP,
                                            part=body.teilbetrag if body.teilbetrag is not None else splitwisekarten.KEEP)
    if body.aktion == "teilen":
        if row["stand"] == "geteilt":
            raise ValueError("Diese Karte ist schon in Splitwise eingetragen.")
        description = body.beschreibung.strip() or row["beschreibung"] or "Zahlung"
        how = splitwisekarten.plan(body.zahler, body.modus, body.voll, body.prozent)
        state = _splitwise_state()
        if state["ziel"]:   # gleich pruefen, damit eine unmoegliche Aufteilung nicht erst beim Uebertragen auffaellt
            shares = splitwisekarten.split(splitwisekarten.amount_of(row), state["mitglieder"], state["ich"], how)
        elif how["zahler"] or how["modus"] != "gleich":
            raise ValueError("Ohne gewählte Gruppe geht nur „ich habe bezahlt, gleichmäßig geteilt“.")
        else:
            shares = None
        if state["eingerichtet"] and state["uebertragen"] and state["ziel"]:
            try:
                return _transfer(conn, row, description, how, body.trotzdem, by)
            except splitwise.SplitwiseError as exc:
                raise _splitwise_error(exc) from exc
        done = splitwisekarten.decide(conn, row["id"], "vorgemerkt", description=description, how=how, shares=shares,
                                      target=f"{state['ziel']['art']}:{state['ziel']['id']}" if state["ziel"] else "", by=by)
        why = ("Splitwise ist noch nicht eingerichtet" if not state["eingerichtet"] else
               "Übertragen ist in den Einstellungen aus" if not state["uebertragen"] else "Es ist noch keine Gruppe zum Teilen gewählt")
        return {"ok": True, "uebertragen": False, "grund": why, "karte": _card_out(conn, done)}
    target = {"nicht": "nicht_teilen", "schon_drin": "schon_drin", "zurueck": "offen"}.get(body.aktion)
    if not target:
        raise ValueError("Unbekannte Entscheidung.")
    sid = body.splitwise_id if target == "schon_drin" else None
    if target == "offen":
        _reconcile_state["zeit"] = 0.0   # beim naechsten Laden neu abgleichen, damit andere Kandidaten erscheinen
    return {"ok": True, "karte": _card_out(conn, splitwisekarten.decide(conn, row["id"], target, splitwise_id=sid, by=by))}


@kern.app.post("/api/splitwise/{ref}/entscheidung")
def cards_decide(ref: str, body: CardDecision, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        _payments(conn)
        row = _card_or_404(conn, ref)
        try:
            return _card_decide(conn, row, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


@kern.app.post("/api/splitwise/{ref}/felder")
def cards_fields(ref: str, body: CardFields, user: str = Depends(kern.login)) -> dict:
    """Beschreibung, Notiz ("was war es?") und Teilbetrag einer Karte, bevor sie entschieden wird."""
    with connect() as conn:
        _payments(conn)
        row = _card_or_404(conn, ref)
        try:
            done = splitwisekarten.update_fields(conn, row["id"], description=body.beschreibung, note=body.notiz, part=body.teilbetrag)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "karte": _card_out(conn, done)}


def _offer(conn: psycopg.Connection, ref: str, body: CardOffer, by: str) -> dict:
    try:
        row, new = splitwisekarten.offer(conn, ref, by, description=body.beschreibung, note=body.notiz, part=body.teilbetrag)
    except LookupError as exc:
        raise HTTPException(404, "Diese Zahlung gibt es nicht.") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    attached = _attach_receipts(conn, row["id"], body.belege)
    if new:
        try:   # gleich abgleichen: steht sie schon in Splitwise, ist sie damit erledigt
            _reconcile_now(conn, True)
        except Exception:
            pass
        row = splitwisekarten.get(conn, row["id"])
    return {"ok": True, "neu": new, "belege": attached, "karte": _card_out(conn, row)}


@kern.app.post("/api/zahlungen/{ref}/splitwise")
def payment_offer(ref: str, body: CardOffer, user: str = Depends(kern.login)) -> dict:
    """Legt eine Abbuchung als Splitwise-Karte in den Stapel, egal von wem und wann (der Stichtag gilt nur fuer die
    automatischen Amazon-Karten). Mit Beschreibung, Notiz, Teilbetrag und Belegen."""
    with connect() as conn:
        _payments(conn)
        return _offer(conn, ref, body, "ich")


@kern.app.get("/api/splitwise/{ref}/abgleich")
def cards_compare(ref: str, user: str = Depends(kern.login)) -> dict:
    """Ausgaben in Splitwise mit demselben Betrag, datiert von 4 Tagen vor bis 3 Monate nach der Buchung. Liest nur."""
    state = _splitwise_state()
    if not (state["eingerichtet"] and state["ziel"]):
        return {"geprueft": False, "treffer": []}
    with connect() as conn:
        _payments(conn)
        row = _card_or_404(conn, ref)
    target = state["ziel"]
    try:
        with splitwise.Client(splitwise.config()) as client:
            found = splitwisekarten.matches(row, client.expenses_near(row["datum"], group_id=target["id"] if target["art"] == "gruppe" else None,
                                                                      friend_id=target["id"] if target["art"] == "freund" else None))
    except splitwise.SplitwiseError as exc:
        return {"geprueft": False, "treffer": [], "fehler": str(exc)}
    return {"geprueft": True, "treffer": found[:5]}


@kern.app.post("/api/splitwise/uebertragen")
def cards_transfer_marked(user: str = Depends(kern.login)) -> dict:
    """Uebertraegt die vorgemerkten Karten. Solche mit einer gleichen Ausgabe in Splitwise bleiben vorgemerkt."""
    state = _splitwise_state()
    if not (state["eingerichtet"] and state["uebertragen"] and state["ziel"]):
        raise HTTPException(400, "Zum Übertragen braucht es den API-Schlüssel, den Schalter in den Einstellungen und eine Gruppe zum Teilen.")
    done, doubles, problems = 0, [], []
    with connect() as conn:
        _payments(conn)
        for row in splitwisekarten.rows(conn, "k.stand = 'vorgemerkt'", (), "ORDER BY z.datum, k.id"):
            try:
                out = _transfer(conn, row, row["beschreibung"], row["aufteilung"] or splitwisekarten.plan(), False, row.get("entschieden_von") or "ich")
            except splitwise.SplitwiseError as exc:
                return {"ok": False, "uebertragen": done, "doppelt": doubles, "fehler": str(exc)}
            except ValueError as exc:   # z. B. die gewaehlte Person ist nicht mehr in der Gruppe
                problems.append(f"{row['beschreibung']}: {exc}")
                continue
            if out["ok"]:
                done += 1
            else:
                doubles.append(out["karte"]["id"])
    return {"ok": True, "uebertragen": done, "doppelt": doubles, "fehler": "; ".join(problems)}


@kern.app.get("/api/splitwise/ziele")
def cards_targets(user: str = Depends(kern.login)) -> dict:
    """Deine Gruppen und Freunde in Splitwise, zum Auswaehlen, wohin geteilt wird."""
    try:
        with splitwise.Client(splitwise.config()) as client:
            return {"ich": client.me(), "gruppen": client.groups(), "freunde": client.friends()}
    except splitwise.SplitwiseError as exc:
        raise _splitwise_error(exc) from exc


class TargetBody(BaseModel):
    art: str = ""     # gruppe | freund | leer: keine Auswahl
    id: int = 0


@kern.app.post("/api/splitwise/ziel")
def cards_target(body: TargetBody, user: str = Depends(kern.login)) -> dict:
    import json as _json
    if body.art not in ("gruppe", "freund") or body.id <= 0:
        for key in (splitwise.TARGET, splitwise.TARGET_NAME, splitwise.MEMBERS):
            einstellungen.put(key, "")
        return _splitwise_state()
    try:
        with splitwise.Client(splitwise.config()) as client:
            me = client.me()
            if body.art == "gruppe":
                found = client.group(body.id)
                name, members = found["name"], found["mitglieder"]
            else:
                friend = next((f for f in client.friends() if f["id"] == body.id), None)
                if not friend:
                    raise HTTPException(404, "Diese Person ist nicht unter deinen Freunden in Splitwise.")
                name, members = friend["name"], [me, friend]
    except splitwise.SplitwiseError as exc:
        raise _splitwise_error(exc) from exc
    if me["id"] not in [m["id"] for m in members]:
        raise HTTPException(400, "Du bist in dieser Gruppe nicht Mitglied.")
    members = sorted(members, key=lambda m: m["id"] != me["id"])
    einstellungen.put(splitwise.ME, str(me["id"]))
    einstellungen.put(splitwise.TARGET, f"{body.art}:{body.id}")
    einstellungen.put(splitwise.TARGET_NAME, name[:120])
    einstellungen.put(splitwise.MEMBERS, _json.dumps(members, ensure_ascii=False))
    _reconcile_state["zeit"] = 0.0   # mit der neuen Gruppe gleich neu abgleichen
    return _splitwise_state()


# ---- Zahlungen und Splitwise-Karten fuer Claude (nur mit Freigabe, geschwaerzt) ------------------

def _cloud_payment(row: dict) -> dict:
    sign = "-" if row["richtung"] == "ab" else "+"
    items = ((row.get("bestellung") or {}).get("artikel")) or []
    return {"adresse": f"zahlung:{row['id']}", "uuid": str(row["uuid"]), "datum": row["datum"].isoformat(), "betrag": f"{sign}{row['betrag']:.2f}",
            "waehrung": row["waehrung"], "empfaenger": redact(row["empfaenger"]), "verwendungszweck": redact(row["zweck"]),
            "buchungstext": row["buchungstext"], "produkte": [{"name": redact(i["name"]), "menge": i["menge"], "preis": i.get("preis")} for i in items]}


def _cloud_card(row: dict) -> dict:
    check = row.get("abgleich") or {}
    return {"adresse": f"splitwise:{row['id']}", "uuid": str(row["uuid"]), "stand": row["stand"], "beschreibung": redact(row["beschreibung"]),
            "datum": row["datum"].isoformat(), "betrag": f"{row['betrag']:.2f}", "waehrung": row["waehrung"], "empfaenger": redact(row["empfaenger"]),
            "zahlung": f"zahlung:{row['zahlung_id']}",
            "produkte": [{"name": redact(i["name"]), "menge": i["menge"], "preis": i.get("preis")} for i in ((row.get("bestellung") or {}).get("artikel") or [])],
            "abgleich": {"stand": check.get("stand"), "kandidaten": [{"splitwise_id": t["id"], "beschreibung": redact(t.get("beschreibung", "")),
                                                                      "betrag": t.get("betrag"), "datum": t.get("datum")} for t in check.get("treffer", [])]},
            "aufteilung": row.get("aufteilung"), "anteile": row.get("anteile"),
            "notiz": redact(row.get("notiz") or ""), "teilbetrag": f"{row['teilbetrag']:.2f}" if row.get("teilbetrag") is not None else None,
            "vorgelegt_von": row.get("vorgelegt_von"), "entschieden_von": row.get("entschieden_von")}


@kern.app.get("/cloud/zahlungen")
def cloud_payments(q: str = "", monat: str = "", anzahl: int = 50, user: str = Depends(kern.login)) -> dict:
    """Zahlungen fuer Claude: nur mit der Freigabe "Claude darf Zahlungen lesen", geschwaerzt."""
    kern.api_cloud._cloud_allowed(policy.PAYMENTS, False, kern.api_cloud.PAYMENTS_NAME)
    words = [word for word in q.strip()[:200].split() if word][:6]
    with connect() as conn:
        _payments(conn)
        where, params = zahlungen.search_where(words)
        if re.fullmatch(r"\d{4}-\d{2}", monat or ""):
            where += " AND to_char(z.datum, 'YYYY-MM') = %s"
            params.append(monat)
        found = zahlungen.rows(conn, where, tuple(params), "ORDER BY datum DESC, id DESC LIMIT %s" % max(1, min(anzahl, 200)))
    return {"zahlungen": [_cloud_payment(r) for r in found]}


@kern.app.get("/cloud/splitwise")
def cloud_cards(user: str = Depends(kern.login)) -> dict:
    """Die offenen Splitwise-Karten fuer Claude, mit Kandidaten aus dem Abgleich und der Gruppe, in der geteilt wird."""
    kern.api_cloud._cloud_allowed(policy.PAYMENTS, False, kern.api_cloud.PAYMENTS_NAME)
    with connect() as conn:
        _payments(conn)
        _cards_fresh(conn)
        open_rows = splitwisekarten.rows(conn, "k.stand = 'offen'", (), "ORDER BY z.datum, k.id")
        counts = dict(conn.execute("SELECT stand, count(*) FROM splitwise_karte GROUP BY stand").fetchall())
    state = _splitwise_state()
    return {"offen": [_cloud_card(r) for r in open_rows], "anzahl_je_stand": counts,
            "teilen_in": {"name": redact(state["ziel"]["name"]), "mitglieder": [{"id": m["id"], "name": redact(m["name"]), "ich": m["id"] == state["ich"]}
                                                                               for m in state["mitglieder"]]} if state["ziel"] else None,
            "uebertragen_an": state["uebertragen"], "darf_entscheiden": policy.cloud_may(policy.SPLITWISE),
            "darf_vorlegen": policy.cloud_may(policy.PROPOSE),
            "hinweis": "Entscheiden mit splitwise_entscheiden. Teilen legt die Ausgabe nur dann in Splitwise an, wenn uebertragen_an wahr ist; "
                       "sonst wird sie vorgemerkt. Andere Zahlungen legst du auf Zuruf des Nutzers mit splitwise_vorlegen in den Stapel."}


@kern.app.get("/cloud/splitwise/{ref}")
def cloud_card(ref: str, user: str = Depends(kern.login)) -> dict:
    kern.api_cloud._cloud_allowed(policy.PAYMENTS, False, kern.api_cloud.PAYMENTS_NAME)
    with connect() as conn:
        _payments(conn)
        return _cloud_card(_card_or_404(conn, ref))


@kern.app.post("/cloud/splitwise/{ref}/entscheidung")
def cloud_card_decide(ref: str, body: CardDecision, user: str = Depends(kern.login)) -> dict:
    """Claude entscheidet eine Karte: nur mit "Claude darf Zahlungen lesen" und "Claude darf Splitwise-Karten erledigen"."""
    kern.api_cloud._cloud_allowed(policy.PAYMENTS, False, kern.api_cloud.PAYMENTS_NAME)
    kern.api_cloud._cloud_allowed(policy.SPLITWISE, False, kern.api_cloud.SPLITWISE_NAME)
    with connect() as conn:
        _payments(conn)
        row = _card_or_404(conn, ref)
        try:
            out = _card_decide(conn, row, body, "claude")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        fresh = splitwisekarten.get(conn, row["id"])
    return {**{k: v for k, v in out.items() if k != "karte"}, "karte": _cloud_card(fresh)}


@kern.app.post("/cloud/zahlungen/{ref}/splitwise")
def cloud_payment_offer(ref: str, body: CardOffer, user: str = Depends(kern.login)) -> dict:
    """Claude legt eine Abbuchung als Splitwise-Karte vor, auf deinen Zuruf: nur mit "Claude darf Zahlungen lesen" und
    "Claude darf ... vorschlagen". Entscheiden tust du (oder Claude mit "Claude darf Splitwise-Karten erledigen")."""
    kern.api_cloud._cloud_allowed(policy.PAYMENTS, False, kern.api_cloud.PAYMENTS_NAME)
    kern.api_cloud._cloud_allowed(policy.PROPOSE, False, kern.api_cloud.PROPOSE_NAME)
    with connect() as conn:
        _payments(conn)
        out = _offer(conn, ref, body, "claude")
        fresh = splitwisekarten.get(conn, out["karte"]["id"])
    return {"ok": True, "neu": out["neu"], "belege": out["belege"], "karte": _cloud_card(fresh)}
