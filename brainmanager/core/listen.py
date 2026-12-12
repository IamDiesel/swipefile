"""Listenfragen: Die App sucht vollstaendig heraus, das Sprachmodell fasst zusammen.

"Liste alle Rentenversicherungen", "welche Schreiben habe ich vom Finanzamt aus 2025?": Aus den wenigen
Textstellen, die das Modell je Nachricht sieht, laesst sich keine vollstaendige Liste bilden. Der
Steckbrief-Index kann es dagegen sofort: Jedes Schreiben hat Titel, Absender, Datum, Kategorie und Art.
Dieses Modul erkennt solche Fragen, holt alle passenden Schreiben aus dem Index und gibt dem Modell eine
Zusammenfassung nach Absender mit. Die ganze Liste steht unter der Antwort, zum Anklicken.

Das Modell wird dafuer nicht ein zweites Mal gefragt: Die Antwort dauert nicht laenger.
Briefe werden ueber ihren Steckbrief gefunden. Mails haben keinen: Sie zaehlen, wenn Betreff oder Absender die
Sparte oder die Suchwoerter nennen oder die Mail an einem Vertrag der Sparte haengt; eine Kategorie allein
("alle Schreiben der Kategorie Steuer") findet nur Briefe. Werbe- und Rundmails bleiben draussen.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import psycopg

from . import kategorien, vertragsabgleich

ASKS_LIST = re.compile(r"\b(liste|listen|auflisten|aufz[aä]hl\w*|zeig\w*|welche[rsnm]?|alle[rnsm]?|s[aä]mtliche[rnsm]?|[uü]bersicht|"
                       r"[uü]berblick|such\w*|finde\w*|gibt es|habe ich|hab ich|haben wir|wie ?viele)\b", re.IGNORECASE)
DOC_NOUN = re.compile(r"\b(schreiben|briefe?n?|dokumente?n?|unterlagen|post|papiere|belege?n?)\b", re.IGNORECASE)
# Woerter, die selbst eine Art Schreiben nennen ("Steuerbescheide", "Rechnungen"): Sie fragen nach Schreiben und sind zugleich Suchwort
DOC_KIND = re.compile(r"bescheid|rechnung|mahnung|mitteilung|information|police|schein|kündigung|kuendigung|bestätigung|bestaetigung|"
                      r"nachweis|bescheinigung|antrag|gutachten|befund|auszug|quittung|angebot|protokoll|zeugnis|urkunde")
YEAR = re.compile(r"\b(20\d\d)\b")
STOP = {"liste", "listen", "auflisten", "zeig", "zeige", "zeigen", "welche", "welcher", "welches", "welchen", "alle", "aller", "allen", "alles",
        "sämtliche", "saemtliche", "übersicht", "uebersicht", "überblick", "ueberblick", "such", "suche", "suchen", "finde", "finden", "gibt",
        "habe", "hab", "haben", "ich", "wir", "mir", "mich", "uns", "mal", "bitte", "doch", "denn", "eigentlich", "auf", "aus", "von", "vom", "zu",
        "zum", "zur", "für", "fuer", "mit", "bei", "über", "ueber", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einer",
        "und", "oder", "in", "im", "an", "am", "es", "sind", "ist", "war", "waren", "meine", "meinen", "meiner", "meinem", "mein", "unsere",
        "unseren", "jahr", "jahres", "jahren", "seit", "bis", "noch", "schon", "wie", "viele", "wieviele", "was", "wo", "dazu", "davon", "hier",
        "schreiben", "brief", "briefe", "briefen", "dokument", "dokumente", "dokumenten", "unterlagen", "post", "papiere", "beleg", "belege",
        "belegen", "ablage", "archiv", "abgelegt", "abgelegten", "vorhanden", "thema", "bereich", "kategorie", "art", "aufzählen", "aufzaehlen",
        "auflistung", "nenne", "nenn", "nennen", "sag", "sage", "the", "kannst", "kann", "könntest", "koenntest", "du", "letztes", "letzten",
        "dieses", "diesem", "voriges", "vorigen", "wieviel", "viel", "gesamt", "insgesamt", "als", "nach", "vor", "ab", "um", "nur", "auch",
        "nicht", "kein", "keine", "gern", "gerne", "genau", "neu", "neue", "neuen", "neueste", "neuesten", "letzte", "alt", "alte", "älteste",
        "aelteste", "erhalten", "bekommen", "gekommen", "geschickt", "sortiert", "geordnet", "datum", "absender", "mehr", "sehen", "anzeigen",
        "ausgeben", "geben", "gib", "mach", "mache", "erstelle", "erstellen", "tabelle", "soll", "sollen", "möchte", "moechte", "will", "würde",
        "wuerde", "gerade", "jetzt", "heute", "irgendwelche", "sie", "er", "stehen", "steht", "liegen", "liegt", "sein", "hat", "hatte", "wurde",
        "wurden", "worden", "offen", "offene", "offenen", "bezahlt", "unbezahlt", "fällig", "faellig", "dabei", "dort", "da", "dann", "so",
        "pro", "je", "ganze", "ganzen", "komplette", "kompletten", "vollständige", "vollstaendige", "vollständig", "vollstaendig",
        "durchsuchen", "durchsuche", "durchsuch", "durchforsten", "durchsehen", "drin", "drinnen", "darin", "etwas", "irgendwas", "irgendetwas",
        "ob", "schau", "schaue", "schauen", "nachschauen", "nachsehen", "prüfe", "pruefe", "prüfen", "pruefen", "sichte", "sichten", "themen",
        "bezüglich", "bezueglich", "betreffend", "betrifft", "geht", "gehen", "erwähnt", "erwaehnt", "vorkommt", "vorkommen", "kommt", "wegen"}
MAX_ROWS = 300
FIELDS = ("coalesce(d.titel, '') || ' ' || coalesce(d.absender, '') || ' ' || coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, '') || ' ' || coalesce(d.kurzfassung, '') "
          "|| ' ' || coalesce(d.schlagworte::text, '')")
# Die Sparte zaehlt nur, wo sie das Schreiben benennt (Titel, Absender, Art). In der Kurzfassung steht "Rentenversicherung"
# auch in jedem Steuerbescheid, der die Beitraege erwaehnt: Das ergab auf dem echten Bestand 79 statt rund 20 Treffer.
HEAD = "coalesce(d.titel, '') || ' ' || coalesce(d.absender, '') || ' ' || coalesce(d.dokumenttyp, '') || ' ' || coalesce(d.art_frei, '')"
BODY = "EXISTS (SELECT 1 FROM abschnitt s WHERE s.paperless_id = d.paperless_id AND s.nr > 0 AND s.text ILIKE %s)"
SPOTS = 20   # so viele Briefe, die es nur im Text nennen, bekommen ihre Fundstelle
LINKED = ("EXISTS (SELECT 1 FROM vertrag_beobachtung b JOIN vertrag v ON v.id = b.vertrag_id "
          "WHERE b.art = 'dokument' AND b.ref = d.paperless_id AND v.sparte = %s)")
ROWS = """
SELECT d.paperless_id, d.titel, coalesce(d.absender, ''), d.datum, coalesce(d.kategorie, 'Sonstiges'), coalesce(d.dokumenttyp, ''),
       (SELECT b.vertrag_id FROM vertrag_beobachtung b WHERE b.art = 'dokument' AND b.ref = d.paperless_id AND b.vertrag_id IS NOT NULL LIMIT 1)
FROM dokument d WHERE {where}
ORDER BY d.datum DESC NULLS LAST, d.paperless_id DESC LIMIT %s
"""


MAIL_HEAD = "coalesce(e.titel, '') || ' ' || coalesce(e.absender, '')"
MAIL_LINKED = ("EXISTS (SELECT 1 FROM vertrag_beobachtung b JOIN vertrag v ON v.id = b.vertrag_id "
               "WHERE b.art = 'eintrag' AND b.ref = e.id AND v.sparte = %s)")
MAIL_ROWS = """
SELECT e.id, e.titel, coalesce(e.absender, ''), e.empfangen::date,
       (SELECT b.vertrag_id FROM vertrag_beobachtung b WHERE b.art = 'eintrag' AND b.ref = e.id AND b.vertrag_id IS NOT NULL LIMIT 1)
FROM eintrag e WHERE e.art = 'mail' AND coalesce(e.meta->>'massenmail', 'nein') <> 'ja' AND {where}
ORDER BY e.empfangen DESC NULLS LAST, e.id DESC LIMIT %s
"""
FOLLOW_UP = re.compile(r"^(und|auch|nur|davon|dasselbe|dieselben|nochmal|jetzt|aus|von|vom|für|fuer|im|in)\b", re.IGNORECASE)


def detect_follow_up(question: str, previous: str, today: date, categories: list[str] | None = None) -> dict[str, Any] | None:
    """Eine kurze Nachfrage zu einer Listenfrage ("und aus 2024?", "nur von der Allianz"): Das Thema kommt aus der
    Frage davor, was die Nachfrage nennt (Jahr, Absender), geht vor. None: keine Nachfrage dieser Art."""
    text = " ".join((question or "").split())
    if not text or len(text) > 80 or not previous or not (FOLLOW_UP.search(text) or YEAR.fullmatch(text.strip(" ?.!"))):
        return None
    if detect(previous, today, categories) is None:
        return None
    return detect(f"{text} {previous}", today, categories)   # die Nachfrage steht vorn: Ihr Jahr wird zuerst gefunden


def _stem(word: str) -> str:
    """Grob auf die Grundform: "rechnungen" -> "rechnung", "bescheide" -> "bescheid". Fuer die Suche als Wortteil."""
    for ending in ("en", "es", "er", "n", "e", "s"):
        if len(word) > len(ending) + 4 and word.endswith(ending):
            return word[:-len(ending)]
    return word


def detect(question: str, today: date, categories: list[str] | None = None) -> dict[str, Any] | None:
    """Erkennt eine Listenfrage ueber Schreiben und liefert, wonach zu suchen ist; sonst None.

    Es braucht ein Wort, das nach einer Liste fragt ("alle", "welche", "liste", "zeig"), und ein Thema, das
    der Index kennt: eine Kategorie ("Steuer"), eine Vertragssparte ("Rentenversicherung", "Strom"), eine Art
    Schreiben ("Rechnungen", "Bescheide"), oder freie Woerter zusammen mit "Schreiben", "Briefe", "Unterlagen".
    Ohne beides bleibt es ein normales Gespraech."""
    text = " ".join((question or "").split())
    if not text or len(text) > 300 or not ASKS_LIST.search(text):
        return None
    lowered = text.lower()
    year = YEAR.search(text)
    if year:
        wanted = int(year.group(1))
    elif re.search(r"\b(letztes|letzten|voriges|vorigen|vergangenes|vergangenen) jahr", lowered):
        wanted = today.year - 1
    elif re.search(r"\b(dieses|diesem|laufenden?) jahr|\bheuer\b", lowered):
        wanted = today.year
    else:
        wanted = None
    names = {name.lower(): name for name in (categories if categories is not None else kategorien.all_names())}
    category, branch, words, kinds = None, "", [], False
    for word in dict.fromkeys(re.findall(r"[a-zäöüß][a-zäöüß\-]{2,}", lowered)):
        if word in STOP:
            continue
        stem = _stem(word)
        hit = names.get(word) or names.get(stem)
        if hit and not category:
            category = hit
            continue
        # "steuerbescheide": Kategorie und Art in einem Wort. Die Kategorie grenzt ein, die Art bleibt Suchwort.
        front = next((name for name in names if len(name) > 3 and stem.startswith(name) and DOC_KIND.search(stem[len(name):])), None)
        if front and not category:
            category, kinds = names[front], True
            rest = stem[len(front):]
            words.append(rest[1:] if rest.startswith("s") and DOC_KIND.match(rest[1:]) else rest)   # Fugen-s: "versicherungs-schein"
            continue
        kinds = kinds or bool(DOC_KIND.search(stem))
        kind = next((key for key, pattern in vertragsabgleich.SPARTEN if re.search(pattern, word)), "")
        if kind and not branch:
            branch = kind
            continue
        words.append(stem)
    words = words[:4]
    if not (category or branch or ((kinds or DOC_NOUN.search(text)) and (words or wanted))):
        return None
    return {"jahr": wanted, "kategorie": category, "sparte": branch, "worte": words}


def label(found: dict[str, Any]) -> str:
    """Wonach gesucht wurde, in Worten."""
    topic = vertragsabgleich.SPARTE_NAMES.get(found.get("sparte") or "", "") or found.get("kategorie") or ""
    if found.get("sparte") and found.get("kategorie"):
        topic = f"{found['kategorie']}, {topic}"
    return " ".join(part for part in (topic, " ".join(found.get("worte") or [])) if part) or "alle Schreiben"


def _mails(conn: psycopg.Connection, found: dict[str, Any], joiner: str) -> list[tuple]:
    """Mails zum Thema: Betreff oder Absender nennen Sparte oder Suchwoerter, oder die Mail haengt an einem Vertrag der Sparte."""
    branch, words = found.get("sparte") or "", found.get("worte") or []
    if not branch and not words:
        return []   # eine Kategorie allein: Mails haben keine
    where, params = [], []
    if branch:
        where.append(f"({MAIL_HEAD} ~* %s OR {MAIL_LINKED})")
        params += [dict(vertragsabgleich.SPARTEN)[branch].replace(r"\b", r"\y"), branch]
    if found.get("jahr"):
        where.append("e.empfangen >= %s AND e.empfangen < %s")
        params += [date(found["jahr"], 1, 1), date(found["jahr"] + 1, 1, 1)]
    if words:
        where.append("(" + joiner.join(f"{MAIL_HEAD} ILIKE %s" for _ in words) + ")")
        params += [f"%{word}%" for word in words]
    return conn.execute(MAIL_ROWS.format(where=" AND ".join(where)), [*params, MAX_ROWS + 1]).fetchall()


def _spot(conn: psycopg.Connection, doc_id: int, words: list[str], head: str) -> str:
    """Die Stelle im Brieftext, an der das Gesuchte steht: um das Wort, das nicht schon im Titel oder Absender steht."""
    head = head.lower()
    word = next((w for w in sorted(words, key=len, reverse=True) if w.lower() not in head), words[0])
    row = conn.execute("SELECT text FROM abschnitt WHERE paperless_id = %s AND nr > 0 AND text ILIKE %s ORDER BY nr LIMIT 1",
                       (doc_id, f"%{word}%")).fetchone()
    if not row:
        return ""
    text = " ".join(str(row[0]).split())
    at = text.lower().find(word.lower())
    start, end = max(0, at - 110), min(len(text), at + len(word) + 130)
    if start:
        start = text.find(" ", start) + 1 or start
    cut = text.rfind(" ", start, end) if end < len(text) else end
    return ("… " if start else "") + text[start:cut if cut > at else end].strip() + (" …" if end < len(text) else "")


def compute(conn: psycopg.Connection, found: dict[str, Any], locked: frozenset[str] | set[str] = frozenset(),
            mails: bool = True, full_text: bool = True) -> dict[str, Any]:
    """Alle passenden Schreiben, neueste zuerst, und dieselben nach Absender gebuendelt. Ein Brief zaehlt zum
    Thema, wenn seine Kategorie passt, wenn Titel, Absender oder Art die Sparte nennen, oder wenn er zu einem
    Vertrag dieser Sparte gehoert; eine Mail, wenn Betreff oder Absender passen oder sie an einem solchen Vertrag
    haengt. locked: Kategorien, die nicht herausgegeben werden; mails=False laesst Mails weg (Online-Modelle).
    full_text: Suchwoerter auch im ganzen Brieftext suchen (nicht fuer Online-Modelle); solche Briefe tragen im_text
    und die Fundstelle."""
    where, params = [], []
    topic = []
    if found.get("kategorie"):
        topic.append("d.kategorie = %s")
        params.append(found["kategorie"])
    branch = found.get("sparte") or ""
    if branch:
        pattern = dict(vertragsabgleich.SPARTEN)[branch].replace(r"\b", r"\y")   # Wortgrenze heisst bei Postgres \y
        topic += [f"{HEAD} ~* %s", LINKED, "lower(coalesce(d.kategorie, '')) = %s"]
        params += [pattern, branch, branch]
    if topic:
        where.append("(" + " OR ".join(topic) + ")")
    if found.get("jahr"):
        where.append("d.datum >= %s AND d.datum < %s")
        params += [date(found["jahr"], 1, 1), date(found["jahr"] + 1, 1, 1)]
    words = found.get("worte") or []

    def letters(joiner: str, body: bool = False) -> list[tuple]:
        each = f"({FIELDS} ILIKE %s OR {BODY})" if body else f"{FIELDS} ILIKE %s"
        match = ["(" + joiner.join(each for _ in words) + ")"] if words else []
        return conn.execute(ROWS.format(where=" AND ".join(where + match) or "true"),
                            [*params, *(f"%{word}%" for word in words for _ in range(2 if body else 1)), MAX_ROWS + 1]).fetchall()
    rows, strict = letters(" AND "), True
    mail_rows = _mails(conn, found, " AND ") if mails else []
    # Was nur im Text steht (die "Kinderzulage" im dritten Absatz eines WWK-Schreibens), steht nicht in Titel oder Kurzfassung.
    # Diese Briefe kommen getrennt dazu, mit der Stelle, an der es steht.
    known = {row[0] for row in rows}
    textual = [row for row in letters(" AND ", body=True) if row[0] not in known] if words and full_text else []
    if not rows and not mail_rows and not textual and len(words) > 1:
        rows, strict = letters(" OR "), False
        mail_rows = _mails(conn, found, " OR ") if mails else []
    rows = [row for row in rows if row[4] not in locked]
    textual = [row for row in textual if row[4] not in locked]
    items = [{"quelle": "brief", "dokument_id": doc_id, "eintrag_id": None, "adresse": f"brief:{doc_id}", "titel": title, "absender": sender,
              "datum": day.isoformat() if day else None, "kategorie": category, "art": kind, "vertrag_id": contract}
             for doc_id, title, sender, day, category, kind, contract in rows]
    for n, (doc_id, title, sender, day, category, kind, contract) in enumerate(textual):
        items.append({"quelle": "brief", "dokument_id": doc_id, "eintrag_id": None, "adresse": f"brief:{doc_id}", "titel": title, "absender": sender,
                      "datum": day.isoformat() if day else None, "kategorie": category, "art": kind, "vertrag_id": contract, "im_text": True,
                      "fundstelle": _spot(conn, doc_id, words, f"{title} {sender}") if n < SPOTS else ""})
    items += [{"quelle": "mail", "dokument_id": None, "eintrag_id": entry_id, "adresse": f"mail:{entry_id}", "titel": title, "absender": sender,
               "datum": day.isoformat() if day else None, "kategorie": "", "art": "E-Mail", "vertrag_id": contract}
              for entry_id, title, sender, day, contract in mail_rows]
    items.sort(key=lambda item: item["datum"] or "", reverse=True)
    more = len(items) > MAX_ROWS
    items = items[:MAX_ROWS]
    senders: dict[str, dict[str, Any]] = {}
    for item in items:
        group = senders.setdefault(item["absender"] or "ohne Absender", {"name": item["absender"] or "ohne Absender", "anzahl": 0, "von": None,
                                                                         "bis": None, "beispiel": item["titel"], "vertraege": []})
        group["anzahl"] += 1
        if item["datum"]:
            group["von"] = min(group["von"] or item["datum"], item["datum"])
            group["bis"] = max(group["bis"] or item["datum"], item["datum"])
        if item["vertrag_id"] and item["vertrag_id"] not in group["vertraege"]:
            group["vertraege"].append(item["vertrag_id"])
    letters = sum(1 for item in items if item["quelle"] == "brief")
    return {"jahr": found.get("jahr"), "thema": label(found), "sparte": branch, "alle_worte": strict, "anzahl": len(items),
            "im_text": sum(1 for item in items if item.get("im_text")),
            "briefe": letters, "mails": len(items) - letters, "mit_mails": mails, "mehr": more, "posten": items,
            "absender": sorted(senders.values(), key=lambda group: (-group["anzahl"], group["name"].lower()))}


def _count(result: dict[str, Any]) -> str:
    """ "64 Schreiben (60 Briefe, 4 Mails)" """
    total = f"mehr als {result['anzahl']}" if result["mehr"] else str(result["anzahl"])
    if not result.get("mails"):
        return f"{total} Briefe" if result["anzahl"] != 1 or result["mehr"] else "1 Brief"
    return f"{total} Schreiben ({result['briefe']} Briefe, {result['mails']} Mails)"


def block(result: dict[str, Any], senders: int = 12, newest: int = 5, shown: bool = True) -> str:
    """Das Ergebnis als Text fuer das Sprachmodell: die Zahl, die Absender, die Stellen im Text und die neuesten
    Schreiben. Die einzelnen Schreiben zaehlt es nicht auf; die stehen als Liste unter der Antwort (shown=False:
    nicht, z. B. im Gespraech an einer Karte; dann nennt das Modell die wichtigsten selbst)."""
    span = f" aus dem Jahr {result['jahr']}" if result["jahr"] else ""
    if not result["anzahl"]:
        return (f"LISTE DER APP: Zu „{result['thema']}“{span} liegt kein Schreiben in der Ablage. Sag das dem Nutzer; "
                "erfinde keine Schreiben.")
    count = _count(result)
    linked = bool(result["sparte"]) or any(group["vertraege"] for group in result["absender"])
    seen = ("und der Nutzer sieht die ganze Liste unter deiner Antwort" if shown
            else "der Nutzer sieht sie aber nicht; nenne die passenden mit Adresse (brief:N), Absender und Datum")
    lines = [f"LISTE DER APP: {count} zu „{result['thema']}“{span} liegen in der Ablage. Die App hat sie vollstaendig "
             f"herausgesucht, auch im ganzen Brieftext (nicht nur Ausschnitte), {seen}. Deine Antwort MUSS "
             f"den Satz enthalten, dass dazu {count} von {len(result['absender'])} Absendern in der Ablage liegen, und die "
             "wichtigsten Absender nennen; zaehle nicht jedes Schreiben einzeln auf."
             + (" Nenne ausdruecklich die Absender, zu denen kein Vertrag erfasst ist: Dort koennte ein Vertrag fehlen." if linked else "")
             + " Nach Absender:"]
    for group in result["absender"][:senders]:
        years = "" if not group["von"] else f", {group['von'][:4]}" if group["von"][:4] == group["bis"][:4] else f", {group['von'][:4]} bis {group['bis'][:4]}"
        contract = ""
        if linked:
            contract = ("; gehoert zu " + ", ".join(f"vertrag:{ref}" for ref in group["vertraege"][:3])) if group["vertraege"] else "; dazu ist kein Vertrag erfasst"
        lines.append(f"- {group['name'][:50]}: {group['anzahl']}{years}, z. B. „{group['beispiel'][:45]}“{contract}")
    if len(result["absender"]) > senders:
        lines.append(f"- und {len(result['absender']) - senders} weitere Absender")
    spots = [item for item in result["posten"] if item.get("fundstelle")]
    if spots:
        lines.append(f"{result.get('im_text', len(spots))} davon nennen es nur im Text, nicht im Titel. Die Stellen:")
        lines += [f"- {item['adresse']} | {item['datum'] or 'ohne Datum'} | {item['absender'][:40]}: „{item['fundstelle'][:230]}“" for item in spots[:6]]
    lines.append("Die neuesten:")
    for item in result["posten"][:newest]:
        lines.append(f"- {item['adresse']} | {item['datum'] or 'ohne Datum'} | {item['absender'][:40]} | {item['titel'][:60]}")
    return "\n".join(lines)[:2950]   # auftrag.chat nimmt hoechstens 3000 Zeichen
