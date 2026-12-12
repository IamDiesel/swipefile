"""Artefakte: Adressen, Kommentare und Verknuepfungen, der Graph, Schlagworte, die Ablage und die Regeln fuer Karten.

Gehoert zur HTTP-Schnittstelle (api.py) und wird dort am Ende eingebunden. Was dieser Teil vom Kern braucht,
holt er zur Laufzeit ueber kern.<name>; der Kern erreicht ihn ueber api_artefakte.<name>.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException
from pydantic import BaseModel

from . import api as kern
from . import api_zahlungen, api_cloud
from .core import adressen, aufgaben, regeln, schlagworte, vertraege, vorgaenge, wissen
from .core import graph as graphen
from .core import mailliste, splitwisekarten, zuordnungsregeln
from .core.db import connect


class LinkBody(BaseModel):
    von: str
    zu: str


@kern.app.get("/api/adressen/{address}")
def address_get(address: str, user: str = Depends(kern.login)) -> dict:
    """Was hinter einer Adresse wie brief:412 oder vertrag:7 steht, und woran es haengt."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        address = adressen.resolve(conn, address)   # Zahlungen und Splitwise-Karten auch ueber ihre UUID
        try:
            item = adressen.describe(conn, address)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if item is None:
            raise HTTPException(404, f"{address} gibt es nicht.")
        vertraege.ensure_schema(conn)
        own = _canonical(conn, item["art"], item["nummer"])
        # dazu: was an diesem Artefakt haengt (an einem Termin, einem Vertrag). Beim Vorgang zeigt das die Zeitleiste.
        out = {**item, "haengt_an": _targets(conn, item), "dazu": [] if item["art"] == "vorgang" else adressen.linked_to(conn, own),
               "kommentare": adressen.comments(conn, address)}
        if item["art"] in ("zahlung", "splitwise") and conn.execute("SELECT to_regclass('splitwise_karte')").fetchone()[0]:
            # was mit Splitwise ist: die Karte mit deiner Entscheidung, Aufteilung, Notiz und Belegen
            found = splitwisekarten.rows(conn, "k.zahlung_id = %s" if item["art"] == "zahlung" else "k.id = %s", (item["nummer"],))
            out["karte"] = api_zahlungen._card_out(conn, found[0]) if found else None
            if item["art"] == "splitwise":
                out["dazu"] = [x for x in out["dazu"] if x.get("adresse") not in {b["adresse"] for b in out["karte"]["belege"]}] if out["karte"] else out["dazu"]
        return out


def _task_of(conn, kind: str, ref: int) -> int | None:
    """Die Karte, die zu einem Brief oder einer Mail gehoert (oder die Aufgabe selbst)."""
    if kind == "aufgabe":
        return ref
    column = "paperless_id" if kind == "brief" else "eintrag_id" if kind in ("mail", "eintrag") else None
    row = conn.execute(f"SELECT id FROM aufgabe WHERE {column} = %s ORDER BY id LIMIT 1", (ref,)).fetchone() if column else None
    return row[0] if row else None


def _paper_of(conn, kind: str, ref: int) -> tuple[str, int] | None:
    """Das Schreiben hinter einer Adresse, so wie die Vertraege es fuehren: ("dokument", Nr.) oder ("eintrag", Nr.)."""
    if kind == "brief":
        return ("dokument", ref)
    if kind in ("mail", "eintrag"):
        return ("eintrag", ref)
    if kind == "aufgabe":
        row = conn.execute("SELECT paperless_id, eintrag_id FROM aufgabe WHERE id = %s", (ref,)).fetchone()
        if row and row[0]:
            return ("dokument", row[0])
        if row and row[1]:
            return ("eintrag", row[1])
    return None


def _canonical(conn, kind: str, ref: int) -> str:
    """Die eine Adresse, unter der Verknuepfungen gefuehrt werden: Eine Karte zu einem Brief oder einer Mail
    zaehlt als dieser Brief oder diese Mail, damit nichts doppelt oder unauffindbar haengt."""
    paper = _paper_of(conn, kind, ref)
    if paper is None:
        return adressen.make(kind, ref)
    if paper[0] == "dokument":
        return adressen.make("brief", paper[1])
    row = conn.execute("SELECT art FROM eintrag WHERE id = %s", (paper[1],)).fetchone()
    return adressen.make("mail" if not row or row[0] == "mail" else "eintrag", paper[1])


def _targets(conn, item: dict) -> list[dict]:
    """Woran ein Artefakt haengt: als Karte in einem Vorgang, als Vertrag in einem Vorgang, als Unterlage an einem
    Vertrag, ueber eine Verknuepfung (Termin, Vertrag, Vorgang). Jedes Ziel sagt, womit es sich wieder loesen laesst."""
    kind, ref = item["art"], item["nummer"]
    found = adressen.targets_of(conn, _canonical(conn, kind, ref))
    task_id = _task_of(conn, kind, ref)
    rows = []
    if task_id:
        rows = conn.execute("SELECT x.id, v.id, v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id WHERE x.aufgabe_id = %s", (task_id,)).fetchall()
    elif kind == "vertrag":
        rows = conn.execute("SELECT x.id, v.id, v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id WHERE x.vertrag_id = %s", (ref,)).fetchall()
    threads = [{"adresse": f"vorgang:{thread_id}", "art": "vorgang", "art_name": "Vorgang", "titel": name, "eintrag": entry_id} for entry_id, thread_id, name in rows]
    contracts = []
    paper = _paper_of(conn, kind, ref)
    if paper:
        contracts = [{"adresse": f"vertrag:{contract_id}", "art": "vertrag", "art_name": "Vertrag", "titel": name, "unterlage": {"art": paper[0], "ref": paper[1]}}
                     for contract_id, name in conn.execute(
                         "SELECT v.id, v.name FROM vertrag_beobachtung b JOIN vertrag v ON v.id = b.vertrag_id "
                         "WHERE b.art = %s AND b.ref = %s AND v.status <> 'verworfen'", paper).fetchall()]
    return threads + contracts + found


def _add_goals(conn, items: list[tuple[dict, str, tuple[str, int] | None]]) -> None:
    """Traegt an jeder Zeile einer Liste ein, an welchem Vertrag und welchen Terminen sie haengt (Feld ziele).
    items: (Zeile, ihre Adresse, ihr Schreiben wie bei _paper_of)."""
    links = adressen.links_of_many(conn, [address for _, address, _ in items])
    docs = [paper[1] for _, _, paper in items if paper and paper[0] == "dokument"]
    entries = [paper[1] for _, _, paper in items if paper and paper[0] == "eintrag"]
    contracts: dict[tuple[str, int], dict] = {}
    if docs or entries:
        for kind, ref, contract_id, name in conn.execute(
                "SELECT b.art, b.ref, v.id, v.name FROM vertrag_beobachtung b JOIN vertrag v ON v.id = b.vertrag_id WHERE v.status <> 'verworfen' "
                "AND ((b.art = 'dokument' AND b.ref = ANY(%s)) OR (b.art = 'eintrag' AND b.ref = ANY(%s)))", (docs, entries)).fetchall():
            contracts[(kind, ref)] = {"adresse": f"vertrag:{contract_id}", "art": "vertrag", "art_name": "Vertrag", "titel": name}
    for row, address, paper in items:
        row["ziele"] = ([contracts[paper]] if paper in contracts else []) + links.get(address, [])


def _task_goals(conn, tasks: list[dict]) -> None:
    """ziele fuer Karten und Aufgaben (Zeilen mit dokument_id, eintrag_id und id oder aufgabe_id)."""
    _add_goals(conn, [(task, adressen.of_task(task), ("dokument", task["dokument_id"]) if task.get("dokument_id")
                       else ("eintrag", task["eintrag_id"]) if task.get("eintrag_id") else None) for task in tasks])


class CommentBody(BaseModel):
    text: str


@kern.app.post("/api/adressen/{address}/kommentare")
def address_comment(address: str, body: CommentBody, user: str = Depends(kern.login)) -> dict:
    """Ein Kommentar zu einem Artefakt, z. B. zu einem Termin. Bleibt auf diesem Rechner."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            return adressen.comment(conn, address, body.text, user)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@kern.app.delete("/api/kommentare/{comment_id}")
def comment_remove(comment_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            adressen.uncomment(conn, comment_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


LINK_TARGETS = ("vorgang", "vertrag", "termin", "aufgabe")


def _link(conn, source: str, chosen: str) -> dict:
    """Ordnet ein Artefakt einem Vorgang, einem Vertrag, einem Termin oder einer Aufgabe zu und sagt, auf welchem Weg.
    Zahlungen und Splitwise-Karten gehen auch ueber ihre UUID."""
    source, chosen = adressen.resolve(conn, source), adressen.resolve(conn, chosen)
    (kind, ref), (to_kind, to_ref) = adressen.parse(source), adressen.parse(chosen)
    if to_kind == "splitwise":   # Belege: Briefe und Mails haengen an einer Splitwise-Karte
        paper = _canonical(conn, kind, ref)
        if adressen.parse(paper)[0] not in api_zahlungen.RECEIPT_KINDS:
            raise ValueError("An eine Splitwise-Karte lassen sich Briefe und Mails als Beleg hängen.")
        target = adressen.describe(conn, chosen)
        if target is None or adressen.describe(conn, paper) is None:
            raise LookupError(f"{chosen if target is None else source} gibt es nicht.")
        return {"id": adressen.link(conn, paper, chosen), "ziel": target, "weg": "beleg"}
    if kind == "notiz" and to_kind not in ("notiz", "splitwise"):   # eine Notiz darf an allem haengen, auch an einem Brief oder einer Mail
        target = adressen.describe(conn, chosen)
        if target is None or adressen.describe(conn, source) is None:
            raise LookupError(f"{chosen if target is None else source} gibt es nicht.")
        if target["adresse"] == adressen.describe(conn, source).get("vorgang"):
            raise ValueError("Die Notiz steht schon in diesem Vorgang.")
        return {"id": adressen.link(conn, source, _canonical(conn, to_kind, to_ref)), "ziel": target, "weg": "verknuepfung"}
    if to_kind not in LINK_TARGETS:
        raise ValueError("Zuordnen lässt sich zu einem Vorgang, einem Vertrag, einem Termin oder einer Aufgabe.")
    if kind == "vorgang":
        raise ValueError("Ein Vorgang lässt sich nicht anhängen. Hänge die Einträge an den Vorgang.")
    target = adressen.describe(conn, chosen)
    if target is None:
        raise LookupError(f"{chosen} gibt es nicht.")
    if adressen.describe(conn, source) is None:
        raise LookupError(f"{source} gibt es nicht.")
    if kind == "vertrag" and to_kind == "termin":   # ein Termin zum Vertrag: steht am Vertrag wie jeder andere Termin
        kind, ref, to_kind, to_ref = "termin", to_ref, "vertrag", ref
    if kind == to_kind:
        raise ValueError("Verträge führst du auf der Vertragsseite zusammen." if kind == "vertrag" else "Das lässt sich nicht aneinander hängen.")
    if to_kind == "vorgang":
        # Was eine Karte hat (Brief, Mail, Aufgabe) oder ein Vertrag ist, haengt wie bisher im Vorgang:
        # mit Stand, Frist und Kurzfassung in der Zeitleiste. Alles andere (ein Termin) ueber die Verknuepfung.
        task_id = _task_of(conn, kind, ref)
        if task_id:
            vorgaenge.assign(conn, task_id, target["titel"])
            return {"id": None, "ziel": target, "weg": "karte"}
        if kind == "vertrag" and (contract := adressen.describe(conn, source)):
            vorgaenge.assign_contract(conn, ref, contract["titel"], target["titel"])
            return {"id": None, "ziel": target, "weg": "vertrag"}
    if to_kind == "vertrag" and (paper := _paper_of(conn, kind, ref)):
        # ein Brief oder eine Mail wird Unterlage des Vertrags und steht in seinem Verlauf
        out = vertraege.attach(conn, paper[0], paper[1], to_ref)
        return {"id": None, "ziel": target, "weg": "unterlage", "umgehaengt": out["vorher"] not in (None, to_ref)}
    goal = _canonical(conn, to_kind, to_ref) if to_kind == "aufgabe" else adressen.make(to_kind, to_ref)   # eine Karte steht fuer ihr Schreiben
    if goal == _canonical(conn, kind, ref):
        raise ValueError("Das lässt sich nicht an sich selbst hängen.")
    return {"id": adressen.link(conn, _canonical(conn, kind, ref), goal), "ziel": target, "weg": "verknuepfung"}


@kern.app.post("/api/verknuepfungen")
def links_add(body: LinkBody, user: str = Depends(kern.login)) -> dict:
    """Ordnet ein Artefakt einem anderen zu, z. B. {"von": "brief:412", "zu": "vorgang:3"}. Ziele sind Vorgaenge,
    Vertraege, Termine und Aufgaben. Zahlungen und Splitwise-Karten gehen auch ueber ihre UUID."""
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        try:
            source, chosen = adressen.resolve(conn, body.von), adressen.resolve(conn, body.zu)   # auch ueber UUIDs
            out = _link(conn, source, chosen)
            out["regel_frage"] = zuordnungsregeln.question_after(conn, source, chosen)
            return out
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


class LinkBatch(BaseModel):
    von: list[str]
    zu: str


@kern.app.post("/api/verknuepfungen/sammel")
def links_add_many(body: LinkBatch, user: str = Depends(kern.login)) -> dict:
    """Ordnet mehrere Artefakte auf einmal demselben Ziel zu. Was nicht geht, wird mit Grund genannt; der Rest gilt."""
    sources = list(dict.fromkeys(address.strip() for address in body.von if address.strip()))[:300]
    if not sources:
        raise HTTPException(400, "Bitte mindestens einen Eintrag auswählen.")
    done, failed, target = 0, [], None
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        for source in sources:
            try:
                target = _link(conn, source, body.zu)["ziel"]
                done += 1
            except (ValueError, LookupError) as exc:
                conn.rollback()
                failed.append({"adresse": source, "grund": str(exc)})
        question = next((q for source in sources if (q := zuordnungsregeln.question_after(conn, source, body.zu))), None) if done else None
    if not done:
        raise HTTPException(400, failed[0]["grund"])
    return {"zugeordnet": done, "fehler": failed, "ziel": target, "regel_frage": question}


@kern.app.delete("/api/verknuepfungen/{link_id}")
def links_remove(link_id: int, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            adressen.unlink(conn, link_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return {"ok": True}


def policy_categories() -> tuple[str, ...]:
    from .core.policy import all_categories
    return all_categories()


@kern.app.post("/api/vorgaenge")
def threads_create(body: kern.ThreadBody, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        thread_id = vorgaenge.find_or_create(conn, body.name, body.kategorie)
        if thread_id is None:
            raise HTTPException(400, "Der Name fehlt")
        if body.beschreibung.strip():
            vorgaenge.update(conn, thread_id, {"beschreibung": body.beschreibung})
        conn.commit()
    return {"id": thread_id}


def _graph_kinds(text: str) -> set[str] | None:
    found = {part.strip() for part in text.split(",") if part.strip() in graphen.KINDS}
    return found or None


@kern.app.get("/api/graph")
def graph_view(mitte: str = "", tiefe: int = 1, arten: str = "", tage: int | None = None, massenmails: bool = False,
               vermutet: bool = True, user: str = Depends(kern.login)) -> dict:
    """Der Gesamtgraph. Ohne mitte: die Uebersicht (Vorgaenge, Vertraege, Absender, Steuerjahre mit der Zahl ihrer
    Eintraege). Mit mitte (eine Adresse wie brief:412 oder ein Sammelpunkt wie absender:telekom): das Umfeld dieses
    Knotens, ein oder zwei Schritte weit. arten begrenzt die Knotenarten, tage den Zeitraum der Eintraege, vermutet
    blendet Vorschlaege der KI ein. Bleibt auf diesem Rechner."""
    center = mitte.strip().lower()
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        wissen.ensure_schema(conn)
        try:   # die Karte zu einem Brief oder einer Mail steht im Graphen als dieser Brief oder diese Mail
            kind, ref = adressen.parse(center)
            if kind in ("aufgabe", "mail", "eintrag"):
                center = _canonical(conn, kind, ref)
        except ValueError:
            pass   # ein Sammelpunkt wie absender:telekom oder gar keine Mitte
        g = graphen.build(conn, bulk=massenmails, since=graphen.cutoff(tage if tage and tage > 0 else None), keep=center)
    kinds, caps = _graph_kinds(arten), graphen.limits()
    try:
        out = graphen.around(g, center, depth=2 if tiefe >= 2 else 1, kinds=kinds, guessed=vermutet, caps=caps) if center \
            else graphen.overview(g, kinds=kinds, guessed=vermutet, caps=caps)
    except LookupError as exc:
        raise HTTPException(404, f"{exc} Vielleicht liegt es außerhalb des gewählten Zeitraums.") from exc
    return {**out, "zahlen": graphen.counts(g), "grenzen": graphen.stored_limits()}   # 0 = keine Grenze


class GraphLimitBody(BaseModel):
    schluessel: str
    wert: int


@kern.app.get("/api/einstellungen/graph")
def graph_limits(user: str = Depends(kern.login)) -> dict:
    """Wie viele Knoten und Nachbarn der Graph auf einmal zeigt."""
    return {"grenzen": graphen.describe_limits()}


@kern.app.post("/api/einstellungen/graph")
def graph_limit_set(body: GraphLimitBody, user: str = Depends(kern.login)) -> dict:
    """Setzt eine Grenze des Graphen; 0 heisst "keine Grenze". Nach oben ist jeder Wert erlaubt. Zurueck kommt, was gilt."""
    try:
        return {"schluessel": body.schluessel, "wert": graphen.set_limit(body.schluessel, body.wert)}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@kern.app.get("/api/graph/weg")
def graph_path(von: str, zu: str, arten: str = "", massenmails: bool = False, vermutet: bool = True, user: str = Depends(kern.login)) -> dict:
    """Der kuerzeste Weg zwischen zwei Knoten: worueber zwei Dinge zusammenhaengen. arten begrenzt, ueber welche Arten
    von Knoten der Weg fuehren darf. Bleibt auf diesem Rechner."""
    def canonical(conn, address: str) -> str:   # die Karte einer Mail steht im Graphen als diese Mail
        try:
            kind, ref = adressen.parse(address)
        except ValueError:
            return address   # ein Sammelpunkt wie absender:telekom
        return _canonical(conn, kind, ref) if kind in ("aufgabe", "mail", "eintrag") else address
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        wissen.ensure_schema(conn)
        start, goal = canonical(conn, von.strip().lower()), canonical(conn, zu.strip().lower())
        g = graphen.build(conn, bulk=massenmails, keep=start)
        if goal not in g.nodes:   # ein Termin oder Wissenseintrag ohne Verknuepfung: als Ziel trotzdem aufnehmen
            g = graphen.build(conn, bulk=massenmails, keep=goal)
    try:
        out = graphen.path(g, start, goal, kinds=_graph_kinds(arten), guessed=vermutet)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {**out, "zahlen": graphen.counts(g), "grenzen": graphen.stored_limits()}


@kern.app.get("/api/graph/suche")
def graph_find(q: str, massenmails: bool = False, user: str = Depends(kern.login)) -> dict:
    """Knoten des Graphen nach Woertern: Artefakte und Sammelpunkte (Absender, Schlagworte, Steuerjahre)."""
    with connect() as conn:
        kern.api_vertraege._contracts(conn)
        wissen.ensure_schema(conn)
        g = graphen.build(conn, bulk=massenmails)
    return {"treffer": graphen.find(g, tuple(word for word in q.strip()[:120].split() if len(word) >= 2)[:5])}


@kern.app.get("/api/vorgaenge/graph")
def threads_graph(user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return vorgaenge.graph(conn)


class TagsBody(BaseModel):
    schlagworte: list[str] = []


@kern.app.post("/api/aufgaben/{task_id}/schlagworte")
def tags_set(task_id: int, body: TagsBody, user: str = Depends(kern.login)) -> dict:
    """Setzt die Schlagworte eines Schreibens. Sie gelten kuenftig auch fuer neue Schreiben
    desselben Absenders."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            return {"id": task_id, "schlagworte": schlagworte.set_tags(conn, task_id, body.schlagworte)}
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc


@kern.app.get("/api/schlagworte")
def tags_all(user: str = Depends(kern.login)) -> list[dict]:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return schlagworte.all_tags(conn)


@kern.app.get("/api/ablage")
def filed_list(schlagwort: str = "", frage: str = "", tage: int | None = None, anzahl: int = 100,
               user: str = Depends(kern.login)) -> dict:
    """Abgelegte Schreiben: nach Schlagwort, Suchwoertern oder den letzten Tagen (tage=0: heute)."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        rows = schlagworte.filed(conn, tag=schlagwort.strip(), words=tuple(frage.split()[:6]),
                                 days=tage if tage is None else max(0, tage), limit=max(1, min(anzahl, 300)))
        vertraege.ensure_schema(conn)
        _task_goals(conn, rows)
        for row in rows:
            row["adresse"] = adressen.of_task(row)
    return {"eintraege": rows}


@kern.app.get("/api/mails")
def mail_list(frage: str = "", tage: int | None = None, konto: str = "", stand: str = "", art: str = "", schlagwort: str = "",
              ab: int = 0, anzahl: int = 50, user: str = Depends(kern.login)) -> dict:
    """Alle gespeicherten E-Mails zum Blaettern: neueste zuerst, gefiltert nach Zeitraum, Postfach, Stand (Eingang,
    To-do, abgelegt ...), Art (persoenlich, Massenmail, mit Anhang), Schlagwort und Woertern. Gelesen wird nur, was
    lokal gespeichert ist."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        out = mailliste.listing(conn, words=tuple(word for word in frage.strip()[:200].split() if len(word) >= 2)[:6],
                                days=tage, account=konto.strip(), state=stand.strip(), kind=art.strip(), tag=schlagwort.strip(),
                                offset=ab, limit=anzahl)
        if ab <= 0:   # die Filterauswahl braucht nur die erste Seite
            out["filter"] = mailliste.overview(conn)
        vertraege.ensure_schema(conn)
        _add_goals(conn, [(mail, mail["adresse"], ("eintrag", mail["id"])) for mail in out["mails"]])
    return out


class FiledBatch(BaseModel):
    aufgabe_ids: list[int]
    schlagwort: str = ""
    vorgang: str = ""
    als_karte: bool = False


@kern.app.post("/api/ablage/sammel")
def filed_batch(body: FiledBatch, user: str = Depends(kern.login)) -> dict:
    """Mehrere abgelegte Schreiben auf einmal: Schlagwort setzen, einem Vorgang zuordnen oder als
    Karten in den Eingang holen. Schlagwort und Vorgang stehen danach im Protokoll der
    Sammelaenderungen und lassen sich dort zuruecknehmen."""
    ids = list(dict.fromkeys(body.aufgabe_ids))[:200]
    if not ids:
        raise HTTPException(400, "Bitte mindestens ein Schreiben auswählen.")
    tag, thread = body.schlagwort.strip(), body.vorgang.strip()
    if not (tag or thread or body.als_karte):
        raise HTTPException(400, "Bitte ein Schlagwort, einen Vorgang oder „als Karten holen“ wählen.")
    out: dict = {"geaendert": 0, "karten": 0, "aenderung_id": None}
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        if tag or thread:
            done = api_cloud._organize(conn, ids, thread, False, [tag] if tag else [], [], set(), source="du")
            out.update(geaendert=max(done["zugeordnet"], done["schlagworte_geaendert"]), aenderung_id=done["aenderung_id"])
        if body.als_karte:
            for task_id in ids:
                try:
                    aufgaben.to_card(conn, task_id)
                    out["karten"] += 1
                except (LookupError, ValueError):
                    conn.rollback()   # gibt es nicht mehr oder liegt schon im Eingang
    return out


@kern.app.post("/api/aufgaben/{task_id}/als-karte")
def filed_to_card(task_id: int, user: str = Depends(kern.login)) -> dict:
    """Holt ein abgelegtes Schreiben doch als Karte in den Eingang."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            before = conn.execute("SELECT status, grund FROM aufgabe WHERE id = %s", (task_id,)).fetchone()
            aufgaben.to_card(conn, task_id)
            unseen = bool(before) and before[0] == "abgelegt" and not (before[1] or "").startswith("Zur Kenntnis")   # ohne KI abgelegt
            question = regeln.after_fetch_back(conn, task_id, unseen)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"id": task_id, "status": "offen", "regel_frage": question}


class RuleBody(BaseModel):
    absender: str
    name: str = ""
    regel: str   # ablegen | karte | nicht_fragen | aufheben


@kern.app.get("/api/regeln")
def rules_list(user: str = Depends(kern.login)) -> list[dict]:
    """Deine Regeln, welche Absender ohne Karte abgelegt oder immer gezeigt werden."""
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        return regeln.all_rules(conn)


@kern.app.post("/api/regeln")
def rules_put(body: RuleBody, user: str = Depends(kern.login)) -> dict:
    with connect() as conn:
        aufgaben.ensure_schema(conn)
        try:
            regeln.put(conn, body.absender, body.name, body.regel)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"ok": True}
