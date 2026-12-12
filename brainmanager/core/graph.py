"""Der Gesamtgraph: alles, was BrainManager kennt, als Knoten und Verbindungen.

Knoten sind die Artefakte mit Adresse (Brief, Mail, Aufgabe, Vorgang, Vertrag, Termin, Notiz) und drei Arten von
Sammelpunkten ohne Adresse: Absender, Schlagworte und Steuerjahre. Verbindungen entstehen aus dem, was schon
gespeichert ist: Zuordnung zu einem Vorgang, Unterlage eines Vertrags, Verknuepfung mit einem Termin, gleicher
Absender, gleiches Schlagwort, Vormerkung fuer ein Steuerjahr. Was die KI nur vorschlaegt, ist als vermutet markiert.

Der Graph wird bei jeder Anfrage aus der Datenbank gebildet und bleibt auf diesem Rechner: Er geht an keine
Online-KI und nicht ueber MCP.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from itertools import combinations
from typing import Any

import psycopg

from . import absender, einstellungen, steuer

ITEMS = ("brief", "mail", "eintrag", "aufgabe", "termin", "wissen", "zahlung", "splitwise", "notiz")   # einzelne Eintraege mit Datum
HUBS = ("vorgang", "vertrag", "absender", "schlagwort", "steuer")   # woran Eintraege haengen
KINDS = ITEMS + HUBS
NAMES = {"brief": "Brief", "mail": "E-Mail", "eintrag": "Eintrag", "aufgabe": "Aufgabe", "termin": "Termin", "wissen": "Wissen",
         "zahlung": "Zahlung", "splitwise": "Splitwise-Karte", "notiz": "Notiz", "vorgang": "Vorgang",
         "vertrag": "Vertrag", "absender": "Absender", "schlagwort": "Schlagwort", "steuer": "Steuerjahr"}
NOTE_KINDS = {"notiz": "Notiz", "ergebnis": "Ergebnis", "termin": "Termin"}   # von Hand in einen Vorgang geschrieben
WIDE = ("absender", "schlagwort", "steuer")   # Sammelpunkte mit oft sehr vielen Eintraegen: Sie werden nur als Mittelpunkt aufgefaechert
# Wie viel der Graph auf einmal zeigt. Einstellbar unter Einstellungen; je Grenze: (Titel, Erklaerung, Standard, kleinster Wert).
# Nach oben gibt es keine Schranke, und 0 heisst "keine Grenze": Das entscheidest du, die App warnt nur.
LIMITS: dict[str, tuple[str, str, int, int]] = {
    "nachbarn": ("Nachbarn der Mitte", "So viele Nachbarn zeigt das Umfeld direkt um den gewählten Knoten, die neuesten zuerst.", 40, 1),
    "weitere": ("Nachbarn im zweiten Schritt", "So viele Nachbarn bekommt jeder Nachbar, wenn das Umfeld zwei Schritte weit reicht.", 10, 1),
    "knoten": ("Knoten im Umfeld insgesamt", "Mehr Knoten zeigt das Umfeld nie auf einmal.", 170, 2),
    "uebersicht": ("Knoten je Art in der Übersicht", "So viele Vorgänge, Verträge, Absender, Steuerjahre und Schlagworte zeigt die Übersicht jeweils, die größten zuerst.", 40, 1),
}
KEY = "graph.{}"
NO_LIMIT = 10 ** 9   # steht intern fuer "keine Grenze"; gespeichert und angezeigt wird dafuer 0


def stored_limits() -> dict[str, int]:
    """Was unter Einstellungen gilt: die Zahl, der Standard, oder 0 fuer "keine Grenze"."""
    out = {}
    for name, (_, _, default, low) in LIMITS.items():
        text = einstellungen.get_text(KEY.format(name))
        out[name] = (0 if int(text) == 0 else max(low, int(text))) if text.isdigit() else default
    return out


def limits() -> dict[str, int]:
    """Die Grenzen zum Rechnen: "keine Grenze" als sehr grosse Zahl."""
    return {name: value or NO_LIMIT for name, value in stored_limits().items()}


def set_limit(name: str, value: int) -> int:
    """Speichert eine Grenze und gibt zurueck, was gilt. 0 oder weniger heisst "keine Grenze"; zu kleine Werte
    werden auf den kleinsten sinnvollen angehoben, nach oben ist alles erlaubt."""
    if name not in LIMITS:
        raise LookupError(f"Unbekannte Grenze: {name}")
    kept = 0 if int(value) <= 0 else max(LIMITS[name][3], int(value))
    einstellungen.put(KEY.format(name), str(kept))
    return kept


def describe_limits() -> list[dict[str, Any]]:
    now = stored_limits()
    return [{"schluessel": name, "titel": title, "hinweis": hint, "wert": now[name], "standard": default, "min": low, "ohne_grenze": now[name] == 0}
            for name, (title, hint, default, low) in LIMITS.items()]


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.adj: dict[str, dict[str, dict[str, Any]]] = {}

    def node(self, node_id: str, kind: str, title: str, info: str = "", day: str | None = None, **extra: Any) -> None:
        self.nodes[node_id] = {"id": node_id, "art": kind, "art_name": NAMES[kind], "titel": title or NAMES[kind], "info": info, "datum": day,
                               "adresse": node_id if kind not in WIDE else None, **extra}

    def edge(self, a: str, b: str, kind: str, firm: bool = True, **extra: Any) -> None:
        """Verbindet zwei vorhandene Knoten. Gibt es die Verbindung schon, gewinnt die bestaetigte."""
        if a == b or a not in self.nodes or b not in self.nodes:
            return
        known = self.adj.get(a, {}).get(b)
        if known and (known["fest"] or not firm):
            return
        data = {"art": kind, "fest": firm, **extra}
        self.adj.setdefault(a, {})[b] = data
        self.adj.setdefault(b, {})[a] = data

    def degree(self, node_id: str) -> int:
        return len(self.adj.get(node_id, {}))


def _iso(day: Any) -> str | None:
    return day.isoformat() if day else None


def build(conn: psycopg.Connection, *, bulk: bool = False, since: str = "", keep: str = "") -> Graph:
    """Liest alles ein. bulk: auch Massenmails; since (JJJJ-MM-TT): Briefe, Mails, Aufgaben und Termine davor fallen weg.
    keep: Adresse eines Termins, der auch ohne Verknuepfung erscheinen soll (als Mittelpunkt)."""
    g = Graph()
    fresh = lambda day: not since or not day or day >= since   # ohne Datum bleibt ein Eintrag sichtbar
    senders: dict[str, str] = {}

    def sender(name: str) -> str | None:
        key = absender.norm_key(name or "")
        if not key:
            return None
        node_id = "absender:" + key
        if node_id not in g.nodes:
            g.node(node_id, "absender", name.strip())
        senders[key] = node_id
        return node_id

    for doc_id, title, who, day, category in conn.execute("SELECT paperless_id, titel, absender, datum, kategorie FROM dokument").fetchall():
        if fresh(_iso(day)):
            g.node(f"brief:{doc_id}", "brief", title, who or "", _iso(day), absender=who or "", kategorie=category or "")
    for entry_id, kind, title, who, day, is_bulk in conn.execute(
            "SELECT id, art, titel, absender, empfangen::date, coalesce(meta->>'massenmail', 'nein') = 'ja' FROM eintrag").fetchall():
        if (bulk or not is_bulk) and fresh(_iso(day)):
            g.node(f"{'mail' if kind == 'mail' else 'eintrag'}:{entry_id}", "mail" if kind == "mail" else "eintrag", title or "(ohne Betreff)", who or "", _iso(day),
                   absender=who or "", massenmail=bool(is_bulk))
    # Karten und Aufgaben: Eine Karte zu einem Brief oder einer Mail zaehlt als dieser Brief oder diese Mail.
    of_task: dict[int, str] = {}
    tasks = conn.execute("SELECT id, titel, status, paperless_id, eintrag_id, schlagworte, coalesce(faellig, erstellt::date), "
                         "coalesce(empfehlung->>'vorgang', ''), coalesce(empfehlung->>'vorgang_abgelehnt', '') FROM aufgabe").fetchall()
    for task_id, title, status, doc_id, entry_id, tags, day, _, _ in tasks:
        if doc_id:
            node_id = f"brief:{doc_id}"
        elif entry_id:
            node_id = next((key for key in (f"mail:{entry_id}", f"eintrag:{entry_id}") if key in g.nodes), f"mail:{entry_id}")
        else:
            node_id = f"aufgabe:{task_id}"
            if status != "verworfen" and fresh(_iso(day)):
                g.node(node_id, "aufgabe", title, {"offen": "Karte im Eingang", "angenommen": "To-do", "erledigt": "erledigt"}.get(status, status), _iso(day))
        of_task[task_id] = node_id
        if node_id in g.nodes:
            g.nodes[node_id].setdefault("aufgabe_id", task_id)

    for node_id, node in list(g.nodes.items()):   # Absender
        if node["art"] in ("brief", "mail", "eintrag") and (hub := sender(node.get("absender", ""))):
            g.edge(node_id, hub, "absender")
    for task_id, _, _, _, _, tags, _, _, _ in tasks:   # Schlagworte und Steuerjahre
        node_id = of_task[task_id]
        for tag in tags or []:
            year = steuer.TAG.match(tag)
            hub = f"steuer:{year.group(1)}" if year else "schlagwort:" + tag.strip().lower()
            if node_id in g.nodes and hub not in g.nodes:
                g.node(hub, "steuer" if year else "schlagwort", f"Steuer {year.group(1)}" if year else tag.strip())
            g.edge(node_id, hub, "steuer" if year else "schlagwort")

    running: dict[str, str] = {}
    for thread_id, name, category, status in conn.execute("SELECT id, name, kategorie, status FROM vorgang").fetchall():
        g.node(f"vorgang:{thread_id}", "vorgang", name, category or "", None, status=status)
        if status == "aktiv":
            running[name.lower()] = f"vorgang:{thread_id}"
    # Deine Notizen haengen an ihrem Vorgang; was in ihnen verlinkt ist, kommt weiter unten ueber die Verknuepfungen dazu
    for note_id, thread_id, kind, title, text, day in conn.execute(
            "SELECT id, vorgang_id, art, titel, text, datum FROM vorgang_eintrag WHERE aufgabe_id IS NULL AND vertrag_id IS NULL").fetchall():
        if fresh(_iso(day)) or keep == f"notiz:{note_id}":
            flat = " ".join((text or "").split())
            g.node(f"notiz:{note_id}", "notiz", title or flat[:60] or NOTE_KINDS.get(kind, "Notiz"),
                   (NOTE_KINDS[kind] + ": " if kind in NOTE_KINDS and kind != "notiz" else "") + flat[:120], _iso(day))
            g.edge(f"notiz:{note_id}", f"vorgang:{thread_id}", "vorgang")
    contracts: dict[int, str] = {}
    for contract_id, name, provider, status in conn.execute("SELECT id, name, anbieter, status FROM vertrag WHERE status <> 'verworfen'").fetchall():
        g.node(f"vertrag:{contract_id}", "vertrag", name, provider or "", None, status=status)
        contracts[contract_id] = status
        key = absender.norm_key(provider or "")
        if key in senders:   # der Anbieter schreibt dir auch: Vertrag und Absender gehoeren zusammen
            g.edge(f"vertrag:{contract_id}", senders[key], "absender")
    in_thread: set[int] = set()
    for thread_id, task_id, contract_id in conn.execute("SELECT vorgang_id, aufgabe_id, vertrag_id FROM vorgang_eintrag").fetchall():
        if task_id:
            in_thread.add(task_id)
            g.edge(of_task.get(task_id, ""), f"vorgang:{thread_id}", "vorgang", aufgabe_id=task_id)
        elif contract_id:
            g.edge(f"vertrag:{contract_id}", f"vorgang:{thread_id}", "vorgang")
    for kind, ref, contract_id, by_hand in conn.execute(
            "SELECT art, ref, vertrag_id, von_hand FROM vertrag_beobachtung WHERE vertrag_id IS NOT NULL").fetchall():
        if contract_id in contracts:
            source = f"brief:{ref}" if kind == "dokument" else next((key for key in (f"mail:{ref}", f"eintrag:{ref}") if key in g.nodes), "")
            # Schreiben eines Vertrags, den die KI erst vorschlaegt, sind vermutet, bis du den Vertrag uebernimmst
            g.edge(source, f"vertrag:{contract_id}", "vertrag", firm=bool(by_hand) or contracts[contract_id] != "vorschlag")

    events = {f"termin:{row[0]}": row for row in conn.execute("SELECT id, titel, beginn, ort FROM termin").fetchall()}
    notes = {f"wissen:{row[0]}": row for row in conn.execute("SELECT id, thema, text, erstellt::date FROM wissen WHERE status <> 'geloescht'").fetchall()}
    money = _money_nodes(conn)
    for source, target in conn.execute("SELECT von, zu FROM verknuepfung").fetchall():
        for address in (source, target):   # Termine, Wissen, Zahlungen und Splitwise-Karten erscheinen nur, wenn etwas an ihnen haengt
            if address in money and address not in g.nodes:
                _money_node(g, money, address)
            if address in events and address not in g.nodes and fresh(events[address][2][:10] or None):
                _, title, begin, place = events[address]
                g.node(address, "termin", title, place or "", begin[:10] or None, beginn=begin)
            elif address in notes and address not in g.nodes:
                _, topic, text, day = notes[address]
                g.node(address, "wissen", topic or "Wissen", " ".join((text or "").split())[:120], _iso(day))
        g.edge(source, target, target.split(":")[0])
    if keep in events and keep not in g.nodes:
        _, title, begin, place = events[keep]
        g.node(keep, "termin", title, place or "", begin[:10] or None, beginn=begin)
    if keep in notes and keep not in g.nodes:
        _, topic, text, day = notes[keep]
        g.node(keep, "wissen", topic or "Wissen", " ".join((text or "").split())[:120], _iso(day))
    if keep in money and keep not in g.nodes:
        _money_node(g, money, keep)

    # Vorschlaege der KI fuer einen laufenden Vorgang: vermutete Verbindung, die du im Graphen bestaetigen kannst
    for task_id, _, status, _, _, _, _, wanted, declined in tasks:
        thread = running.get(wanted.lower()) if wanted else None
        if thread and not declined and status not in ("offen", "verworfen") and task_id not in in_thread:
            g.edge(of_task[task_id], thread, "vorgang", firm=False, aufgabe_id=task_id, vorgang=g.nodes[thread]["titel"])
    return g


def _money_nodes(conn: psycopg.Connection) -> dict[str, tuple]:
    """Zahlungen und Splitwise-Karten, die an etwas haengen koennten: (Art, Titel, Unterzeile, Tag, Zahlung der Karte)."""
    if not conn.execute("SELECT to_regclass('splitwise_karte')").fetchone()[0]:
        return {}
    from . import zahlungen
    found: dict[str, tuple] = {}
    wanted = {a for row in conn.execute("SELECT von, zu FROM verknuepfung WHERE von ~ '^(zahlung|splitwise):' OR zu ~ '^(zahlung|splitwise):'").fetchall()
              for a in row}
    pay_ids = {int(a.split(":")[1]) for a in wanted if a.startswith("zahlung:")}
    card_ids = {int(a.split(":")[1]) for a in wanted if a.startswith("splitwise:")}
    for card_id, payment_id, title, day, amount in conn.execute(
            "SELECT k.id, k.zahlung_id, k.beschreibung, z.datum, z.betrag FROM splitwise_karte k JOIN zahlung z ON z.id = k.zahlung_id "
            "WHERE k.id = ANY(%s)", (list(card_ids),)).fetchall():
        found[f"splitwise:{card_id}"] = ("splitwise", title or "Splitwise-Karte", f"{amount:.2f} €", day, f"zahlung:{payment_id}")
        pay_ids.add(payment_id)
    for row in zahlungen.rows(conn, "id = ANY(%s)", (list(pay_ids),)):
        sign = "−" if row["richtung"] == "ab" else "+"
        found[f"zahlung:{row['id']}"] = ("zahlung", zahlungen.title(row), f"{sign}{row['betrag']:.2f} € · {row['empfaenger']}", row["datum"], "")
    return found


def _money_node(g: Graph, money: dict[str, tuple], address: str) -> None:
    kind, title, sub, day, payment = money[address]
    g.node(address, kind, title, sub[:120], _iso(day))
    if payment and payment in money:   # die Karte zeigt ihre Zahlung mit
        if payment not in g.nodes:
            _money_node(g, money, payment)
        g.edge(address, payment, "zahlung")


def _public(g: Graph, node_id: str, **extra: Any) -> dict[str, Any]:
    node = g.nodes[node_id]
    return {key: node.get(key) for key in ("id", "art", "art_name", "titel", "info", "datum", "adresse", "status", "aufgabe_id")} | {"grad": g.degree(node_id), **extra}


def _edges(g: Graph, shown: set[str], guessed: bool) -> list[dict[str, Any]]:
    out = []
    for a in shown:
        for b, data in g.adj.get(a, {}).items():
            if a < b and b in shown and (guessed or data["fest"]):
                out.append({"von": a, "zu": b, **data})
    return out


def _allowed(g: Graph, kinds: set[str]):
    return lambda node_id: g.nodes[node_id]["art"] in kinds


def _rank(g: Graph, node_id: str) -> tuple:
    """Reihenfolge der Nachbarn: erst woran etwas haengt (Vorgang, Vertrag ...), dann Eintraege, neueste zuerst."""
    node = g.nodes[node_id]
    return (node["art"] not in HUBS, -(date.fromisoformat(node["datum"]).toordinal() if node["datum"] else 0), node["titel"].lower())


def around(g: Graph, center: str, *, depth: int = 1, kinds: set[str] | None = None, guessed: bool = True,
           caps: dict[str, int] | None = None) -> dict[str, Any]:
    """Das Umfeld eines Knotens: er selbst, seine Nachbarn und, bei depth 2, deren Nachbarn. Gekuerzt wird nach
    Neuheit; an jedem Knoten steht, wie viele Nachbarn nicht gezeigt sind (mehr). caps: die Grenzen (siehe LIMITS)."""
    caps = caps or {name: spec[2] for name, spec in LIMITS.items()}
    first_ring, second_ring, most = caps["nachbarn"], caps["weitere"], max(caps["knoten"], 2)
    if center not in g.nodes:
        raise LookupError(f"{center} gibt es im Graphen nicht.")
    ok = _allowed(g, set(kinds or KINDS) | {g.nodes[center]["art"]})
    near = lambda node_id: sorted((other for other, data in g.adj.get(node_id, {}).items() if ok(other) and (guessed or data["fest"])), key=lambda o: _rank(g, o))
    level = {center: 0}
    ring = near(center)
    for other in ring[:min(first_ring, most - 1)]:
        level[other] = 1
    if depth >= 2:
        for first in [node_id for node_id, step in level.items() if step == 1]:
            if g.nodes[first]["art"] in WIDE:   # ein Absender mit 300 Mails wuerde alles zudecken
                continue
            added = 0
            for other in near(first):
                if len(level) >= most or added >= second_ring:
                    break
                if other not in level:
                    level[other] = 2
                    added += 1
    shown = set(level)
    nodes = [_public(g, node_id, tiefe=step, mehr=sum(1 for other in near(node_id) if other not in shown)) for node_id, step in level.items()]
    return {"mitte": center, "knoten": nodes, "kanten": _edges(g, shown, guessed), "gekuerzt": len(ring) > len([1 for step in level.values() if step == 1]) or (depth >= 2 and len(level) >= most)}


def overview(g: Graph, *, kinds: set[str] | None = None, guessed: bool = True, caps: dict[str, int] | None = None) -> dict[str, Any]:
    """Die Uebersicht: nur woran Eintraege haengen (Vorgaenge, Vertraege, Absender, Steuerjahre, auf Wunsch Schlagworte).
    Briefe und Mails stehen als Zahl am Knoten. Zwei Knoten sind verbunden, wenn sie Eintraege teilen."""
    wanted = set(kinds or ("vorgang", "vertrag", "absender", "steuer")) & set(HUBS)
    items = lambda node_id: [other for other, data in g.adj.get(node_id, {}).items() if g.nodes[other]["art"] in ITEMS and data["fest"]]   # Vorschlaege zaehlen nicht mit
    size = {node_id: len(items(node_id)) for node_id, node in g.nodes.items() if node["art"] in wanted}
    keep: list[str] = []
    limit = (caps or {}).get("uebersicht", LIMITS["uebersicht"][2])
    for kind in ("vorgang", "vertrag", "steuer", "absender", "schlagwort"):
        found = [node_id for node_id in size if g.nodes[node_id]["art"] == kind
                 and (kind not in ("absender", "schlagwort") or size[node_id] >= 2)
                 and (kind != "vorgang" or g.nodes[node_id].get("status") == "aktiv" or size[node_id])]
        keep += sorted(found, key=lambda node_id: (-size[node_id], g.nodes[node_id]["titel"].lower()))[:limit]
    shown = set(keep)
    weight: Counter = Counter()
    for node_id, node in g.nodes.items():   # gemeinsame Eintraege verbinden zwei Sammelpunkte
        if node["art"] in ITEMS:
            hubs = sorted(other for other, data in g.adj.get(node_id, {}).items() if other in shown and (guessed or data["fest"]))
            weight.update(combinations(hubs, 2))
    edges = _edges(g, shown, guessed)
    direct = {(edge["von"], edge["zu"]) for edge in edges}
    edges += [{"von": a, "zu": b, "art": "gemeinsam", "fest": True, "gewicht": count} for (a, b), count in weight.most_common(400) if (a, b) not in direct]
    return {"mitte": None, "knoten": [_public(g, node_id, tiefe=1, anzahl=size[node_id], mehr=size[node_id]) for node_id in keep], "kanten": edges,
            "gekuerzt": len(size) > len(keep)}


def path(g: Graph, start: str, goal: str, *, kinds: set[str] | None = None, guessed: bool = True) -> dict[str, Any]:
    """Der kuerzeste Weg zwischen zwei Knoten (die wenigsten Schritte). Zwischenknoten nur aus kinds; bestaetigte
    Verbindungen werden bei gleicher Laenge bevorzugt. LookupError, wenn es einen der Knoten nicht gibt; ohne Weg
    ist "knoten" leer."""
    for node_id in (start, goal):
        if node_id not in g.nodes:
            raise LookupError(f"{node_id} gibt es im Graphen nicht.")
    allowed = set(kinds or KINDS)
    before: dict[str, str | None] = {start: None}
    ring = [start]
    while ring and goal not in before:
        nxt = []
        for node_id in ring:
            # erst bestaetigte, dann vermutete Nachbarn: So gewinnt bei gleicher Laenge der bestaetigte Weg
            for other, data in sorted(g.adj.get(node_id, {}).items(), key=lambda pair: (not pair[1]["fest"], pair[0])):
                if other in before or (not guessed and not data["fest"]):
                    continue
                if other != goal and g.nodes[other]["art"] not in allowed:
                    continue
                before[other] = node_id
                nxt.append(other)
        ring = nxt
    if goal not in before:
        return {"mitte": start, "ziel": goal, "knoten": [], "kanten": [], "schritte": 0, "gekuerzt": False}
    steps, node_id = [], goal
    while node_id is not None:
        steps.append(node_id)
        node_id = before[node_id]
    steps.reverse()
    nodes = [_public(g, node_id, tiefe=index, mehr=0, schritt=index) for index, node_id in enumerate(steps)]
    edges = [{"von": a, "zu": b, **g.adj[a][b]} for a, b in zip(steps, steps[1:])]
    return {"mitte": start, "ziel": goal, "knoten": nodes, "kanten": edges, "schritte": len(steps) - 1, "gekuerzt": False}


def find(g: Graph, words: tuple[str, ...], limit: int = 20) -> list[dict[str, Any]]:
    """Knoten, in deren Titel oder Zusatz alle Woerter vorkommen: Sammelpunkte zuerst, dann die neuesten Eintraege."""
    low = [word.lower() for word in words if word.strip()]
    if not low:
        return []
    hits = [node_id for node_id, node in g.nodes.items() if all(word in f"{node['titel']} {node['info']} {node_id}".lower() for word in low)]
    in_title = lambda node_id: all(word in g.nodes[node_id]["titel"].lower() for word in low)   # Treffer im Namen vor Treffern im Zusatz
    return [_public(g, node_id) for node_id in sorted(hits, key=lambda node_id: (not in_title(node_id), *_rank(g, node_id)))[:limit]]


def counts(g: Graph) -> dict[str, Any]:
    per = Counter(node["art"] for node in g.nodes.values())
    return {"knoten": len(g.nodes), "kanten": sum(len(v) for v in g.adj.values()) // 2, "je_art": {kind: per.get(kind, 0) for kind in KINDS if per.get(kind)}}


def cutoff(days: int | None, today: date | None = None) -> str:
    return ((today or date.today()) - timedelta(days=days)).isoformat() if days else ""
