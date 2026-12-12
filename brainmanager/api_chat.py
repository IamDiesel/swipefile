"""Auftrag an die KI und KI-Chat: was das Modell zu sehen bekommt, was es vorschlaegt und wie Vorschlaege uebernommen werden.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_chat.<name>.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date, timedelta
from decimal import Decimal

import psycopg
from fastapi import Depends, HTTPException
from pydantic import BaseModel

from . import api as kern
from .ai import fortschritt
from .ai.base import DataClass, ProviderUnavailable
from .core import (adressen, archiv, aufgaben, auftrag, chatmodelle, empfehlung, gespraeche, listen, modellwahl, nachschlagen, verdichtung, policy, schlagworte, splitwisekarten, steuer, summen,
                   vertraege, vorgaenge, wissen, zahlungen, vertragsabgleich)
from .core.db import connect
from .core.policy import cloud_view, local_only_categories, redact
from .core.search import query_terms


class OrderBody(BaseModel):
    auftrag: str
    text: str = ""
    bild: str = ""


class OrderAccept(BaseModel):
    vorgaenge: list[dict] = []   # neue Vorgaenge
    zuordnen: list[dict] = []    # ein Eintrag an einen Vorgang, Vertrag, Termin oder eine Aufgabe
    notizen: list[dict] = []     # eine Notiz in die Zeitleiste eines Vorgangs
    vertraege: list[dict] = []
    aufgaben: list[dict] = []
    merken: list[dict] = []
    ordnen: list[dict] = []
    splitwise: list[dict] = []   # Zahlungen, die als Splitwise-Karte in den Stapel sollen
    zahlungen: list[dict] = []   # Zahlungen, die von Hand eingetragen werden (z. B. vom Kassenzettel)
    ort: str = "lokal"   # woher das Gespraech kam: Wissen aus einem Online-Gespraech ist dort schon bekannt


@kern.app.post("/api/auftrag")
def order_propose(body: OrderBody, user: str = Depends(kern.login)) -> dict:
    """Die lokale KI liest dein Material und schlaegt vor, was sie eintragen wuerde. Es wird
    nichts gespeichert; ein Bild wird nur lokal gelesen und nicht aufbewahrt."""
    try:
        material = body.text
        seen = ""
        if body.bild:
            seen = auftrag.read_image(*auftrag.decode_image(body.bild))
            material = (material + "\n\n" + seen).strip()
        out = auftrag.propose(kern._local_extract("auftrag"), body.auftrag, material, date.today())
    except auftrag.OrderError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ProviderUnavailable as exc:
        raise HTTPException(502, f"Die lokale KI ist nicht erreichbar: {exc}") from exc
    out["erkannter_text"] = seen[:1500]
    return out


class ChatBody(BaseModel):
    text: str = ""
    bilder: list[str] = []
    verlauf: list[dict] = []
    modell: str = ""
    aufwand: str = ""
    bereich: str = ""   # "steuer:2026": nur die Unterlagen dieses Steuerjahrs; "vorgang:7": das Gespraech gehoert zu diesem Vorgang
    gespraech: int | None = None   # ein gespeichertes Gespraech des Vorgangs: Frage und Antwort werden dort angehaengt
    geoeffnet: str = ""   # Adresse des Eintrags, den du beim Fragen offen hast ("brief:412"): "das hier" meint ihn
    bezug: list[str] = []   # weitere Eintraege, die du der KI mitgibst (Sammelkorb im Chat), hoechstens sechs
    kurz: str = ""   # Zusammenfassung des frueheren Gespraechs; verlauf enthaelt dann nur, was danach kam
    zitate: list[dict] = []   # fruehere Nachrichten, die du zitierst ({rolle, text}), hoechstens sechs
    verdichten: str = ""   # Verdichtungsstufe (verdichtung.LEVELS); leer: die Vorgabe aus den Einstellungen
    fortschritt: str | None = None   # Kennung, unter der das Chatfenster den Stand der Anfrage abfragt


def _chat_models() -> dict:
    """Alle waehlbaren Modelle. Vorgewaehlt ist das Modell, das du fuer das Gespraech eingestellt hast."""
    found = chatmodelle.catalog(kern.router.local, kern.router.cloud, ocr=auftrag.ocr_available(),
                                cloud_ready=kern.sync_cloud_key(),
                                more_local=tuple(kern.llamacpp.servers) if kern.llamacpp else ())
    local = [m["id"] for m in found["modelle"] if m["ort"] == "lokal"]
    if local:
        found["standard"] = modellwahl.chosen("chat", local, found["standard"] if found["standard"] in local else local[0])
    return found


@kern.app.get("/api/chat/modelle")
def chat_models(user: str = Depends(kern.login)) -> dict:
    """Die waehlbaren Modelle mit dem, was jedes kann. Die Oberflaeche richtet sich danach. Dazu die
    Verdichtungsstufen mit Erklaerung und den Vorgaben fuer Chat und Karte (gelten fuer alle lokalen Modelle)."""
    return {**_chat_models(), "verdichten": {"stufen": verdichtung.levels(), "hinweis": verdichtung.NOTE,
                                             "vorgabe": {"chat": verdichtung.default("chat"), "karte": verdichtung.default("karte")}}}


STAND_CHARS = 4400         # so viel vom Stand geht ins Gespraech; auftrag.chat schneidet bei 4500 hart ab
STAND_CHARS_OPENED = 2900  # hast du einen Eintrag offen, braucht der den Platz (auftrag.chat: 3000)
OPENED_LETTER = 5200       # bis zu dieser Laenge kommt ein offener Brief ganz ins Gespraech (auftrag.chat: OPENED_CHARS)
ABOUT_CONTRACTS = re.compile(r"vertrag|vertr[aä]ge|\babos?\b|abonnement|versicher|police|rente|mitglied|k[uü]ndig|beitr[aä]g|tarif|laufzeit", re.I)
ABOUT_FILING = re.compile(r"ordne|zuordn|zugeordnet|b[uü]ndel|schlagwort|vorgang|vorg[aä]nge|vorschl[aä]g|abgelegt|ablage", re.I)


def _contract_line(contract: dict, online: bool, detail: bool) -> str:
    """Ein Vertrag als Zeile fuer das Gespraech. Ein Online-Modell bekommt dieselben Angaben wie ueber MCP
    (keine Sparte, kein Guthaben). detail: mit Anbieter, Fristen und Guthaben; sonst nur Name, Art und Beitrag."""
    kind = contract.get("art") or "vertrag"
    branch = "" if online else vertragsabgleich.SPARTE_NAMES.get(contract.get("sparte") or "", "")
    label = f"{kind.capitalize()}, {branch}" if branch and branch.lower() != kind else kind.capitalize()
    parts = [f"- Vertrag vertrag:{contract['id']}: {contract['name']} ({label})"]
    if contract["betrag_eur"]:
        income = " (Einnahme)" if contract.get("richtung") == "einnahme" else ""
        parts.append(f"{contract['betrag_eur']} EUR {contract['turnus']}{income}".strip())
    if detail:
        if contract.get("anbieter") and contract["anbieter"].lower() not in contract["name"].lower():
            parts.append(f"Anbieter {contract['anbieter']}")
        if contract.get("kuendigen_bis"):
            parts.append(f"kuendigen bis {contract['kuendigen_bis']}")
        if contract.get("endet_am"):
            parts.append(f"endet am {contract['endet_am']}")
        if not online and contract.get("guthaben_eur"):
            as_of = f", Stand {contract['guthaben_stand']}" if contract.get("guthaben_stand") else ""
            parts.append(f"{contract.get('guthaben_art') or 'Guthaben'} {contract['guthaben_eur']} EUR{as_of}")
    return ", ".join(parts)


def _chat_context(conn, today: date, online: bool = False, question: str = "", room: int = STAND_CHARS) -> str:
    """Was das Modell im Gespraech ueber deinen Stand weiss: offene Aufgaben, alle laufenden Vertraege
    und die Ablage. Ein lokales Modell sieht alles. Ein Online-Modell sieht genau das, was du
    Claude auch ueber MCP freigegeben hast: Aufgaben ohne gesperrte Kategorien und geschwaerzt,
    Vertraege nur mit eigener Freigabe.

    question: worum es gerade geht (die letzten Nachrichten). Der Platz ist begrenzt, deshalb steht
    ausfuehrlich da, wonach gefragt ist: bei Vertragsfragen die Vertraege mit Anbieter, Fristen und
    Guthaben, bei Fragen zum Ordnen die Ablage nach Absender. Das jeweils andere steht knapp da, und
    die Vertraege stehen vor der Ablage, damit sie nie abgeschnitten werden. room: so viele Zeichen
    sind Platz; passen die ausfuehrlichen Vertragszeilen nicht hinein, stehen sie knapp da, aber alle."""
    lines = []
    tasks: list[dict] = []
    if not online:
        tasks = aufgaben.list_tasks(conn, "angenommen")
    elif policy.cloud_may("cloud.vorgaenge", True):
        tasks = kern.api_cloud._cloud_task_rows(conn)
    tasks.sort(key=lambda task: task["geplant"] or task["faellig"] or "9999")
    for task in tasks[:15]:
        day = task["geplant"] or task["faellig"]
        lines.append(f"- Aufgabe: {task['titel']}" + (f" (bis {day})" if day else ""))
    if not online:
        waiting = len(aufgaben.list_tasks(conn, "offen"))
        if waiting:
            lines.append(f"- {waiting} Karten warten im Eingang auf eine Entscheidung")
    if not online or policy.cloud_may("cloud.vertraege"):
        running = [c for c in vertraege.list_contracts(conn, today) if c["status"] == "aktiv"]
        running.sort(key=lambda c: (c.get("art") or "", c.get("sparte") or "", c["name"].lower()))
        if running:
            lines.append(f"- Laufende Vertraege, Abos, Versicherungen und Mitgliedschaften: {len(running)}. Das sind alle; "
                         "weitere kennt die App nicht.")
        size = lambda rows: sum(len(row) + 1 for row in rows)
        listed = [_contract_line(contract, online, bool(ABOUT_CONTRACTS.search(question))) for contract in running[:60]]
        if size(lines) + size(listed) > room:
            listed = [_contract_line(contract, online, False) for contract in running[:60]]
        lines.extend(listed)
    if not online or policy.cloud_may("cloud.vorgaenge", True):
        lines.extend(_chat_filing(conn, online, detail=bool(ABOUT_FILING.search(question))))
    while lines and sum(len(line) + 1 for line in lines) > room:   # zu viel: Das Letzte faellt weg, nie eine halbe Zeile
        lines.pop()
    return "\n".join(lines)


def _chat_filing(conn, online: bool, detail: bool = True) -> list[str]:
    """Fuer das Gespraech: welche Vorgaenge es gibt und welche abgelegten Schreiben noch keinem
    zugeordnet sind, zusammengefasst nach Absender. Ein Online-Modell sieht es geschwaerzt und ohne
    gesperrte Kategorien. detail=False: nur die Vorgaenge und die Zahl der nicht zugeordneten; die
    Aufstellung nach Absender kommt, sobald es ums Ordnen geht."""
    clean = redact if online else (lambda text: text)
    locked = local_only_categories() if online else set()
    lines = []
    names = vorgaenge.names(conn)
    if names:   # so viele Namen, wie Platz ist: Eine einzige ueberlange Zeile fiele sonst als Ganzes aus dem Stand
        shown, room = [], 1500 if detail else 700
        for name in (clean(name) for name in names[:40]):
            if shown and sum(len(item) + 2 for item in shown) + len(name) > room:
                break
            shown.append(name)
        more = f"; und {len(names) - len(shown)} weitere" if len(names) > len(shown) else ""
        lines.append("- Vorhandene Vorgaenge: " + "; ".join(shown) + more)
    hints = [row for row in vorgaenge.suggestions(conn, limit=500) if row.get("kategorie") not in locked]
    if hints and not detail:
        lines.append(f"- {len(hints)} abgelegte Schreiben sind keinem Vorgang zugeordnet, die KI hat aber einen "
                     "vorgeschlagen (\"nicht zugeordnete\").")
    elif hints:
        groups: dict[str, list[dict]] = {}
        for row in hints:
            groups.setdefault(row["absender"] or "ohne Absender", []).append(row)
        lines.append(f"- {len(hints)} abgelegte Schreiben sind keinem Vorgang zugeordnet, die KI hat aber einen "
                     "vorgeschlagen (\"nicht zugeordnete\"). Nach Absender:")
        for sender, rows in sorted(groups.items(), key=lambda pair: -len(pair[1]))[:18]:
            proposed = list(dict.fromkeys(row["vorgang"] for row in rows))[:3]
            lines.append(f"  - {clean(sender)[:40]}: {len(rows)}, z. B. \"{clean(rows[0]['titel'])[:50]}\"; "
                         f"vorgeschlagen: {', '.join(clean(name) for name in proposed)}")
        if len(groups) > 18:
            lines.append(f"  - und {len(groups) - 18} weitere Absender")
    tags = schlagworte.all_tags(conn)
    if tags:
        lines.append("- Schlagworte an abgelegten Schreiben: " + ", ".join(f"{t['name']} ({t['anzahl']})" for t in tags[:12]))
    return lines


def _thread_of(conn, value: str) -> tuple[int | None, str]:
    """Ein Vorgang aus Adresse ("vorgang:7") oder Name: (Nummer, Name). Nummer None: Es gibt ihn (noch) nicht."""
    value = " ".join(str(value or "").split())
    if adressen.PATTERN.match(value.lower()) and value.lower().startswith("vorgang:"):
        row = conn.execute("SELECT id, name FROM vorgang WHERE id = %s", (int(value.split(":")[1]),)).fetchone()
        return (row[0], row[1]) if row else (None, "")
    row = conn.execute("SELECT id, name FROM vorgang WHERE schluessel = %s", (vorgaenge.key_of(vorgaenge.clean_name(value)),)).fetchone()
    return (row[0], row[1]) if row else (None, value)


def _resolve_links(conn, out: dict) -> None:
    """Prueft die Vorschlaege zum Zuordnen, Anlegen und Notieren und schreibt dazu, was hinter den Adressen steht.
    Was es nicht gibt, faellt weg: Das Modell erfindet manchmal eine Adresse."""
    names = set()
    for item in out.get("vorgaenge") or []:
        known, _ = _thread_of(conn, item["name"])
        if known is None:
            names.add(item["name"].lower())
    out["vorgaenge"] = [item for item in out.get("vorgaenge") or [] if item["name"].lower() in names]
    kept = []
    for item in out.get("zuordnen") or []:
        source = adressen.describe(conn, item["adresse"]) if adressen.PATTERN.match(item["adresse"]) else None
        if source is None:
            continue
        if item["ziel"]:
            target = adressen.describe(conn, item["ziel"])
            if target is None:
                continue
            label = f"{target['art_name']} „{target['titel'] or target['adresse']}“"
        else:
            thread_id, name = _thread_of(conn, item["vorgang"])
            item = {**item, "ziel": f"vorgang:{thread_id}" if thread_id else "", "vorgang": name}
            label = f"Vorgang „{name}“" + ("" if thread_id else " (neu)")
        kept.append({**item, "titel": f"{source['art_name']} „{source['titel'] or source['adresse']}“", "ziel_titel": label})
    out["zuordnen"] = kept
    notes = []
    for item in out.get("notizen") or []:
        thread_id, name = _thread_of(conn, item["vorgang"])
        if name:
            notes.append({**item, "vorgang": name, "vorgang_id": thread_id})
    out["notizen"] = notes


def _resolve_ordering(conn, items: list[dict], online: bool) -> list[dict]:
    """Sucht zu jedem Ordnungs-Vorschlag des Modells die gemeinten Schreiben heraus. Das Modell
    nennt nur ein Suchwort; welche Schreiben es trifft, entscheidet die App und zeigt es dir."""
    locked = local_only_categories() if online else set()
    hints = None
    for item in items:
        words = [word.lower() for word in item["suche"].split()[:4]]
        if item["bereich"] == "ablage":
            rows = schlagworte.filed(conn, words=tuple(words), limit=200)
        else:
            hints = hints if hints is not None else vorgaenge.suggestions(conn, limit=500)
            rows = [row for row in hints if all(
                word in f"{row['titel']} {row['absender']} {row['vorgang']} {' '.join(row['schlagworte'])}".lower()
                for word in words)][:200]
        rows = [row for row in rows if row.get("kategorie") not in locked]
        clean = redact if online else (lambda text: text)   # diese Zeilen sieht das Modell in der naechsten Runde wieder
        item.update(aufgabe_ids=[row["aufgabe_id"] for row in rows], anzahl=len(rows),
                    beispiele=[row["titel"][:70] for row in rows[:4]],
                    schreiben=[{"adresse": adressen.of_task(row), "titel": clean(row["titel"][:90]), "absender": clean(row["absender"][:60]), "datum": row["datum"]}
                               for row in rows[:8]])
    return items


REFERENCED_SQL = (
    "SELECT a.id, coalesce(d.titel, e.titel, a.titel), coalesce(d.absender, e.absender, ''), "
    "coalesce(d.datum, e.empfangen::date, a.erstellt::date), coalesce(d.kategorie, ''), coalesce(d.dokumenttyp, ''), "
    "coalesce(d.kurzfassung, left(e.text, 400), a.notiz, ''), "
    "CASE WHEN a.paperless_id IS NOT NULL THEN 'brief' WHEN e.art IS NOT NULL THEN e.art ELSE 'aufgabe' END, "
    "a.paperless_id, a.eintrag_id "
    "FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id LEFT JOIN eintrag e ON e.id = a.eintrag_id "
    "WHERE a.id = ANY(%s) ORDER BY 4 DESC NULLS LAST")


def _chat_referenced(conn, history: list[dict], online: bool) -> str:
    """Die Schreiben aus dem juengsten Vorschlag des Gespraechs, mit Datum und Kurzfassung. Die Seite
    schickt nur ihre Nummern zurueck; gelesen werden sie hier, mit denselben Grenzen wie ueberall:
    Ein Online-Modell bekommt nur Briefe freigegebener Kategorien, geschwaerzt."""
    ids: list[int] = []
    for turn in reversed(history[-auftrag.MAX_TURNS:]):
        refs = turn.get("bezug") if isinstance(turn, dict) and turn.get("rolle") == "ki" else None
        if isinstance(refs, list) and refs:
            ids = [int(ref) for ref in refs[:8] if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit())]
            break
    if not ids:
        return ""
    try:
        rows = conn.execute(REFERENCED_SQL, (ids,)).fetchall()
    except Exception:   # darf das Gespraech nie verhindern
        conn.rollback()
        return ""
    locked = local_only_categories() if online else set()
    lines = []
    for task_id, title, sender, day, category, kind, brief, source, doc_id, entry_id in rows:
        if online and (source != "brief" or (category or "Sonstiges") in locked):
            continue
        address = adressen.of_task({"id": task_id, "dokument_id": doc_id, "eintrag_id": entry_id, "quelle": source})
        head = " | ".join(part for part in (address, title, sender, day.isoformat() if day else "", kind, category) if part)
        line = f"- {head}\n  Kurzfassung: {' '.join((brief or '-').split())[:320]}"
        lines.append(redact(line) if online else line)
    return "\n".join(lines)




def _chat_payments(conn, text: str, online: bool) -> str:
    """Zahlungen und Splitwise-Karten, die zur Nachricht passen (nach Woertern, Betraegen oder Monat), und der Stand der Karten.
    Die lokale KI sieht sie immer, eine Online-KI nur mit der Freigabe "Claude darf Zahlungen lesen", geschwaerzt."""
    if online and not policy.cloud_may(policy.PAYMENTS):
        return ""
    try:
        if not conn.execute("SELECT to_regclass('splitwise_karte')").fetchone()[0]:
            return ""
        lines = []
        lowered = text.lower()
        terms = [t for t in query_terms(text) if t not in ("zahlung", "zahlungen", "splitwise", "karte", "karten", "betrag", "euro")]
        amounts = [a.replace(".", "").replace(",", ".") for a in re.findall(r"\b\d{1,5}(?:[.,]\d{2})\b", text)]
        if terms or amounts:
            clauses, params = [], []
            for term in terms:
                clauses.append("(z.empfaenger || ' ' || z.zweck || ' ' || coalesce(z.bestellung::text, '')) ILIKE %s")
                params.append(f"%{term}%")
            for amount in amounts:
                clauses.append("z.betrag = %s::numeric")
                params.append(amount)
            score = " + ".join(f"({c})::int" for c in clauses)
            found = conn.execute(f"SELECT id FROM zahlung z WHERE {' OR '.join(clauses)} ORDER BY ({score}) DESC, datum DESC LIMIT 12", (*params, *params)).fetchall()
            rows = [zahlungen.get(conn, pid) for (pid,) in found]
            if rows:
                lines.append("- Zahlungen aus dem Kontoauszug, die zur Nachricht passen (Adresse zahlung:N):")
                for row in rows:
                    lines.append("  - " + (" | ".join(f"{k}: {v}" for k, v in kern.api_zahlungen._cloud_payment(row).items() if v not in (None, "", [])) if online
                                           else zahlungen.describe_line(row)))
        if "splitwise" in lowered or "teilen" in lowered or "geteilt" in lowered:
            counts = dict(conn.execute("SELECT stand, count(*) FROM splitwise_karte GROUP BY stand").fetchall())
            lines.append("- Splitwise-Karten (Zahlungen zum Teilen): " + ", ".join(f"{n} {k}" for k, n in counts.items()) if counts else "- Noch keine Splitwise-Karten")
            for row in splitwisekarten.rows(conn, "k.stand = 'offen'", (), "ORDER BY z.datum DESC LIMIT 10"):
                lines.append("  - " + (" | ".join(f"{k}: {v}" for k, v in kern.api_zahlungen._cloud_card(row).items() if v not in (None, "", [], {})) if online
                                       else splitwisekarten.describe_line(row)))
        return "\n".join(lines)
    except Exception:   # darf das Gespraech nie verhindern
        conn.rollback()
        return ""


def _chat_opened(conn, address: str, online: bool, thread_id: int | None, room: int = 0, query: str = "",
                 condense: bool = True, notes: list[dict] | None = None) -> str:
    """Der Eintrag, den der Nutzer beim Fragen offen hat. Es gelten dieselben Regeln wie fuer genannte Eintraege:
    Ein lokales Modell sieht ihn ganz, ein Online-Modell nur, was freigegeben ist. Gehoert das Gespraech schon
    zu diesem Vorgang, steht er im Stand und kommt hier nicht noch einmal."""
    address = (address or "").strip().lower()
    if not adressen.PATTERN.match(address) or address == f"vorgang:{thread_id}":
        return ""
    kind, ref = adressen.parse(address)
    if kind == "vorgang":   # der Vorgang mit Zeitleiste und Notizen, knapper als im Gespraech am Vorgang
        return kern.api_notizen.chat_thread(conn, ref, online, opened=True)
    if kind == "brief" and not online:   # ein offener Brief kommt ganz mit, wenn er passt; sonst Anfang und Abschnitte zum Nachfordern
        text = nachschlagen.letter(conn, ref, room or OPENED_LETTER, query, kern._search_ollama.embed, condense, notes)   # zu lang: verdichtet
        return f"{_chat_named(conn, address, online)}\n  Text: {text}" if text else _chat_named(conn, address, online)
    return _chat_named(conn, address, online)


def _chat_named(conn, text: str, online: bool) -> str:
    """Die Eintraege, deren Adresse in der Nachricht steht (brief:412, termin:15, ...). Ein lokales Modell
    bekommt sie mit Kurzfassung, Verknuepfungen und deinen Kommentaren. Ein Online-Modell bekommt nur
    Briefe freigegebener Kategorien, geschwaerzt, und nichts von Mails, Terminen oder Kommentaren."""
    lines, hidden = [], []
    for address in adressen.find_all(text):
        try:
            if not online:
                found = adressen.detail(conn, address)
                lines.append(found or f"- {address}: gibt es nicht")
                continue
            kind, ref = adressen.parse(address)
            if kind in ("zahlung", "splitwise"):
                if not policy.cloud_may(policy.PAYMENTS):
                    hidden.append(address)
                    continue
                view = kern.api_zahlungen._cloud_card(splitwisekarten.get(conn, ref)) if kind == "splitwise" else kern.api_zahlungen._cloud_payment(zahlungen.get(conn, ref))
                lines.append("- " + " | ".join(f"{key}: {value}" for key, value in view.items() if value not in (None, "", [], {})))
                continue
            if kind == "notiz":
                note = kern.api_notizen.cloud_note(conn, ref)
                (lines if note else hidden).append(note or address)
                continue
            row = conn.execute(f"SELECT {', '.join(kern.DOC_COLUMNS)} FROM dokument WHERE paperless_id = %s", (ref,)).fetchone() if kind == "brief" else None
            view = cloud_view(dict(zip(kern.DOC_COLUMNS, row))) if row else None
            if not view or view.get("nur_lokal"):
                hidden.append(address)
                continue
            lines.append("- " + " | ".join(str(part) for part in (address, view["titel"], view["absender"], view["datum"], view["dokumenttyp"], view["kategorie"]) if part)
                         + f"\n  Kurzfassung: {view['kurzfassung'] or '-'}")
        except Exception:   # darf das Gespraech nie verhindern
            conn.rollback()
    if hidden:
        lines.append("- Nicht freigegeben fuer die Online-KI (nur lokal einsehbar): " + ", ".join(hidden))
    return "\n".join(lines)


def _tax_scope(scope: str) -> int | None:
    """Das Steuerjahr aus dem Bereich eines Gespraechs ("steuer:2026"), sonst None."""
    kind, _, value = (scope or "").partition(":")
    return int(value) if kind == "steuer" and value.isdigit() and 2000 <= int(value) <= 2100 else None


def _chat_tax(conn, year: int, online: bool) -> str:
    """Die Belegliste eines Steuerjahrs fuer das Gespraech. Ein Online-Modell bekommt nur Briefe
    freigegebener Kategorien, geschwaerzt, und keine Mails: wie ueberall sonst."""
    steuer.ensure_schema(conn)
    items = steuer.receipts(conn, year)
    if online:
        locked = local_only_categories()
        items = [{**item, "titel": redact(item["titel"]), "absender": redact(item["absender"]), "hinweis": redact(item["hinweis"])}
                 for item in items if item["quelle"] == "brief" and (item["kategorie"] or "Sonstiges") not in locked]
    return steuer.context(items, year)


def _chat_archive(conn, question: str, online: bool, only: set | None = None) -> list[dict]:
    """Textstellen aus Briefen und Mails, die zur Nachricht passen. Ein lokales Modell bekommt
    alles. Ein Online-Modell bekommt, was Claude auch ueber MCP lesen darf: Auszuege aus Briefen
    freigegebener Kategorien, geschwaerzt, und keine Mail-Inhalte. only: nur diese Schreiben."""
    try:
        found = archiv.passages(conn, question, kern._search_ollama.embed, limit=5, only=only,
                                locked=local_only_categories() if online else frozenset(), mails=not online)
    except Exception:   # die Suche darf das Gespraech nie verhindern
        conn.rollback()
        return []
    if online:
        for item in found:
            item.update(titel=redact(item["titel"]), text=redact(item["text"]))
    return found




def sees(model: dict | None) -> bool:
    """Kann das Modell Bilder selbst ansehen (nicht nur deren erkannten Text)?"""
    can = (model or {}).get("faehigkeiten") or {}
    return bool(can.get("bilder")) and can.get("bilder_art") != "text"


def look_up(request: dict, size: dict[str, int] | None = None, query: str = "", condense: bool = True,
            notes: list[dict] | None = None) -> str | tuple[str, list]:
    """Fuehrt aus, was ein lokales Modell nachschlagen will. Seiten kommen als Bilder aus Paperless.
    size: wie viel Text das Fenster des Modells fasst (nachschlagen.sizes); query: die Frage des Nutzers, nach der zu
    lange Briefe verdichtet werden, wenn das Modell keinen Fokus nennt."""
    size = size or nachschlagen.sizes(0)
    with connect() as conn:
        text = nachschlagen.run(conn, request, budget=size["budget"], whole=size["whole"], query=query,
                                embed=kern._search_ollama.embed, condense=condense, notes=notes)
    if not request.get("seiten"):
        return text
    from . import api_import   # erst hier: braucht die Anmeldung an Paperless
    note, images = nachschlagen.pages(request, lambda doc_id: api_import._paperless().download(doc_id))
    return f"{text}\n\n{note}".strip(), images


def _chat_knowledge(conn, query: str, online: bool) -> str:
    """Passendes Wissen fuer eine Chat-Nachricht. Ein Online-Modell bekommt nur Eintraege mit dem
    Ort "online", nur mit Freigabe, und geschwaerzt."""
    reads = policy.claude_reads_knowledge() if online else "alles"
    if not reads:
        return ""
    wissen.ensure_schema(conn)
    found = wissen.relevant(conn, query, online=reads == "online", embed=kern._embed_or_none())
    return wissen.block(found, redact if online else (lambda text: text))


@kern.app.post("/api/chat")
def chat_tracked(body: ChatBody, user: str = Depends(kern.login)) -> dict:
    with fortschritt.track(body.fortschritt):
        return chat(body, user)


def chat(body: ChatBody, user: str) -> dict:
    """Gespraech mit dem gewaehlten Modell. Es antwortet und kann Vertraege und Aufgaben
    vorschlagen; gespeichert wird erst ueber /api/auftrag/uebernehmen. Bilder werden nicht aufbewahrt,
    das Gespraech nur, wenn es zu einem Vorgang gehoert (body.gespraech). Was ein Modell darf, steht in seinen Faehigkeiten und wird hier
    geprueft, nicht nur in der Oberflaeche."""
    today = date.today()
    model = chatmodelle.find(_chat_models(), body.modell)
    if model is None:
        raise HTTPException(400, "Dieses Modell steht nicht zur Wahl. Lade die Seite neu.")
    can, online = model["faehigkeiten"], model["ort"] == "online"
    size = nachschlagen.sizes(0 if online else int(can.get("kontext") or 0))   # Platz fuer Text nach dem Fenster des Modells
    choice = verdichtung.chosen(body.verdichten, "chat")   # wie stark zu Langes verdichtet wird
    condense, condensed = verdichtung.condenses(choice), []   # condensed: was verdichtet wurde (Zeile unter der Antwort)
    if len(body.bilder) > can["bilder"]:
        raise HTTPException(400, f"{model['name']} nimmt keine Bilder an." if not can["bilder"]
                            else f"{model['name']} nimmt höchstens {can['bilder']} Bilder je Nachricht.")
    if body.aufwand and body.aufwand not in [level["wert"] for level in can["aufwand"]]:
        raise HTTPException(400, f"{model['name']} kennt diese Aufwandsstufe nicht.")
    try:
        pictures = [auftrag.decode_image(data) for data in body.bilder]
        seen, images = "", []
        if can["bilder_art"] == "text":
            texts = [auftrag.read_image(raw, suffix) for raw, suffix in pictures]
            if pictures and not any(len(text) >= 3 for text in texts):
                raise auftrag.OrderError("In den Bildern war kein Text zu erkennen")
            seen = "\n\n".join(text if len(texts) == 1 else f"Bild {n}:\n{text}"
                                for n, text in enumerate(texts, 1))
        else:
            if online and any(len(raw) > chatmodelle.MAX_CLOUD_IMAGE_BYTES for raw, _ in pictures):
                raise auftrag.OrderError("Für die Online-KI darf ein Bild höchstens 3,5 MB groß sein")
            images = [(raw, auftrag.MEDIA_TYPES[suffix]) for raw, suffix in pictures]
        context = knowledge = referenced = named = opened = ""
        archive: list[dict] = []
        calc = listed = None
        with connect() as conn:
            aufgaben.ensure_schema(conn)
            kern.api_vertraege._contracts(conn)
            tax_year, thread_id = _tax_scope(body.bereich), kern.api_notizen.thread_scope(body.bereich)
            # worum es geht: diese Nachricht und deine beiden davor ("ja, mach das" meint das Thema von eben)
            topic = "\n".join([body.text] + [str(t.get("text") or "") for t in body.verlauf if isinstance(t, dict) and t.get("rolle") == "du"][-2:])
            if can["stand"]:
                context = (kern.api_notizen.chat_thread(conn, thread_id, online) if thread_id is not None
                           else _chat_context(conn, today, online, topic, STAND_CHARS_OPENED if body.geoeffnet.strip() else STAND_CHARS)
                           if tax_year is None else _chat_tax(conn, tax_year, online))
                money = _chat_payments(conn, f"{body.text}\n{seen[:300]}", online) if tax_year is None else ""
                if money:
                    context = f"{context}\n{money}".strip()
            knowledge = _chat_knowledge(conn, f"{body.text}\n{seen[:500]}", online)
            only = steuer.sources(conn, tax_year) if tax_year is not None else None
            archive = _chat_archive(conn, body.text, online, only) if can["stand"] and body.text.strip() else []
            referenced = _chat_referenced(conn, body.verlauf, online) if can["stand"] else ""
            # was im Sammelkorb liegt, geht vor dem, was im Text steht (zusammen hoechstens sechs Eintraege)
            given = " ".join(address for address in body.bezug[:6] if adressen.PATTERN.match(str(address).strip().lower()))
            named = _chat_named(conn, f"{given}\n{body.text}", online) if can["stand"] else ""
            opened = (_chat_opened(conn, body.geoeffnet, online, thread_id, size["opened"], body.text, condense, condensed)
                      if can["stand"] else "")
            if opened and body.geoeffnet.strip().lower() in adressen.find_all(body.text):
                opened = ""   # schon mit seiner Adresse genannt: nicht doppelt
            if can["stand"]:   # deine Notizen, die zur Frage passen: im Vorgangs-Gespraech stehen sie schon im Stand
                noted = kern.api_notizen.chat_notes(conn, body.text, online, skip_thread=thread_id)
                named = f"{named}\n{noted}".strip() if noted else named
            asked = summen.detect(body.text, today) if can["stand"] else None
            if asked:   # eine Summenfrage: Die App rechnet aus den Betraegen der Steckbriefe, das Modell formuliert
                try:
                    calc = summen.compute(conn, asked, local_only_categories() if online else frozenset())
                    if online:
                        calc["posten"] = [{**item, "titel": redact(item["titel"]), "absender": redact(item["absender"])} for item in calc["posten"]]
                except Exception:   # die Rechnung darf das Gespraech nie verhindern
                    conn.rollback()
                    calc = None
            # eine Listenfrage ("alle Schreiben zur Rente"): Die App holt sie vollstaendig aus dem Steckbrief-Index, das
            # Modell fasst zusammen. Nicht im Steuer- oder Vorgangs-Gespraech (die haben ihren eigenen Stand) und nicht
            # neben einer Summenfrage.
            wanted = None
            if can["stand"] and not asked and tax_year is None and thread_id is None:
                before = next((str(t.get("text") or "") for t in reversed(body.verlauf) if isinstance(t, dict) and t.get("rolle") == "du"), "")
                wanted = listen.detect(body.text, today) or listen.detect_follow_up(body.text, before, today)   # auch "und aus 2024?"
            if wanted:
                try:   # ein Online-Modell bekommt keine Mails, wie bei den Fundstellen
                    listed = listen.compute(conn, wanted, local_only_categories() if online else frozenset(), mails=not online, full_text=not online)
                    if online:   # geschwaerzt, und Vertraege nur mit eigener Freigabe
                        contracts = policy.cloud_may("cloud.vertraege")
                        listed["posten"] = [{**item, "titel": redact(item["titel"]), "absender": redact(item["absender"]),
                                             "vertrag_id": item["vertrag_id"] if contracts else None} for item in listed["posten"]]
                        listed["absender"] = [{**group, "name": redact(group["name"]), "beispiel": redact(group["beispiel"]),
                                               "vertraege": group["vertraege"] if contracts else []} for group in listed["absender"]]
                except Exception:   # die Liste darf das Gespraech nie verhindern
                    conn.rollback()
                    listed = None
        # welche Stufe gilt: automatisch je Frage, je nachdem, ob etwas verdichtet werden musste (verdichtung.py)
        level = "aus" if online else verdichtung.effective(choice, condensed=bool(condensed), question=body.text, effort=body.aufwand)
        provider = kern.router.cloud if online else kern._provider_of(model)
        kern.router._note(provider, DataClass.CLOUD_OK if online else DataClass.LOCAL_ONLY, "chat", "chat")

        def converse(text, schema, *, instruction, images):
            if online:
                return provider.extract(text, schema, instruction=instruction, images=images,
                                        model=model["modell"], document=False, effort=body.aufwand, text_key="antwort")
            with kern.gpu.use(provider, model["modell"], talk=True):   # das Modell braucht die Grafikkarte fuer sich und bleibt danach bereit
                return provider.extract(text, schema, instruction=instruction, images=images,
                                        model=model["modell"], document=False, effort=body.aufwand)

        asked: list[str] = []

        def lookup(request: dict) -> str:   # das Modell schlaegt selbst nach: nur lokal, volle Brieftexte gehen nie in die Cloud
            asked.extend(nachschlagen.label(request))   # der Hinweis bleibt unter der Antwort stehen, ueber alle Runden
            fortschritt.report("schlaegt", note="Hat in deinen Unterlagen nachgeschlagen: " + ", ".join(asked))
            return look_up(request, size, body.text, condense, condensed)

        out = auftrag.chat(converse, body.verlauf, body.text, seen, today, context, images,
                           knowledge, archive, summen.block(calc) if calc else listen.block(listed) if listed else "",
                           referenced, named, opened, lookup=None if online or not can["stand"] else lookup,
                           pages=not online and sees(model), sizes=size, summary=body.kurz, quotes=body.zitate[:auftrag.QUOTES],
                           focus=verdichtung.focus_allowed(level),
                           focus_first=[note["adresse"] for note in condensed] if level == "3" else None)
        out["verdichten"] = {"stufe": level, "gewaehlt": choice, "verdichtet": condensed}
        out["rechnung"] = calc
        out["liste"] = {**listed, "posten": listed["posten"][:200]} if listed else None
        if out["ordnen"]:
            with connect() as conn:
                out["ordnen"] = _resolve_ordering(conn, out["ordnen"], online)
        if out["splitwise"]:
            with connect() as conn:
                out["splitwise"] = _resolve_card_offers(conn, out["splitwise"], online)
        if out["zahlungen"]:
            out["zahlungen"] = _resolve_manual_payments(out["zahlungen"])
        if out.get("vorgaenge") or out.get("zuordnen") or out.get("notizen"):
            with connect() as conn:
                _resolve_links(conn, out)
        # fuer die naechste Runde: was vorgeschlagen wurde und welche Schreiben die App dazu herausgesucht hat
        out["notiz"] = auftrag.proposal_note(out)
        out["bezug"] = list(dict.fromkeys(ref for item in out["ordnen"] for ref in item.get("aufgabe_ids", [])))[:8]
    except auftrag.OrderError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ProviderUnavailable as exc:
        raise kern._ai_problem(model["name"], exc) from exc
    out.update(erkannter_text=seen[:1500], modell=model["name"], ort=model["ort"])
    if body.gespraech:   # ein Gespraech am Vorgang bleibt: Wortlaut ja, Bilder nein
        out["gespeichert"] = kern.api_notizen.keep_turn(body, out, model)
    return out


def _resolve_card_offers(conn: psycopg.Connection, offers: list[dict], online: bool) -> list[dict]:
    """Prueft, was die KI als Splitwise-Karte vorlegen will: Die Zahlung muss es geben, eine Abbuchung sein und darf
    noch nicht entschieden sein; eine Online-KI nur mit der Freigabe "Claude darf Zahlungen lesen". Ergaenzt, was die
    Oberflaeche zum Bestaetigen zeigt."""
    if online and not policy.cloud_may(policy.PAYMENTS):
        return []
    kern.api_zahlungen._payments(conn)
    out = []
    for item in offers:
        try:
            row = zahlungen.get(conn, adressen.parse(item["zahlung"])[1])
        except (LookupError, ValueError):
            continue
        if row["richtung"] != "ab":
            continue
        card = splitwisekarten.rows(conn, "k.zahlung_id = %s", (row["id"],))
        if card and card[0]["stand"] != "offen":
            continue
        try:
            part = splitwisekarten.parse_part(item.get("teilbetrag"), row["betrag"])
        except ValueError:
            part = None
        receipts = [b for b in item.get("belege") or [] if adressen.describe(conn, b)]
        out.append({**item, "teilbetrag": f"{part:.2f}" if part is not None else "", "belege": receipts,
                    "beleg_titel": [(adressen.describe(conn, b) or {}).get("titel") or b for b in receipts],
                    "titel": zahlungen.title(row), "datum": row["datum"].isoformat(), "betrag": f"{row['betrag']:.2f}",
                    "beschreibung": item.get("beschreibung") or zahlungen.title(row), "vorhanden": bool(card)})
    return out


def _resolve_manual_payments(items: list[dict]) -> list[dict]:
    """Prueft, was die KI als Zahlung eintragen will: Betrag und Datum muessen lesbar sein. Bringt beides in die Form,
    in der es gespeichert wuerde, damit du beim Bestaetigen genau das siehst."""
    out = []
    for item in items:
        amount = zahlungen.parse_amount(str(item.get("betrag") or "").replace("€", "").replace("EUR", "").strip())
        try:
            day = date.fromisoformat(str(item.get("datum") or ""))
        except ValueError:
            continue
        if amount is None or not Decimal("0") < abs(amount) <= Decimal("1000000") or day > date.today() + timedelta(days=1) or day.year < 2000:
            continue
        if not (item.get("empfaenger") or item.get("zweck")):
            continue
        try:
            part = splitwisekarten.parse_part(item.get("teilbetrag"), abs(amount)) if item.get("splitwise") else None
        except ValueError:
            part = None
        out.append({**item, "betrag": f"{abs(amount):.2f}", "datum": day.isoformat(), "teilbetrag": f"{part:.2f}" if part is not None else ""})
    return out


class TalkSummary(BaseModel):
    verlauf: list[dict] = []   # die Runden, die in die Zusammenfassung eingehen
    bisher: str = ""           # die bisherige Zusammenfassung
    modell: str = ""


@kern.app.post("/api/chat/zusammenfassen")
def chat_summary(body: TalkSummary, user: str = Depends(kern.login)) -> dict:
    """Fasst fruehere Runden eines Gespraechs zusammen, damit spaetere Fragen Platz im Fenster haben. Die Seite ruft das
    nach einer Antwort im Hintergrund auf, solange das Modell noch geladen ist. Nur mit lokalen Modellen."""
    model = chatmodelle.find(_chat_models(), body.modell)
    if model is None or model["ort"] != "lokal":
        raise HTTPException(400, "Zusammenfassen geht nur mit einem Modell auf diesem Rechner.")
    provider = kern._provider_of(model)
    kern.router._note(provider, DataClass.LOCAL_ONLY, "chat", "zusammenfassen")

    def converse(text, schema, *, instruction, images):
        with kern.gpu.use(provider, model["modell"], talk=True):
            return provider.extract(text, schema, instruction=instruction, images=images or None,
                                    model=model["modell"], document=False)
    turns = [{key: turn[key] for key in ("rolle", "text", "vorschlag") if key in turn}
             for turn in body.verlauf[-40:] if isinstance(turn, dict)]
    try:
        return {"text": auftrag.summarize_history(converse, turns, body.bisher)}
    except ProviderUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


class WarmBody(BaseModel):
    modell: str


_warming: dict[str, float] = {}   # Modell -> seit wann es vorgewaermt wird
WARM_LIMIT = 600.0   # laenger dauert kein Laden; danach darf erneut vorgewaermt werden


@kern.app.post("/api/chat/vorwaermen")
def chat_warm(body: WarmBody, user: str = Depends(kern.login)) -> dict:
    """Laedt ein grosses lokales Modell schon, waehrend du tippst. Gemessen am 10.12.2026: Qwen 4 braucht zum Laden 77 bis
    219 Sekunden, je nachdem, wie viel von der Modelldatei Windows noch im Arbeitsspeicher hat; danach sind die ersten
    Woerter noch langsam, weil die Experten erst von der Platte kommen. Die Seite ruft das auf, sobald du ins Eingabefeld
    gehst. Belegt gerade etwas die Grafikkarte, passiert nichts: Vorwaermen draengt keine laufende Arbeit beiseite.
    Danach gilt die Bereitzeit des Gespraechs (Hintergrundarbeit mit anderem Modell wartet)."""
    model = chatmodelle.find(_chat_models(), body.modell)
    if model is None or model["ort"] != "lokal" or kern.llamacpp is None or not model["id"].startswith(f"{kern.llamacpp.name}:"):
        return {"status": "nicht_noetig"}   # Ollama-Modelle laden in Sekunden, Online-Modelle gar nicht
    name, now = model["modell"], time.monotonic()
    if now - _warming.get(name, -WARM_LIMIT) < WARM_LIMIT:
        return {"status": "laedt"}
    if kern.llamacpp.state(name) == "loaded":
        return {"status": "bereit"}
    if kern.gpu.busy():
        return {"status": "belegt"}
    _warming[name] = now

    def run() -> None:
        try:
            with kern.gpu.use(kern.llamacpp, name, talk=True):
                kern.llamacpp.warm(name)
        except Exception:   # Vorwaermen ist nur ein Vorgriff: Die Frage laedt sonst selbst
            pass
        finally:
            _warming.pop(name, None)
    threading.Thread(target=run, daemon=True, name="vorwaermen").start()
    return {"status": "laedt", "name": model["name"]}


class ChatJob(ChatBody):
    offen: list[int] = []   # fruehere Nachrichten dieses Gespraechs, die noch in der Schlange stehen


@kern.app.post("/api/chat/auftrag")
def chat_queue(body: ChatJob, user: str = Depends(kern.login)) -> dict:
    """Stellt eine Nachricht aus dem Gespraech in die Schlange. Die Antwort holt die Seite ueber
    /api/ki/auftraege ab und zeigt sie dort, wo du gefragt hast."""
    if not body.text.strip() and not body.bilder:
        raise HTTPException(400, "Schreib etwas oder füge ein Bild ein")
    model = chatmodelle.find(_chat_models(), body.modell)   # was hier nicht geht, soll nicht erst in der Schlange scheitern
    if model is None:
        raise HTTPException(400, "Dieses Modell steht nicht zur Wahl. Lade die Seite neu.")
    can = model["faehigkeiten"]
    if len(body.bilder) > can["bilder"]:
        raise HTTPException(400, f"{model['name']} nimmt keine Bilder an." if not can["bilder"]
                            else f"{model['name']} nimmt höchstens {can['bilder']} Bilder je Nachricht.")
    if body.aufwand and body.aufwand not in [level["wert"] for level in can["aufwand"]]:
        raise HTTPException(400, f"{model['name']} kennt diese Aufwandsstufe nicht.")
    body.verlauf = [{key: turn[key] for key in ("rolle", "text", "vorschlag", "bezug") if key in turn}
                    for turn in body.verlauf[-auftrag.MAX_TURNS:] if isinstance(turn, dict)]
    body.kurz = body.kurz.strip()[:auftrag.SUMMARY_CHARS]
    body.zitate = [{"rolle": "ki" if q.get("rolle") == "ki" else "du", "text": str(q.get("text") or "")[:auftrag.QUOTE_CHARS]}
                   for q in body.zitate[:auftrag.QUOTES] if isinstance(q, dict) and str(q.get("text") or "").strip()]
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        job = kern.api_schlange._ki_enqueue(conn, None, "chat", body, user=user)
    return {"auftrag": job["id"], "davor": job["davor"]}


@kern.app.post("/api/auftrag/uebernehmen")
def order_accept(body: OrderAccept, user: str = Depends(kern.login)) -> dict:
    """Speichert die von dir ausgewaehlten Vorschlaege."""
    saved = {"vertraege": 0, "aufgaben": 0, "merken": 0}
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        wissen.ensure_schema(conn)
        problems = []
        for item in body.vorgaenge[:3]:
            if vorgaenge.find_or_create(conn, str(item.get("name") or "")) is not None:
                conn.commit()
                saved["vorgaenge"] = saved.get("vorgaenge", 0) + 1
        for item in body.zuordnen[:6]:
            target = str(item.get("ziel") or "")
            try:
                if not target:   # ein Vorgang per Name: anlegen, wenn es ihn noch nicht gibt
                    thread_id = vorgaenge.find_or_create(conn, str(item.get("vorgang") or ""))
                    if thread_id is None:
                        continue
                    conn.commit()
                    target = f"vorgang:{thread_id}"
                kern.api_artefakte._link(conn, str(item.get("adresse") or ""), target)
                saved["zugeordnet"] = saved.get("zugeordnet", 0) + 1
            except (ValueError, LookupError) as exc:
                conn.rollback()
                problems.append(str(exc))
        for item in body.notizen[:4]:
            thread_id, name = _thread_of(conn, str(item.get("vorgang") or ""))
            if thread_id is None and name:
                thread_id = vorgaenge.find_or_create(conn, name)
                conn.commit()
            if thread_id is None:
                continue
            try:
                vorgaenge.add_entry(conn, thread_id, "notiz", str(item.get("titel") or ""), str(item.get("text") or ""))
                saved["notizen"] = saved.get("notizen", 0) + 1
            except (ValueError, LookupError) as exc:
                conn.rollback()
                problems.append(str(exc))
        if problems:
            saved["fehler"] = "; ".join(problems)[:300]
        for item in body.merken[:8]:
            try:
                wissen.add(conn, str(item.get("thema") or ""), str(item.get("text") or ""),
                           place="online" if body.ort == "online" and policy.knowledge_mode() != "lokal"
                           else "lokal", source="ki",
                           embed=kern._embed_or_none())
                saved["merken"] += 1
            except wissen.KnowledgeError:
                continue
        for item in body.vertraege[:auftrag.MAX_ITEMS]:
            contract = vertraege.normalize({**item, "ist_vertrag": True})
            if contract:
                vertraege.save(conn, contract, status="aktiv", source="Auftrag an die KI")
                saved["vertraege"] += 1
        for item in body.aufgaben[:auftrag.MAX_ITEMS]:
            title = str(item.get("titel") or "").strip()
            if not title:
                continue
            due = empfehlung._date(item.get("faellig"))
            task_id = aufgaben.create_own(conn, title, date.fromisoformat(due) if due else None,
                                          str(item.get("notiz") or ""))
            if str(item.get("vorgang") or "").strip():
                vorgaenge.assign(conn, task_id, str(item["vorgang"]))
            saved["aufgaben"] += 1
        for item in body.ordnen[:6]:   # was du im Gespraech bestaetigt hast: Schreiben ordnen
            ids = [n for n in item.get("aufgabe_ids") or [] if isinstance(n, int)]
            tags = [t for t in item.get("schlagworte") or [] if isinstance(t, str)]
            if ids:
                done = kern.api_cloud._organize(conn, ids, str(item.get("vorgang") or ""), item.get("ablehnen") is True, tags, [],
                                 local_only_categories() if body.ort == "online" else set(), source="chat")
                saved["geordnet"] = saved.get("geordnet", 0) + max(done["zugeordnet"], done["abgelehnt"],
                                                                      done["schlagworte_geaendert"])
        if body.zahlungen:   # von der KI im Gespraech vorgeschlagen, von dir bestaetigt
            kern.api_zahlungen._payments(conn)
            who = "online_ki" if body.ort == "online" else "lokale_ki"
            for item in body.zahlungen[:8]:
                try:
                    made = kern.api_zahlungen._manual_payment(conn, kern.api_zahlungen.ManualPayment(datum=str(item.get("datum") or ""), betrag=str(item.get("betrag") or ""),
                                                               empfaenger=str(item.get("empfaenger") or ""), zweck=str(item.get("zweck") or ""),
                                                               splitwise=item.get("splitwise") is True, teilbetrag=str(item.get("teilbetrag") or "") or None), who)
                except ValueError as exc:
                    saved["fehler"] = (saved.get("fehler", "") + " " + str(exc)).strip()[:300]
                    continue
                saved["zahlungen"] = saved.get("zahlungen", 0) + 1
                if made["karte"]:
                    saved["splitwise"] = saved.get("splitwise", 0) + 1
        if body.splitwise:   # von der KI im Gespraech vorgeschlagen, von dir bestaetigt
            kern.api_zahlungen._payments(conn)
            problems = []
            for item in body.splitwise[:8]:
                try:
                    row, _new = splitwisekarten.offer(conn, str(item.get("zahlung") or "").removeprefix("zahlung:"),
                                                      "online_ki" if body.ort == "online" else "lokale_ki",
                                                      description=str(item.get("beschreibung") or "") or None,
                                                      note=str(item.get("notiz") or "") or None, part=item.get("teilbetrag") or None)
                except (LookupError, ValueError) as exc:
                    problems.append(str(exc))
                    continue
                kern.api_zahlungen._attach_receipts(conn, row["id"], [str(b) for b in item.get("belege") or []])
                saved["splitwise"] = saved.get("splitwise", 0) + 1
            if saved.get("splitwise"):
                try:
                    kern.api_zahlungen._reconcile_now(conn, True)
                except Exception:
                    pass
            if problems:
                saved["fehler"] = "; ".join(problems)[:300]
    return saved


class TalkAttach(BaseModel):
    vorgang: str                  # Adresse ("vorgang:7") oder Name; ein neuer Name legt den Vorgang an
    verlauf: list[dict] = []      # das bisherige Gespraech: [{rolle: "du"|"ki", text}]
    modell: str = ""
    ort: str = "lokal"


@kern.app.post("/api/gespraeche/anhaengen")
def talk_attach(body: TalkAttach, user: str = Depends(kern.login)) -> dict:
    """Haengt ein Gespraech, das woanders begonnen hat, an einen Vorgang: Es wird dort gespeichert, und was danach
    kommt, auch. Gibt das Gespraech zurueck ({id, vorgang, name}), damit der Chat dort weitermacht."""
    with connect() as conn:
        gespraeche.ensure_schema(conn)
        thread_id, name = _thread_of(conn, body.vorgang)
        if thread_id is None:
            thread_id = vorgaenge.find_or_create(conn, name) if name else None
            conn.commit()
            thread_id, name = _thread_of(conn, f"vorgang:{thread_id}") if thread_id else (None, "")
        if thread_id is None:
            raise HTTPException(400, "Welcher Vorgang? Bitte einen wählen oder einen Namen eingeben.")
        turns = [t for t in body.verlauf[-40:] if isinstance(t, dict) and t.get("rolle") in ("du", "ki") and str(t.get("text") or "").strip()]
        first = next((str(t["text"]) for t in turns if t["rolle"] == "du"), "")
        talk = gespraeche.create(conn, thread_id, first)
        question = None
        for turn in turns:   # je Frage die Antwort darauf
            if turn["rolle"] == "du":
                if question is not None:
                    gespraeche.add_turn(conn, talk["id"], question, "", body.modell[:80], body.ort)
                question = str(turn["text"])[:6000]
            else:
                gespraeche.add_turn(conn, talk["id"], question or "", str(turn["text"])[:20000], body.modell[:80], body.ort)
                question = None
        # eine letzte Frage ohne Antwort bleibt weg: Ihre Antwort steht noch aus und wird beim Anhaengen abgebrochen
        return {"id": talk["id"], "vorgang": thread_id, "name": name}
