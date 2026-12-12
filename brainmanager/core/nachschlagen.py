"""Nachschlagen auf Wunsch des Modells: Statt nur mit dem zu antworten, was die App vorab herausgesucht hat, kann
ein lokales Modell selbst nach Begriffen suchen, einen Brief ganz lesen (wenn er passt) oder gezielt einzelne
Abschnitte anfordern. Die App liefert das, das Modell antwortet danach. Hoechstens ROUNDS Runden.

Ein Modell, das sehen kann, darf sich ausserdem einzelne Seiten als Bild ansehen (seiten.py).

Nur fuer lokale Modelle: Hier gehen volle Brieftexte und Seiten heraus, das darf nie an eine Online-KI."""
from __future__ import annotations

import re
from typing import Any, Callable

import psycopg

from . import abschnitte, seiten, suchsprache, verdichten
from .archiv import window
from .search import query_terms

ROUNDS = 2            # so oft darf das Modell nachschlagen, dann muss es antworten
WIDE = 16000          # ab so vielen Token Fenster (Qwen 4 mit 16k) darf mehr Text mit


def sizes(context: int) -> dict[str, int]:
    """Wie viel Text in ein Gespraech darf, je nach Fenster des Modells. Die Werte fuer 8k sind die bisherigen;
    mit 16k passt ein Brief bis 13.000 Zeichen ganz (rund 80 % der Briefe auf dem Heim-PC)."""
    if context >= WIDE:
        return {"prompt": 19000, "opened": 12000, "whole": 13000, "budget": 13000, "card": 14000, "archive": 6000}
    return {"prompt": 9000, "opened": 5200, "whole": 6000, "budget": 6500, "card": 6000, "archive": 3500}
WHOLE = 6000          # bis zu dieser Laenge kommt ein Brief beim Lesen ganz; laengere mit Anfang und Abschnittsliste
BUDGET = 6500         # so viel Nachgeschlagenes geht hoechstens in eine Runde
HITS = 6              # Treffer je Suchbegriff
READ = re.compile(r"^(brief|mail):([1-9]\d{0,9})(?:#([1-9]\d{0,3}))?$")
PAGE = re.compile(r"^brief:([1-9]\d{0,9})@([1-9]\d{0,2})$")
PAGES = 2             # so viele Seiten je Runde
PAGES_TOTAL = 2       # und insgesamt je Antwort: jede Seite kostet rund 15 s und 1300 Token des Fensters

FIELD: dict[str, Any] = {
    "type": "object",
    "description": "nur fuellen, wenn du erst nachschlagen musst; sonst beide Listen leer",
    "properties": {
        "suche": {"type": "array", "maxItems": 3, "items": {"type": "string"},
                  "description": "Suchbegriffe fuer alle Briefe und Mails: einzelne Woerter oder kurze Namen"},
        "lesen": {"type": "array", "maxItems": 4, "items": {"type": "string"},
                  "description": "brief:N (ganz), brief:N#K (Abschnitt K) oder mail:N"},
        "fokus": {"type": "string", "description": "worauf es ankommt; danach verdichtet die App zu lange Texte"},
    },
    "required": ["suche", "lesen", "fokus"],
}

PAGE_FIELD: dict[str, Any] = {"type": "array", "maxItems": PAGES, "items": {"type": "string"},
                              "description": "brief:N@S zeigt dir Seite S des Briefs N als Bild"}

INSTRUCTION = """
NACHSCHLAGEN: Du kannst selbst in allen Briefen und Mails des Nutzers nachschlagen. Reicht dir nicht, was oben steht,
um sicher und mit Beleg zu antworten (der volle Text eines Briefs, eine bestimmte Stelle, ein Begriff, nach dem noch
niemand gesucht hat), dann lass antwort leer und fuelle nachschlagen: suche = bis zu 3 Suchbegriffe, lesen = bis zu 4
Adressen (brief:N liest den ganzen Brief, wenn er passt, sonst Anfang und Abschnittsliste; brief:N#K liest Abschnitt K;
mail:N die Mail). Ein Suchbegriff darf eingrenzen: "genaue Wortfolge", -ausschliessen, A ODER B, absender:Name,
jahr:2024 oder jahr:2022-2024, kategorie:Steuer, art:Bescheid (z. B. "Zulage absender:WWK jahr:2024"). Die App liefert es
unter NACHGESCHLAGEN, dann antwortest du. Schlag nur nach, wenn es noetig ist; was
schon oben steht, forderst du nicht noch einmal an.
Zu lange Texte stehen VERDICHTET da: die passendsten Saetze im Wortlaut, je Abschnitt (#K), Luecken als "…". Reicht dir
das nicht, lies einen Abschnitt ganz (brief:N#K). Passt die Auswahl nicht zur Frage (etwa bei "Was soll ich tun?"),
nenne in fokus, worauf es ankommt (z. B. "Fristen, Betraege, Kuendigung"), und fordere den Brief noch einmal an
(lesen brief:N): Die App waehlt dann danach aus. Sonst lass fokus leer."""

PAGE_INSTRUCTION = """
Du kannst dir ausserdem Seiten als Bild ansehen: seiten = bis zu 2 Angaben brief:N@S (Seite S von Brief N). Nutze das,
wenn der erkannte Text nicht reicht (Formulare, Tabellen, Ankreuzfelder, Stempel, Handschrift) oder der Nutzer darum bittet."""

LAST = """
NACHGESCHLAGEN enthaelt, was du angefordert hast. Antworte jetzt damit; nachschlagen geht nicht mehr. Nenne die
Schreiben, auf die du dich stuetzt, mit Adresse. Steht das Gesuchte nicht drin, sag das."""


def with_field(schema: dict[str, Any], pages: bool = False, focus: bool = True) -> dict[str, Any]:
    """Das Antwortschema mit dem Feld nachschlagen (pages: auch Seiten als Bild; focus: auch einen Fokus)."""
    props = dict(FIELD["properties"])
    required = list(FIELD["required"])
    if not focus:
        props.pop("fokus")
        required.remove("fokus")
    if pages:
        props["seiten"] = PAGE_FIELD
        required.append("seiten")
    field = {**FIELD, "properties": props, "required": required}
    return {**schema, "properties": {**schema["properties"], "nachschlagen": field},
            "required": [*schema.get("required", []), "nachschlagen"]}


def instruction(pages: bool = False, focus: bool = True) -> str:
    text = INSTRUCTION if focus else INSTRUCTION.split("Passt die Auswahl nicht zur Frage")[0].rstrip() + "\n"
    return text + (PAGE_INSTRUCTION if pages else "")


FOCUS_SCHEMA: dict[str, Any] = {"type": "object", "properties": {"fokus": {"type": "string"}}, "required": ["fokus"]}
FOCUS_FIRST = """ERSTER SCHRITT: Unterlagen oben sind VERDICHTET. Antworte noch nicht. Nenne in fokus in wenigen Woertern, worauf
es fuer die Frage des Nutzers ankommt (etwa "Fristen, Betraege, Kuendigung"); danach waehlt die App die Saetze danach aus."""


def wanted(raw: dict[str, Any], done: set[str] | None = None, focus: bool = True) -> dict[str, list[str]] | None:
    """Was das Modell nachschlagen will, bereinigt; None, wenn nichts (oder nur schon Erledigtes)."""
    ask = raw.get("nachschlagen") if isinstance(raw, dict) else None
    if not isinstance(ask, dict):
        return None
    done = done or set()
    words = [" ".join(str(w).split())[:60] for w in (ask.get("suche") or []) if isinstance(w, str)]
    words = [w for w in dict.fromkeys(words) if len(w) >= 3 and f"suche:{w.lower()}" not in done][:3]
    reads = [str(r).strip().lower() for r in (ask.get("lesen") or []) if isinstance(r, str)]
    focus = " ".join(str(ask.get("fokus") or "").split())[:120] if focus else ""
    # ein schon gelesener Brief darf mit einem neuen Fokus noch einmal kommen: dann anders verdichtet
    reads = [r for r in dict.fromkeys(reads)
             if READ.match(r) and (r not in done or (focus and f"{r}|{focus.lower()}" not in done))][:4]
    shown = sum(1 for key in done if PAGE.match(key))
    pages = [str(r).strip().lower() for r in (ask.get("seiten") or []) if isinstance(r, str)]
    pages = [r for r in dict.fromkeys(pages) if PAGE.match(r) and r not in done][:max(0, min(PAGES, PAGES_TOTAL - shown))]
    request = {"suche": words, "lesen": reads}
    if focus and reads:
        request["fokus"] = focus
    if pages:
        request["seiten"] = pages
    return request if words or reads or pages else None


def label(request: dict[str, list[str]]) -> list[str]:
    """Fuer die Anzeige unter der Antwort: „Kinderzulage“, brief:412"""
    return ([f"„{w}“" for w in request["suche"]] + request["lesen"] + [f"Seite {r.split('@')[1]} von {r.split('@')[0]}" for r in request.get("seiten", [])]
            + ([f"Fokus „{request['fokus']}“"] if request.get("fokus") else []))


def done_keys(request: dict[str, list[str]]) -> set[str]:
    """Was nach dieser Anfrage als erledigt gilt und nicht noch einmal geholt wird."""
    focus = (request.get("fokus") or "").lower()
    return ({f"suche:{w.lower()}" for w in request["suche"]} | set(request["lesen"]) | set(request.get("seiten", []))
            | ({f"{r}|{focus}" for r in request["lesen"]} if focus else set()))


def pages(request: dict[str, list[str]], fetch: Callable[[int], bytes] | None) -> tuple[str, list[tuple[bytes, str]]]:
    """Die angeforderten Seiten als Bilder, dazu je eine Zeile Text, welches Bild welche Seite ist."""
    lines, images = [], []
    for ref in request.get("seiten", []):
        doc_id, page = (int(x) for x in PAGE.match(ref).groups())
        try:
            if fetch is None:
                raise ValueError("Seiten ansehen geht hier nicht.")
            image, count = seiten.render(fetch(doc_id), page)
        except ValueError as exc:
            lines.append(f"{ref}: {exc}")
            continue
        except Exception:   # Paperless nicht erreichbar, Datei kaputt: das Gespraech geht weiter
            lines.append(f"{ref}: Die Seite liess sich nicht laden.")
            continue
        images.append((image, "image/jpeg"))
        lines.append(f"{ref}: Seite {page} von {count}, als Bild angehaengt.")
    return "\n".join(lines), images


def run(conn: psycopg.Connection, request: dict[str, list[str]], budget: int = BUDGET, whole: int = WHOLE,
        query: str = "", embed: Callable[[list[str]], list[list[float]]] | None = None, condense: bool = True,
        notes: list[dict] | None = None) -> str:
    """Fuehrt die Anfrage aus und liefert den Text fuer NACHGESCHLAGEN. Zu lange Briefe und Mails kommen verdichtet:
    nach dem Fokus des Modells, sonst nach der Frage des Nutzers (`query`)."""
    focus = request.get("fokus") or query
    parts = ([_search(conn, word) for word in request["suche"]]
             + [_read(conn, ref, whole, focus, embed, condense, notes) for ref in request["lesen"]])
    out, used = [], 0
    for part in parts:
        if used + len(part) > budget:
            part = part[:max(0, budget - used - 40)].rstrip() + " … (gekuerzt, kein Platz mehr)"
        out.append(part)
        used += len(part)
        if used >= budget:
            break
    return "\n\n".join(out)


def _search(conn: psycopg.Connection, word: str) -> str:
    """Briefe und Mails, in deren Text der Begriff steht, je Treffer mit Adresse und der Stelle."""
    query = suchsprache.parse(word)
    if query.special:
        return _search_syntax(conn, word, query)
    terms = query_terms(word) or [word.lower()]
    rows = conn.execute(
        "SELECT s.paperless_id, s.nr, s.text, d.titel, d.absender, d.datum FROM abschnitt s JOIN dokument d USING (paperless_id), "
        "plainto_tsquery('german', %s) q WHERE s.nr > 0 AND (s.tsv @@ q OR s.text ILIKE %s) "
        "ORDER BY ts_rank(s.tsv, q) DESC, d.datum DESC NULLS LAST LIMIT 40", (word, f"%{word}%")).fetchall()
    lines, per = [], {}
    for doc_id, nr, text, title, sender, day in rows:
        if per.get(doc_id, 0) >= 2:
            continue
        per[doc_id] = per.get(doc_id, 0) + 1
        lines.append(f"- brief:{doc_id}#{nr} | {day.isoformat() if day else 'ohne Datum'} | {(sender or '')[:40]} | {(title or '')[:60]}\n"
                     f"  „{window(text, terms, 280)}“")
        if len(lines) >= HITS:
            break
    mails = conn.execute("SELECT id, titel, absender, empfangen::date, text FROM eintrag WHERE art = 'mail' AND "
                         "(titel ILIKE %s OR text ILIKE %s) ORDER BY empfangen DESC LIMIT 3", (f"%{word}%", f"%{word}%")).fetchall()
    lines += [f"- mail:{ref} | {day.isoformat() if day else 'ohne Datum'} | {(sender or '')[:40]} | {(title or '')[:60]}\n"
              f"  „{window(text or '', terms, 200)}“" for ref, title, sender, day, text in mails]
    return f"Suche „{word}“: " + (f"{len(lines)} Treffer\n" + "\n".join(lines) if lines else "nichts gefunden.")


def _hits(rows: list[tuple], terms: list[str]) -> list[str]:
    lines, per = [], {}
    for doc_id, nr, text, title, sender, day in rows:
        if per.get(doc_id, 0) >= 2:
            continue
        per[doc_id] = per.get(doc_id, 0) + 1
        lines.append(f"- brief:{doc_id}#{nr} | {day.isoformat() if day else 'ohne Datum'} | {(sender or '')[:40]} | {(title or '')[:60]}\n"
                     f"  „{window(text, terms, 280)}“")
        if len(lines) >= HITS:
            break
    return lines


def _search_syntax(conn: psycopg.Connection, word: str, query: suchsprache.Query) -> str:
    """Wie _search, aber mit Suchsprache (suchsprache.py): Die Begriffe muessen im selben Abschnitt stehen, ein Ausschluss
    gilt fuer den ganzen Brief, Filter gelten fuer den Brief (bei Mails Absender und Jahr)."""
    terms = [term.replace("*", "") for term in query.terms]
    found = suchsprache.filters(query, sender="d.absender", year="d.datum", category="d.kategorie", kind="(coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, ''))")
    rows = []
    if found is not None:
        positive, params = suchsprache.like("s.text", suchsprache.Query(groups=query.groups))
        hidden = ["NOT EXISTS (SELECT 1 FROM abschnitt o WHERE o.paperless_id = s.paperless_id AND o.text ~* %s)"] * len(query.exclude)
        sql = " AND ".join([positive, found[0], *hidden])
        rows = conn.execute(
            "SELECT s.paperless_id, s.nr, s.text, d.titel, d.absender, d.datum FROM abschnitt s JOIN dokument d USING (paperless_id) "
            f"WHERE s.nr > 0 AND {sql} ORDER BY d.datum DESC NULLS LAST, s.nr LIMIT 60",
            params + found[1] + [suchsprache.pattern(term) for term in query.exclude]).fetchall()
    lines = _hits(rows, terms)
    mail = suchsprache.where("titel || ' ' || absender || ' ' || text", query, sender="absender", year="empfangen")
    if mail is not None:
        lines += [f"- mail:{ref} | {day.isoformat() if day else 'ohne Datum'} | {(sender or '')[:40]} | {(title or '')[:60]}\n"
                  f"  „{window(text or '', terms, 200)}“" for ref, title, sender, day, text in conn.execute(
                      f"SELECT id, titel, absender, empfangen::date, text FROM eintrag WHERE art = 'mail' AND {mail[0]} "
                      "ORDER BY empfangen DESC LIMIT 3", mail[1]).fetchall()]
    return f"Suche „{word}“: " + (f"{len(lines)} Treffer\n" + "\n".join(lines) if lines else "nichts gefunden.")


def letter(conn: psycopg.Connection, doc_id: int, room: int = WHOLE, query: str = "",
           embed: Callable[[list[str]], list[list[float]]] | None = None, condense: bool = True,
           notes: list[dict] | None = None) -> str:
    """Ein Brief zum Lesen: ganz, wenn er in `room` passt. Sonst verdichtet (verdichten.py): die Saetze, die zu
    `query` am besten passen, im Wortlaut je Abschnitt, dazu fuer die uebrigen Abschnitte ihre Kurzfassung (sofern
    erzeugt, abschnitte.py) oder ihren Anfang. Leer, wenn es den Brief nicht gibt.
    condense=False (Verdichten aus): Anfang des Briefs und Liste der uebrigen Abschnitte, wie vor dem Verdichten.
    notes: hier haengt die Funktion an, was sie verdichtet hat (fuer die Zeile unter der Antwort)."""
    head = conn.execute("SELECT titel, absender, datum FROM dokument WHERE paperless_id = %s", (doc_id,)).fetchone()
    if not head:
        return ""
    abschnitte.ensure_schema(conn)
    sections = conn.execute("SELECT nr, text, coalesce(nullif(kurz, '-'), '') FROM abschnitt WHERE paperless_id = %s AND nr > 0 "
                            "ORDER BY nr", (doc_id,)).fetchall()
    title = f"brief:{doc_id} | {head[2].isoformat() if head[2] else 'ohne Datum'} | {(head[1] or '')[:40]} | {(head[0] or '')[:80]}"
    full = "\n\n".join(text for _, text, _ in sections)
    if len(full) <= room:
        return f"{title} (ganzer Text, {len(sections)} Abschnitte)\n{full or '(kein Text erkannt)'}"
    if not condense:
        return _start(doc_id, title, sections, room, len(full))
    picked, kept, total, shown = verdichten.condense_sections([(nr, text) for nr, text, _ in sections], query,
                                                             int(room * 0.75), embed)
    if notes is not None:
        notes.append({"adresse": f"brief:{doc_id}", "behalten": kept, "gesamt": total, "nach": query[:80]})
    rest = [(nr, short or " ".join(text.split())[:70]) for nr, text, short in sections if nr not in shown]
    overview, used = [], 0
    for nr, short in rest:
        line = f"#{nr}: {short}"
        if used + len(line) > room * 0.25:
            overview.append("…")
            break
        overview.append(line)
        used += len(line) + 2
    basis = f"nach „{query[:60]}“" if query.strip() else "nach Datum, Betrag und Frist"
    return (f"{title} (verdichtet: zu lang zum ganzen Lesen, {len(full)} Zeichen in {len(sections)} Abschnitten. "
            f"Behalten sind {kept} von {total} Saetzen im Wortlaut, ausgewaehlt {basis}. Einen Abschnitt ganz: lesen "
            f"brief:{doc_id}#K; anders auswaehlen: lesen brief:{doc_id} mit einem fokus)\n{picked}"
            + (("\nUebrige Abschnitte" + (" (Kurzfassung)" if any(short for _, _, short in sections) else "") + ": "
                + "; ".join(overview)) if overview else ""))


def _start(doc_id: int, title: str, sections: list[tuple], room: int, length: int) -> str:
    """Ein zu langer Brief ohne Verdichten: sein Anfang und welche Abschnitte es noch gibt."""
    start, used = [], 0
    for nr, text, _ in sections:
        if used + len(text) > room * 0.7 and start:
            break
        start.append((nr, text))
        used += len(text)
    rest = sections[len(start):]
    overview = "; ".join(f"#{nr}: {short or ' '.join(text.split())[:60]}" for nr, text, short in rest[:25])
    return (f"{title} (zu lang zum ganzen Lesen: {length} Zeichen, {len(sections)} Abschnitte; hier Abschnitt 1 bis "
            f"{start[-1][0] if start else 0})\n" + "\n\n".join(text for _, text in start)
            + (f"\nWeitere Abschnitte (lies sie mit brief:{doc_id}#K): {overview}" + (" …" if len(rest) > 25 else "") if rest else ""))


def _read(conn: psycopg.Connection, ref: str, whole: int = WHOLE, query: str = "",
          embed: Callable[[list[str]], list[list[float]]] | None = None, condense: bool = True,
          notes: list[dict] | None = None) -> str:
    kind, number, section = READ.match(ref).groups()
    number = int(number)
    if kind == "mail":
        row = conn.execute("SELECT titel, absender, empfangen::date, text FROM eintrag WHERE id = %s", (number,)).fetchone()
        if not row:
            return f"{ref}: gibt es nicht."
        body, kept, total = verdichten.condense(row[3] or "", query, whole, embed) if condense else ((row[3] or "")[:whole], 0, 0)
        note = f" (verdichtet: {kept} von {total} Saetzen)" if kept < total else ""
        if kept < total and notes is not None:
            notes.append({"adresse": ref, "behalten": kept, "gesamt": total, "nach": query[:80]})
        return f"mail:{number} | {row[2].isoformat() if row[2] else 'ohne Datum'} | {(row[1] or '')[:40]} | {(row[0] or '')[:80]}{note}\n{body}"
    if not section:
        return letter(conn, number, whole, query, embed, condense, notes) or f"{ref}: gibt es nicht."
    rows = conn.execute("SELECT nr, text, (SELECT count(*) FROM abschnitt x WHERE x.paperless_id = %s AND x.nr > 0) FROM abschnitt "
                        "WHERE paperless_id = %s AND nr = %s", (number, number, int(section))).fetchall()
    if not rows:
        return f"{ref}: diesen Abschnitt gibt es nicht."
    nr, text, total = rows[0]
    return f"brief:{number}#{nr} (Abschnitt {nr} von {total})\n{text}"


def focus_request(raw: dict[str, Any], refs: list[str]) -> dict[str, Any] | None:
    """Stufe 3: Aus der Antwort auf FOCUS_FIRST wird die Anfrage, die verdichteten Briefe nach dem Fokus neu zu lesen."""
    focus = " ".join(str((raw or {}).get("fokus") or "").split())[:120]
    reads = [ref for ref in dict.fromkeys(refs) if READ.match(ref)][:4]
    return {"suche": [], "lesen": reads, "fokus": focus} if focus and reads else None
