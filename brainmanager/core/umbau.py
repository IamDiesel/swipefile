"""Einen schon abgelegten Scan nachtraeglich anders trennen.

Der gescannte Stapel bleibt als Datei liegen. Aus ihm werden die geaenderten Dokumente neu
geschnitten und ans Archiv uebergeben; die Dokumente, die sie ersetzen, verschwinden erst, wenn
die neuen dort angekommen sind. Dokumente, an denen sich nichts aendert, bleiben unberuehrt.

Was in BrainManager an den ersetzten Dokumenten haengt, geht auf die neuen ueber:
- eine Aufgabe, die du angenommen, auf spaeter gelegt oder erledigt hast, haengt danach am neuen
  Dokument (hatten mehrere ersetzte Dokumente eine, bleiben die uebrigen als eigene Aufgaben stehen),
- Schlagworte (damit auch "Steuer 2026"), Vorgaenge, Angaben zum Steuerbeleg und der bestaetigte
  Vertrag gehen mit,
- unentschiedene Karten und reine Ablage-Eintraege der ersetzten Dokumente verschwinden; das neue
  Dokument bekommt seine eigene Karte.
"""

from __future__ import annotations

import copy
import json
from datetime import date
from typing import Any, Callable

import psycopg

from . import importdienst, scanlauf, vertraege
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_umbau (
    id          serial PRIMARY KEY,
    scanlauf_id integer NOT NULL,
    import_lauf integer,
    status      text NOT NULL DEFAULT 'wartet',   -- wartet: die neuen Dokumente werden eingelesen; fertig; fehler
    alt         jsonb NOT NULL DEFAULT '[]',      -- ersetzte Dokumente: paperless_id, datei, seiten, titel
    neu         jsonb NOT NULL DEFAULT '[]',      -- neue Dokumente: datei (import_datei.id), seiten, vorfahren (paperless_id)
    plan_alt    jsonb NOT NULL DEFAULT '{}',      -- die Trennung davor, falls der Umbau scheitert
    meldung     text NOT NULL DEFAULT '',
    versuche    integer NOT NULL DEFAULT 0,
    erstellt    timestamptz NOT NULL DEFAULT now(),
    beendet     timestamptz
);
-- was ein neues Dokument von den ersetzten uebernimmt, sobald seine Karte da ist
CREATE TABLE IF NOT EXISTS dokument_erbe (
    paperless_id integer PRIMARY KEY,
    schlagworte  text[] NOT NULL DEFAULT '{}',
    vorgaenge    integer[] NOT NULL DEFAULT '{}',
    steuer       jsonb,
    vertrag      integer,
    stufe        integer NOT NULL DEFAULT 0,       -- 0: noch nichts; 1: Schlagworte, Vorgaenge, Steuer sind uebernommen
    erstellt     timestamptz NOT NULL DEFAULT now()
);
"""

KEEP = ("angenommen", "spaeter", "erledigt")   # Aufgaben mit deiner Entscheidung: gehen nie verloren; Reihenfolge = Vorrang
BROKEN = ("abgelehnt", "doppelt", "abgebrochen")
MAX_TRIES = 20


class UmbauProblem(ValueError):
    """Der Scan laesst sich (gerade) nicht neu trennen; der Text sagt, warum."""


@tabellen.once("scan_umbau", "dokument_erbe")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.commit()


# ---- Was liegt gerade im Archiv, und was haengt daran -------------------------------------------

def filed(conn: psycopg.Connection, run_id: int) -> list[dict[str, Any]]:
    """Die Dokumente, die aus diesem Scan im Archiv liegen: ihre Seiten (0-basiert) und ihre Datei
    im Importlauf. Nach einem Umbau steht die Zuordnung im Plan; davor ergibt sie sich aus der
    Reihenfolge der Uebergabe (Teil 01, Teil 02 ...)."""
    row = conn.execute("SELECT plan, import_lauf FROM scanlauf WHERE id = %s", (run_id,)).fetchone()
    if not row:
        raise LookupError(f"Scan {run_id} nicht gefunden")
    plan, import_id = row[0] or {}, row[1]
    if plan.get("ablage") is not None:
        pairs = [(list(item["seiten"]), item["datei"]) for item in plan["ablage"]]
    else:
        files = [r[0] for r in conn.execute("SELECT id FROM import_datei WHERE lauf_id = %s ORDER BY id", (import_id,))]
        parts = scanlauf.parts_of(plan)
        if len(files) != len(parts):
            raise UmbauProblem("Die abgelegten Dokumente lassen sich den Seiten nicht mehr sicher zuordnen.")
        pairs = list(zip(parts, files))
    info = {r[0]: r[1:] for r in conn.execute(
        "SELECT id, status, paperless_id, name FROM import_datei WHERE id = ANY(%s)", ([file for _, file in pairs],))}
    out = []
    for pages, file_id in pairs:
        status, doc_id, name = info.get(file_id, ("fehlt", None, ""))
        out.append({"seiten": pages, "datei": file_id, "status": status, "paperless_id": doc_id, "name": name})
    return out


def artifacts(conn: psycopg.Connection, doc_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Je Dokument, was in BrainManager daran haengt: Steckbrief, Karte oder Aufgabe, Schlagworte,
    Vorgaenge, Vertrag, Steuerjahre."""
    found: dict[int, dict[str, Any]] = {doc_id: {"titel": "", "absender": "", "datum": None, "aufgabe": None, "schlagworte": [],
                                                 "vorgaenge": [], "vorgang_ids": [], "vertrag": None, "steuer": []} for doc_id in doc_ids}
    if not doc_ids:
        return found
    for doc_id, title, sender, day in conn.execute(
            "SELECT paperless_id, titel, absender, datum FROM dokument WHERE paperless_id = ANY(%s)", (doc_ids,)):
        found[doc_id].update(titel=title or "", absender=sender or "", datum=day.isoformat() if day else None)
    tasks: dict[int, int] = {}
    for task_id, doc_id, status, title, due, tags, before in conn.execute(
            "SELECT id, paperless_id, status, titel, faellig, schlagworte, vorher FROM aufgabe WHERE paperless_id = ANY(%s)", (doc_ids,)):
        tasks[task_id] = doc_id
        found[doc_id]["aufgabe"] = {"id": task_id, "status": status, "titel": title, "faellig": due.isoformat() if due else None,
                                    "entschieden": bool(before)}
        found[doc_id]["schlagworte"] = list(tags or [])
        found[doc_id]["steuer"] = sorted(int(tag[-4:]) for tag in tags or [] if tag.startswith("Steuer ") and tag[-4:].isdigit())
    if tasks:
        for task_id, thread_id, name in conn.execute(
                "SELECT x.aufgabe_id, v.id, v.name FROM vorgang_eintrag x JOIN vorgang v ON v.id = x.vorgang_id "
                "WHERE x.aufgabe_id = ANY(%s) ORDER BY v.name", (list(tasks),)):
            found[tasks[task_id]]["vorgaenge"].append(name)
            found[tasks[task_id]]["vorgang_ids"].append(thread_id)
    if conn.execute("SELECT to_regclass('vertrag_beobachtung')").fetchone()[0]:
        for doc_id, contract_id, name, status in conn.execute(
                "SELECT b.ref, v.id, v.name, v.status FROM vertrag_beobachtung b JOIN vertrag v ON v.id = b.vertrag_id "
                "WHERE b.art = 'dokument' AND b.ref = ANY(%s) AND v.status <> 'verworfen'", (doc_ids,)):
            found[doc_id]["vertrag"] = {"id": contract_id, "name": name, "bestaetigt": status in ("aktiv", "gekuendigt")}
    conn.commit()
    return found


# ---- Was sich aendert ---------------------------------------------------------------------------

def change(old: list[dict[str, Any]], parts: list[list[int]]) -> dict[str, Any]:
    """Vergleicht die abgelegten Dokumente mit der neuen Trennung. kept: unveraendert; removed:
    werden ersetzt; created: neue Dokumente mit ihren Vorfahren (ersetzte Dokumente, mit denen sie
    Seiten teilen, in Seitenfolge)."""
    wanted = {tuple(pages) for pages in parts}
    known = {tuple(item["seiten"]): item for item in old}
    removed = [item for item in old if tuple(item["seiten"]) not in wanted]
    created = []
    for pages in parts:
        if tuple(pages) in known:
            continue
        shared = [item for item in removed if set(item["seiten"]) & set(pages)]
        shared.sort(key=lambda item: min(set(item["seiten"]) & set(pages)))
        created.append({"seiten": pages, "vorfahren": shared})
    return {"kept": [known[tuple(pages)] for pages in parts if tuple(pages) in known], "removed": removed, "created": created}


def _carriers(created: list[dict[str, Any]], arts: dict[int, dict[str, Any]]) -> dict[int, int]:
    """Welche Aufgabe an welches neue Dokument geht: Nummer des neuen Dokuments -> paperless_id des
    Vorfahren, dessen Aufgabe es uebernimmt. Jede Aufgabe geht nur an ein Dokument: an das erste,
    das Seiten des alten enthaelt."""
    taken: set[int] = set()
    out: dict[int, int] = {}
    for index, part in enumerate(created):
        options = []
        for order, ancestor in enumerate(part["vorfahren"]):
            doc_id = ancestor["paperless_id"]
            task = arts.get(doc_id, {}).get("aufgabe") if doc_id else None
            if task and task["status"] in KEEP and doc_id not in taken:
                options.append((KEEP.index(task["status"]), order, doc_id))
        if options:
            out[index] = min(options)[2]
            taken.add(out[index])
    return out


def _plan_for(conn: psycopg.Connection, run_id: int, cuts: set[int], dropped: set[int], kept_blank: set[int]):
    row = conn.execute("SELECT status, plan, erstellt, karten FROM scanlauf WHERE id = %s", (run_id,)).fetchone()
    if not row:
        raise LookupError(f"Scan {run_id} nicht gefunden")
    if row[0] != "fertig":
        raise UmbauProblem("Nur ein abgelegter Scan lässt sich nachträglich anders trennen.")
    if not (scanlauf.folder(run_id) / "stapel.pdf").is_file():
        raise UmbauProblem("Der gescannte Stapel ist nicht mehr da; ohne ihn lässt sich nichts neu schneiden.")
    if conn.execute("SELECT 1 FROM scan_umbau WHERE scanlauf_id = %s AND status = 'wartet'", (run_id,)).fetchone():
        raise UmbauProblem("Dieser Scan wird gerade neu getrennt. Bitte warten, bis das fertig ist.")
    old = filed(conn, run_id)
    waiting = [item for item in old if item["status"] in ("uebergeben", "wartet", "extern") or
               (item["status"] == "eingelesen" and item["paperless_id"] is None)]
    if waiting:
        raise UmbauProblem("Das Archiv liest die Dokumente dieses Scans noch ein. Bitte warten, bis der Import fertig ist.")
    plan = scanlauf.arrange(copy.deepcopy(row[1] or {}), cuts, dropped, kept_blank)
    return row, old, plan


def preview(conn: psycopg.Connection, run_id: int, cuts: set[int], dropped: set[int], kept_blank: set[int]) -> dict[str, Any]:
    """Was die neue Trennung bewirkt, ohne etwas zu aendern. Seitenzahlen wie angezeigt (ab 1)."""
    _, old, plan = _plan_for(conn, run_id, cuts, dropped, kept_blank)
    diff = change(old, scanlauf.parts_of(plan))
    arts = artifacts(conn, [item["paperless_id"] for item in old if item["paperless_id"]])
    carriers = _carriers(diff["created"], arts)
    carried = set(carriers.values())

    def title(item):
        return arts.get(item["paperless_id"], {}).get("titel") or item["name"] or "Dokument"

    new = []
    for index, part in enumerate(diff["created"]):
        ancestors = [a for a in part["vorfahren"] if a["paperless_id"]]
        infos = [arts[a["paperless_id"]] for a in ancestors]
        carrier = arts[carriers[index]]["aufgabe"] if index in carriers else None
        contracts = {info["vertrag"]["id"]: info["vertrag"] for info in infos if info["vertrag"] and info["vertrag"]["bestaetigt"]}
        new.append({"seiten": [n + 1 for n in part["seiten"]], "aus": [title(a) for a in part["vorfahren"]],
                    "aufgabe": carrier, "neue_karte": carrier is None,
                    "schlagworte": sorted({tag for info in infos for tag in info["schlagworte"]}),
                    "vorgaenge": sorted({name for info in infos for name in info["vorgaenge"]}),
                    "vertrag": next(iter(contracts.values()))["name"] if len(contracts) == 1 else None})
    alone, gone = [], []
    used_pages = {n for part in diff["created"] for n in part["seiten"]}
    for item in diff["removed"]:
        info = arts.get(item["paperless_id"]) if item["paperless_id"] else None
        task = info["aufgabe"] if info else None
        if task and task["status"] in KEEP and item["paperless_id"] not in carried:
            alone.append(task["titel"])
        elif task and task["status"] == "offen":
            gone.append(task["titel"])
        if not set(item["seiten"]) & used_pages and info and (info["schlagworte"] or info["vorgaenge"]):
            alone.append(f"Schlagworte und Vorgänge von „{title(item)}“ gehen verloren: Keine seiner Seiten bleibt im Archiv.")
    return {"aendert": bool(diff["removed"] or diff["created"]), "bleibt": len(diff["kept"]),
            "entfernt": [{"titel": title(item), "seiten": [n + 1 for n in item["seiten"]], "im_archiv": item["paperless_id"] is not None}
                         for item in diff["removed"]],
            "neu": new, "eigene_aufgaben": alone, "karten_weg": gone}


def start(conn: psycopg.Connection, upload: Callable[[str, bytes], str], run_id: int, cuts: set[int], dropped: set[int],
          kept_blank: set[int]) -> dict[str, Any]:
    """Schneidet die geaenderten Dokumente neu und uebergibt sie ans Archiv. Die ersetzten bleiben,
    bis die neuen angekommen sind (siehe settle)."""
    row, old, plan = _plan_for(conn, run_id, cuts, dropped, kept_blank)
    parts = scanlauf.parts_of(plan)
    diff = change(old, parts)
    if not diff["removed"] and not diff["created"]:
        raise UmbauProblem("An der Trennung hat sich nichts geändert.")
    arts = artifacts(conn, [item["paperless_id"] for item in diff["removed"] if item["paperless_id"]])
    number = conn.execute("SELECT count(*) FROM scan_umbau WHERE scanlauf_id = %s", (run_id,)).fetchone()[0] + 1
    created_day = row[2]
    label = f"{created_day:%Y-%m-%d} Lauf {run_id} Umbau {number}"
    files = scanlauf.write_parts(scanlauf.folder(run_id) / "stapel.pdf", [part["seiten"] for part in diff["created"]], label,
                                 stamp=f"BrainManager Scan {run_id}, neu getrennt ({number})")
    importdienst.ensure_schema(conn)
    new_files = []
    import_id = None
    if files:
        import_id = importdienst.new_run(conn, "scan", f"Scan vom {created_day:%d.%m.%Y} (Lauf {run_id}) neu getrennt, "
                                         f"{len(files)} {'Dokument' if len(files) == 1 else 'Dokumente'}",
                                         {"karte": row[3], "kategorie": None})
        for (name, data), part in zip(files, diff["created"]):
            result = importdienst.add_upload(conn, upload, import_id, name, data, cards=row[3])
            new_files.append({"datei": result["id"], "seiten": part["seiten"],
                              "vorfahren": [a["paperless_id"] for a in part["vorfahren"] if a["paperless_id"]]})
            if result["status"] != "uebergeben":
                # Nichts ist geloescht. Was schon uebergeben wurde, kommt als zusaetzliches Dokument im Archiv an.
                conn.execute("INSERT INTO scan_umbau (scanlauf_id, import_lauf, status, meldung, beendet) VALUES (%s, %s, 'fehler', %s, now())",
                             (run_id, import_id, f"Übergabe ans Archiv fehlgeschlagen: {result['grund']}"[:300]))
                conn.commit()
                raise UmbauProblem(f"Das Archiv hat ein neues Dokument nicht angenommen: {result['grund']} "
                                   "Die bisherigen Dokumente sind unverändert.")
    by_pages = {tuple(item["seiten"]): item["datei"] for item in new_files}
    old_plan = copy.deepcopy(row[1] or {})
    if old_plan.get("ablage") is None:   # die bisherige Zuordnung festhalten, bevor sie sich aendert
        old_plan["ablage"] = [{"seiten": item["seiten"], "datei": item["datei"]} for item in old]
    kept = {tuple(item["seiten"]): item["datei"] for item in diff["kept"]}
    plan["ablage"] = [{"seiten": pages, "datei": kept.get(tuple(pages)) or by_pages[tuple(pages)]} for pages in parts]
    removed = [{"paperless_id": item["paperless_id"], "datei": item["datei"], "seiten": item["seiten"],
                "titel": arts.get(item["paperless_id"], {}).get("titel") or item["name"]} for item in diff["removed"]]
    umbau_id = conn.execute(
        "INSERT INTO scan_umbau (scanlauf_id, import_lauf, alt, neu, plan_alt) VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (run_id, import_id, json.dumps(removed), json.dumps(new_files), json.dumps(old_plan))).fetchone()[0]
    conn.execute("UPDATE scanlauf SET plan = %s WHERE id = %s", (json.dumps(plan), run_id))
    conn.commit()
    return {"id": umbau_id, "neu": len(new_files), "entfernt": len(removed), "bleibt": len(diff["kept"])}


# ---- Abschliessen: die neuen sind da, die alten gehen --------------------------------------------

def settle(conn: psycopg.Connection, delete_remote: Callable[[int], None], today: date | None = None) -> bool:
    """Schliesst wartende Umbauten ab, sobald alle neuen Dokumente im Archiv angekommen sind.
    Gibt zurueck, ob noch einer wartet (dann spaeter wieder aufrufen)."""
    rows = conn.execute("SELECT id, scanlauf_id, alt, neu, plan_alt, versuche FROM scan_umbau WHERE status = 'wartet' ORDER BY id").fetchall()
    conn.commit()
    waiting = False
    for umbau_id, run_id, old, new, old_plan, tries in rows:
        files = {r[0]: r[1:] for r in conn.execute(
            "SELECT id, status, paperless_id, grund FROM import_datei WHERE id = ANY(%s)", ([item["datei"] for item in new],))}
        conn.commit()
        broken = [files.get(item["datei"], ("fehlt", None, "Datei fehlt")) for item in new
                  if files.get(item["datei"], ("fehlt",))[0] in (*BROKEN, "fehlt")]
        if broken:
            # nichts loeschen; die Trennung gilt wieder wie zuvor
            conn.execute("UPDATE scanlauf SET plan = %s WHERE id = %s", (json.dumps(old_plan), run_id))
            conn.execute("UPDATE scan_umbau SET status = 'fehler', beendet = now(), meldung = %s WHERE id = %s",
                         (f"Das Archiv hat ein neues Dokument nicht übernommen ({broken[0][2] or broken[0][0]}). Die bisherigen "
                          "Dokumente sind unverändert; was vom Umbau schon ankam, liegt zusätzlich im Archiv."[:400], umbau_id))
            conn.commit()
            continue
        if any(files[item["datei"]][1] is None for item in new):
            waiting = True
            continue
        for item in new:
            item["paperless_id"] = files[item["datei"]][1]
        try:
            for item in old:   # zuerst im Archiv; erst wenn das geklappt hat, hier aufraeumen
                if item["paperless_id"]:
                    delete_remote(item["paperless_id"])
        except Exception as exc:
            final = tries + 1 >= MAX_TRIES
            conn.execute("UPDATE scan_umbau SET versuche = versuche + 1, meldung = %s, status = %s, beendet = %s WHERE id = %s",
                         (f"Die ersetzten Dokumente ließen sich im Archiv noch nicht löschen: {exc}"[:300],
                          "fehler" if final else "wartet", None, umbau_id))
            conn.commit()
            waiting = waiting or not final
            continue
        _swap(conn, old, new, today or date.today())
        conn.execute("UPDATE scan_umbau SET status = 'fertig', beendet = now(), meldung = '', neu = %s WHERE id = %s",
                     (json.dumps(new), umbau_id))
        conn.commit()
        vertraege.ensure_schema(conn)
        vertraege.consolidate(conn)   # die Schreiben der ersetzten Dokumente sind weg: Stand und Verlauf neu
    inherit(conn)
    return waiting


def _swap(conn: psycopg.Connection, old: list[dict[str, Any]], new: list[dict[str, Any]], today: date) -> None:
    """Haengt um, was an den ersetzten Dokumenten haengt, und nimmt sie aus BrainManager."""
    old_ids = [item["paperless_id"] for item in old if item["paperless_id"]]
    arts = artifacts(conn, old_ids)
    by_id = {item["paperless_id"]: item for item in old if item["paperless_id"]}
    created = [{"seiten": item["seiten"], "vorfahren": [by_id[doc_id] for doc_id in item["vorfahren"] if doc_id in by_id]} for item in new]
    carriers = _carriers(created, arts)
    carried = set(carriers.values())
    steuer = {row[0]: {"art": row[1], "erledigt": row[2], "betrag_eur": float(row[3]) if row[3] is not None else None, "notiz": row[4]}
              for row in conn.execute("SELECT a.paperless_id, s.art, s.erledigt, s.betrag_eur, s.notiz FROM steuer_beleg s "
                                      "JOIN aufgabe a ON a.id = s.aufgabe_id WHERE a.paperless_id = ANY(%s)", (old_ids,))} \
        if conn.execute("SELECT to_regclass('steuer_beleg')").fetchone()[0] else {}
    for index, item in enumerate(new):
        new_id = item["paperless_id"]
        infos = [(doc_id, arts[doc_id]) for doc_id in item["vorfahren"] if doc_id in arts]
        if index in carriers:
            task_id = arts[carriers[index]]["aufgabe"]["id"]
            # Hat das neue Dokument inzwischen schon eine eigene, unentschiedene Karte bekommen, weicht sie deiner Aufgabe.
            fresh = conn.execute("SELECT id, status, vorher FROM aufgabe WHERE paperless_id = %s", (new_id,)).fetchone()
            if fresh and fresh[1] in ("offen", "abgelegt") and not fresh[2]:
                conn.execute("DELETE FROM aufgabe WHERE id = %s", (fresh[0],))
                fresh = None
            if not fresh:
                conn.execute("UPDATE aufgabe SET paperless_id = NULL WHERE id = %s", (task_id,))   # erst loesen: das alte Dokument verschwindet gleich
                item["aufgabe"] = task_id
        others = [(doc_id, info) for doc_id, info in infos if doc_id != carriers.get(index)]
        tags = sorted({tag for _, info in infos for tag in info["schlagworte"]})
        threads = sorted({thread for _, info in others for thread in info["vorgang_ids"]})
        contracts = {info["vertrag"]["id"] for _, info in infos if info["vertrag"] and info["vertrag"]["bestaetigt"]}
        tax = next((steuer[doc_id] for doc_id, _ in others if doc_id in steuer), None)
        if tags or threads or tax or len(contracts) == 1:
            conn.execute(
                "INSERT INTO dokument_erbe (paperless_id, schlagworte, vorgaenge, steuer, vertrag) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (paperless_id) DO UPDATE SET schlagworte = EXCLUDED.schlagworte, vorgaenge = EXCLUDED.vorgaenge, "
                "steuer = EXCLUDED.steuer, vertrag = EXCLUDED.vertrag, stufe = 0",
                (new_id, tags, threads, json.dumps(tax) if tax else None, next(iter(contracts)) if len(contracts) == 1 else None))
    # Aufgaben mit deiner Entscheidung, die kein neues Dokument uebernimmt, bleiben als eigene Aufgaben stehen
    for doc_id, info in arts.items():
        task = info["aufgabe"]
        if not task:
            continue
        moved = any(item.get("aufgabe") == task["id"] for item in new)
        if moved:
            continue
        if task["status"] in KEEP:
            conn.execute("UPDATE aufgabe SET paperless_id = NULL, notiz = trim(both E'\\n' from notiz || E'\\n' || %s) WHERE id = %s",
                         (f"Gehörte zu „{info['titel'] or 'einem Dokument'}“; der Scan wurde am {today:%d.%m.%Y} neu getrennt.", task["id"]))
        else:
            conn.execute("DELETE FROM aufgabe WHERE id = %s", (task["id"],))
    if conn.execute("SELECT to_regclass('vertrag_beobachtung')").fetchone()[0]:
        conn.execute("DELETE FROM vertrag_beobachtung WHERE art = 'dokument' AND ref = ANY(%s)", (old_ids,))
        conn.execute("DELETE FROM vertrag_pruefung WHERE art = 'dokument' AND ref = ANY(%s)", (old_ids,))
    conn.execute("DELETE FROM dokument WHERE paperless_id = ANY(%s)", (old_ids,))
    conn.execute("UPDATE import_datei SET status = 'ersetzt', grund = %s, geaendert = now() WHERE id = ANY(%s)",
                 (f"Am {today:%d.%m.%Y} durch eine neue Trennung ersetzt.", [item["datei"] for item in old]))
    for item in new:   # jetzt, wo die alten Dokumente weg sind, haengt die uebernommene Aufgabe am neuen
        if item.get("aufgabe"):
            conn.execute("UPDATE aufgabe SET paperless_id = %s WHERE id = %s", (item["paperless_id"], item["aufgabe"]))
    conn.commit()


def inherit(conn: psycopg.Connection) -> int:
    """Traegt nach, was neue Dokumente von den ersetzten uebernehmen: Schlagworte, Vorgaenge und
    Steuerangaben, sobald ihre Karte da ist; den bestaetigten Vertrag, sobald das Dokument auf
    Vertraege geprueft ist. Beliebig oft aufrufbar."""
    if not conn.execute("SELECT to_regclass('dokument_erbe')").fetchone()[0]:
        conn.commit()
        return 0
    done = 0
    for doc_id, tags, threads, tax, contract, stage in conn.execute(
            "SELECT paperless_id, schlagworte, vorgaenge, steuer, vertrag, stufe FROM dokument_erbe ORDER BY paperless_id").fetchall():
        if not conn.execute("SELECT 1 FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone():
            if conn.execute("SELECT 1 FROM import_datei WHERE paperless_id = %s AND status = 'eingelesen'", (doc_id,)).fetchone():
                continue   # der Steckbrief kommt noch
            conn.execute("DELETE FROM dokument_erbe WHERE paperless_id = %s", (doc_id,))   # das Dokument gibt es nicht mehr
            continue
        task = conn.execute("SELECT id, schlagworte FROM aufgabe WHERE paperless_id = %s", (doc_id,)).fetchone()
        if stage == 0 and task:
            merged = list(task[1] or []) + [tag for tag in tags if tag not in (task[1] or [])]
            conn.execute("UPDATE aufgabe SET schlagworte = %s WHERE id = %s", (merged, task[0]))
            for thread in threads:
                conn.execute("INSERT INTO vorgang_eintrag (vorgang_id, art, aufgabe_id) SELECT %s, 'aufgabe', %s "
                             "WHERE EXISTS (SELECT 1 FROM vorgang WHERE id = %s) ON CONFLICT (vorgang_id, aufgabe_id) DO NOTHING",
                             (thread, task[0], thread))
            if tax:
                conn.execute("INSERT INTO steuer_beleg (aufgabe_id, art, erledigt, betrag_eur, notiz) VALUES (%s, %s, %s, %s, %s) "
                             "ON CONFLICT (aufgabe_id) DO NOTHING",
                             (task[0], tax.get("art") or "", bool(tax.get("erledigt")), tax.get("betrag_eur"), tax.get("notiz") or ""))
            conn.execute("UPDATE dokument_erbe SET stufe = 1 WHERE paperless_id = %s", (doc_id,))
            stage = 1
            done += 1
        if stage == 1:
            checked = contract is None or conn.execute(
                "SELECT 1 FROM vertrag_pruefung WHERE art = 'dokument' AND ref = %s", (doc_id,)).fetchone()
            if contract is not None and checked:
                alive = conn.execute("SELECT 1 FROM vertrag WHERE id = %s AND status <> 'verworfen'", (contract,)).fetchone()
                moved = conn.execute("UPDATE vertrag_beobachtung SET vertrag_id = %s, fest = false WHERE art = 'dokument' AND ref = %s "
                                     "AND vertrag_id IS DISTINCT FROM %s", (contract, doc_id, contract)).rowcount if alive else 0
                conn.commit()
                if moved:
                    vertraege.consolidate(conn)
            if checked:
                conn.execute("DELETE FROM dokument_erbe WHERE paperless_id = %s", (doc_id,))
    conn.commit()
    return done


def states(conn: psycopg.Connection, run_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Der juengste Umbau je Scan, fuer die Anzeige."""
    if not run_ids or not conn.execute("SELECT to_regclass('scan_umbau')").fetchone()[0]:
        conn.commit()
        return {}
    out = {run_id: {"status": status, "meldung": message} for run_id, status, message in conn.execute(
        "SELECT DISTINCT ON (scanlauf_id) scanlauf_id, status, meldung FROM scan_umbau WHERE scanlauf_id = ANY(%s) "
        "ORDER BY scanlauf_id, id DESC", (run_ids,))}
    conn.commit()
    return out
