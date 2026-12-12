"""Steuerunterlagen je Jahr: was vorgemerkt ist, auf einer Seite, und als Ordner zum Mitnehmen.

Zu einem Steuerjahr gehoert jedes Schreiben mit dem Schlagwort "Steuer <Jahr>", egal ob Brief
oder Mail und egal, wie es dorthin kam (Karte, von Hand, ueber den Chat). Dieses Modul rechnet
nichts aus dem Schreiben heraus, was dort nicht steht: Die Belegart ist eine Einordnung nach
Stichworten, die du aendern kannst, und der Betrag stammt aus dem Steckbrief oder von dir.
"""

from __future__ import annotations

import csv
import io
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

from . import anhaenge, schlagworte
from . import tabellen

SCHEMA = """
CREATE TABLE IF NOT EXISTS steuer_beleg (
    aufgabe_id  integer PRIMARY KEY REFERENCES aufgabe ON DELETE CASCADE,
    art         text NOT NULL DEFAULT '',
    erledigt    boolean NOT NULL DEFAULT false,
    betrag_eur  numeric(12, 2),
    notiz       text NOT NULL DEFAULT ''
);
"""
TAG = re.compile(r"^Steuer (\d{4})$")
OTHER = "Sonstiges"
# Belegart nach Stichworten in Titel, Dokumenttyp, Absender und Hinweis. Die erste passende gilt.
KINDS: tuple[tuple[str, str], ...] = (
    ("Spende", r"spende|zuwendungsbest|mitgliedsbeitrag.*(verein|partei)|förderverein|foerderverein"),
    ("Finanzamt", r"finanzamt|steuerbescheid|einkommensteuer|vorauszahlung|elster|steuernummer"),
    ("Lohn und Arbeit", r"lohnsteuer|gehaltsabrechnung|entgeltabrechnung|verdienstabrechnung|arbeitgeber|fortbildung|weiterbildung|"
                        r"arbeitsmittel|fachliteratur|fachbuch|seminar|dienstreise|reisekosten|gewerkschaft|berufsverband"),
    ("Kapital und Bank", r"(?<!lohn)steuerbescheinigung|kapitalertr|zinsbescheinigung|zinsen|depot|freistellungsauftrag|erträgnis|ertraegnis|dividende"),
    ("Versicherung", r"versicherung|beitragsbescheinigung|haftpflicht|krankenkasse|rentenversicherung|riester|rürup|ruerup|altersvorsorge"),
    ("Gesundheit", r"arzt|praxis|apotheke|rezept|krankenhaus|klinik|physiotherapie|brille|optiker|heilpraktiker|zuzahlung|hörgerät|hoergeraet"),
    ("Kinder", r"kinderbetreuung|kindertages|kita|kindergarten|schulgeld|hort|tagesmutter|kindergeld"),
    ("Handwerker und Haushalt", r"handwerker|haushaltsnah|schornsteinfeger|kaminkehrer|hausmeister|gartenpflege|gebäudereinigung|"
                                r"gebaeudereinigung|nebenkostenabrechnung|betriebskostenabrechnung|montage|schreinerei|installateur|"
                                r"elektriker|maler|\bwartung|swartung|reparatur|sanitär|sanitaer|dachdecker"),
)
KIND_NAMES = [name for name, _ in KINDS] + [OTHER]
_KINDS = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in KINDS]


@tabellen.once("steuer_beleg", "steuer_einmalig")
def ensure_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)
    conn.execute("CREATE TABLE IF NOT EXISTS steuer_einmalig (schritt text PRIMARY KEY, am timestamptz NOT NULL DEFAULT now())")
    backfill(conn)
    conn.commit()


def backfill(conn: psycopg.Connection) -> int:
    """Einmalig: Was du vor der Steuerseite ueber eine Karte vorgemerkt hast, traegt nur den Vermerk
    in der Notiz und noch kein Schlagwort "Steuer <Jahr>"; ohne das faende die Seite es nicht.
    Laeuft genau einmal: Was du spaeter bewusst aus einem Steuerjahr nimmst, kommt nicht zurueck."""
    first = conn.execute("INSERT INTO steuer_einmalig (schritt) VALUES ('schlagwort_nachtragen') "
                         "ON CONFLICT DO NOTHING RETURNING 1").fetchone()
    if not first:
        return 0
    return conn.execute(
        "UPDATE aufgabe a SET schlagworte = array_append(a.schlagworte, 'Steuer ' || m.jahr) "
        "FROM (SELECT id, (regexp_match(notiz, 'Vorgemerkt fuer Steuererklaerung ([0-9]{4})'))[1] AS jahr FROM aufgabe "
        "      WHERE status IN ('erledigt', 'angenommen', 'abgelegt') AND notiz ~ 'Vorgemerkt fuer Steuererklaerung [0-9]{4}') m "
        "WHERE a.id = m.id AND NOT (('Steuer ' || m.jahr) = ANY(a.schlagworte))").rowcount


def tag(year: int) -> str:
    return f"Steuer {int(year)}"


def classify(*texts: str | None) -> str:
    """Belegart nach Stichworten; nichts erkannt: Sonstiges."""
    text = " ".join(part for part in texts if part)
    return next((name for name, pattern in _KINDS if pattern.search(text)), OTHER)


def years(conn: psycopg.Connection, today_year: int) -> list[int]:
    """Jahre, fuer die etwas vorgemerkt ist, neueste zuerst; das laufende und das letzte Jahr immer."""
    found = {int(row[0][-4:]) for row in conn.execute(
        "SELECT DISTINCT t FROM aufgabe, unnest(schlagworte) AS t WHERE t ~ '^Steuer [0-9]{4}$'")}
    return sorted(found | {today_year, today_year - 1}, reverse=True)


RECEIPTS = """
SELECT a.id, a.paperless_id, a.eintrag_id, coalesce(d.titel, e.titel, a.titel), coalesce(d.absender, e.absender, ''),
       coalesce(d.datum, e.empfangen::date), d.betrag_eur, coalesce(d.dokumenttyp, ''), coalesce(d.kategorie, ''),
       coalesce(d.kurzfassung, left(e.text, 400), ''), coalesce(a.empfehlung->'vormerken'->>'hinweis', ''),
       coalesce(s.art, ''), coalesce(s.erledigt, false), s.betrag_eur, coalesce(s.notiz, ''),
       (SELECT count(*) FROM eintrag_anhang x WHERE x.eintrag_id = a.eintrag_id), a.status
FROM aufgabe a LEFT JOIN dokument d ON d.paperless_id = a.paperless_id
     LEFT JOIN eintrag e ON e.id = a.eintrag_id LEFT JOIN steuer_beleg s ON s.aufgabe_id = a.id
WHERE %s = ANY(a.schlagworte) ORDER BY 6 DESC NULLS LAST, a.id DESC
"""


def receipts(conn: psycopg.Connection, year: int) -> list[dict[str, Any]]:
    """Alles, was fuer dieses Steuerjahr vorgemerkt ist, neueste zuerst."""
    out = []
    for (task_id, doc_id, entry_id, title, sender, day, amount, doc_type, category, summary, hint, kind, done,
         own_amount, note, files, status) in conn.execute(RECEIPTS, (tag(year),)).fetchall():
        value = own_amount if own_amount is not None else amount
        out.append({"id": task_id, "dokument_id": doc_id, "eintrag_id": entry_id, "titel": title, "absender": sender,
                    "datum": day.isoformat() if day else None, "betrag_eur": float(value) if value is not None else None,
                    "betrag_von_dir": own_amount is not None, "quelle": "mail" if entry_id else "brief" if doc_id else "eigen",
                    "kategorie": category, "kurzfassung": summary, "hinweis": hint,
                    "art": kind or classify(title, doc_type, sender, hint), "art_von_dir": bool(kind),
                    "erledigt": done, "notiz": note, "anhaenge": files, "status": status})
    return out


def summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Zahlen fuer den Kopf der Seite: wie viele, wie viele erledigt, Summen je Belegart."""
    kinds: dict[str, dict[str, Any]] = {}
    for item in items:
        entry = kinds.setdefault(item["art"], {"art": item["art"], "anzahl": 0, "summe_eur": 0.0, "ohne_betrag": 0})
        entry["anzahl"] += 1
        if item["betrag_eur"] is None:
            entry["ohne_betrag"] += 1
        else:
            entry["summe_eur"] = round(entry["summe_eur"] + item["betrag_eur"], 2)
    order = {name: index for index, name in enumerate(KIND_NAMES)}
    return {"anzahl": len(items), "erledigt": sum(item["erledigt"] for item in items),
            "arten": sorted(kinds.values(), key=lambda entry: order.get(entry["art"], 99))}


def update(conn: psycopg.Connection, task_id: int, *, kind: str | None = None, done: bool | None = None,
           amount: float | None = None, clear_amount: bool = False, note: str | None = None) -> None:
    """Haelt fest, was du zu einem Beleg sagst. Nur genannte Angaben aendern sich."""
    if not conn.execute("SELECT 1 FROM aufgabe WHERE id = %s", (task_id,)).fetchone():
        raise LookupError(f"Beleg {task_id} nicht gefunden")
    if kind is not None and kind not in KIND_NAMES and kind != "":
        raise ValueError("Diese Belegart gibt es nicht.")
    if amount is not None and not 0 <= amount < 10_000_000:
        raise ValueError("Der Betrag muss zwischen 0 und 10 Millionen Euro liegen.")
    conn.execute("INSERT INTO steuer_beleg (aufgabe_id) VALUES (%s) ON CONFLICT DO NOTHING", (task_id,))
    for column, value, wanted in (("art", kind, kind is not None), ("erledigt", done, done is not None),
                                  ("betrag_eur", amount, amount is not None or clear_amount),
                                  ("notiz", (note or "")[:500], note is not None)):
        if wanted:
            conn.execute(f"UPDATE steuer_beleg SET {column} = %s WHERE aufgabe_id = %s", (value, task_id))
    conn.commit()


def remove(conn: psycopg.Connection, task_id: int, year: int) -> None:
    """Nimmt ein Schreiben aus dem Steuerjahr. Es bleibt im Archiv."""
    schlagworte.change_tags(conn, [task_id], remove=[tag(year)])
    conn.commit()


def add(conn: psycopg.Connection, task_id: int, year: int) -> None:
    schlagworte.change_tags(conn, [task_id], add=[tag(year)])
    conn.commit()


def sources(conn: psycopg.Connection, year: int) -> set[tuple[str, int]]:
    """Welche Briefe und Mails zum Steuerjahr gehoeren, als (Art, Kennung) wie in der Archivsuche.
    PDF-Anhaenge einer vorgemerkten Mail, die in Paperless liegen, zaehlen dazu."""
    found: set[tuple[str, int]] = set()
    entry_ids = []
    for doc_id, entry_id in conn.execute("SELECT paperless_id, eintrag_id FROM aufgabe WHERE %s = ANY(schlagworte)", (tag(year),)):
        if doc_id:
            found.add(("brief", doc_id))
        if entry_id:
            found.add(("mail", entry_id))
            entry_ids.append(entry_id)
    for entry_id in entry_ids:
        found.update(("brief", item["paperless_id"]) for item in anhaenge.of_entry(conn, entry_id) if item["paperless_id"])
    return found


def context(items: list[dict[str, Any]], year: int, limit: int = 60) -> str:
    """Die Belegliste als Text fuer das Gespraech."""
    if not items:
        return f"STEUERUNTERLAGEN {year}: Es ist noch nichts vorgemerkt."
    lines = [f"STEUERUNTERLAGEN {year} ({len(items)} vorgemerkt). Die Frage bezieht sich nur auf diese Unterlagen. "
             "Je Zeile: Datum | Absender | Titel | Belegart | Betrag | Stand"]
    for item in items[:limit]:
        amount = f"{item['betrag_eur']:.2f} EUR".replace(".", ",") if item["betrag_eur"] is not None else "Betrag unbekannt"
        lines.append(" | ".join((item["datum"] or "ohne Datum", item["absender"] or "unbekannt", item["titel"], item["art"], amount,
                                 "eingetragen" if item["erledigt"] else "offen")) + (f" | Hinweis: {item['hinweis']}" if item["hinweis"] else ""))
    if len(items) > limit:
        lines.append(f"(und {len(items) - limit} weitere)")
    return "\n".join(lines)


# ---- Export in einen Ordner ---------------------------------------------------------------------

BAD = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')


def export_root() -> Path:
    """Der Ordner in der App, hinter dem dein Export-Ordner liegt (in docker-compose eingebunden)."""
    return Path(os.environ.get("BM_EXPORT_PATH", "/export"))


def export_ready() -> bool:
    root = export_root()
    return root.is_dir() and os.access(root, os.W_OK)


def shown_folder(year: int) -> str:
    """Der Ordner, wie er auf deinem Rechner heisst (aus der .env), sonst der Name allein."""
    host = os.environ.get("BM_EXPORT_HOST", "").strip().rstrip("/\\")
    sep = "\\" if "\\" in host and "/" not in host else "/"   # so, wie der Pfad in der .env geschrieben ist
    return f"{host}{sep}{tag(year)}" if host else tag(year)


def file_stem(text: str, limit: int = 90) -> str:
    """Ein Dateiname, den Windows, macOS und Linux annehmen."""
    name = re.sub(r"\s+", " ", BAD.sub(" ", text or "")).strip(" .")[:limit].strip(" .")
    return name or "Beleg"


def plan(conn: psycopg.Connection, year: int) -> list[dict[str, Any]]:
    """Was der Export schreibt: je Datei Ordner (Belegart), Name und woher der Inhalt kommt. Die
    Reihenfolge und die Namen sind stabil, damit ein zweiter Export dieselben Dateien ueberschreibt."""
    files: list[dict[str, Any]] = []
    used: set[str] = set()

    def unique(folder: str, stem: str, suffix: str) -> str:
        name, n = f"{stem}{suffix}", 1
        while f"{folder}/{name}".lower() in used:
            n += 1
            name = f"{stem} ({n}){suffix}"
        used.add(f"{folder}/{name}".lower())
        return name

    for item in sorted(receipts(conn, year), key=lambda entry: (entry["datum"] or "", entry["id"])):
        folder = file_stem(item["art"], 40)
        stem = file_stem(f"{item['datum'] or 'ohne Datum'} {item['absender'][:40]} - {item['titel']}")
        if item["dokument_id"]:
            files.append({"beleg": item["id"], "ordner": folder, "name": unique(folder, stem, ".pdf"),
                          "quelle": "paperless", "ref": item["dokument_id"]})
        elif item["eintrag_id"]:
            files.append({"beleg": item["id"], "ordner": folder, "name": unique(folder, stem, ".txt"),
                          "quelle": "mail", "ref": item["eintrag_id"]})
            for attachment in anhaenge.of_entry(conn, item["eintrag_id"]):
                base, dot, suffix = attachment["name"].rpartition(".")
                suffix = f".{suffix.lower()}" if dot and suffix.isalnum() and len(suffix) <= 5 else ""
                files.append({"beleg": item["id"], "ordner": folder, "quelle": "anhang", "ref": attachment["id"],
                              "name": unique(folder, file_stem(f"{stem[:60]} - Anhang {base if dot else attachment['name']}"), suffix)})
    return files


def mail_text(conn: psycopg.Connection, entry_id: int) -> bytes:
    row = conn.execute("SELECT titel, absender, absender_adresse, empfangen, text, meta->>'konto' FROM eintrag WHERE id = %s",
                       (entry_id,)).fetchone()
    if not row:
        raise LookupError("Die E-Mail gibt es nicht mehr.")
    title, sender, address, received, text, account = row
    head = [f"Betreff: {title}", f"Von: {sender} <{address}>" if address else f"Von: {sender}"]
    if received:
        head.append(f"Empfangen: {received:%d.%m.%Y %H:%M}")
    if account:
        head.append(f"Postfach: {account}")
    return ("\r\n".join(head) + "\r\n\r\n" + (text or "").replace("\r\n", "\n").replace("\n", "\r\n")).encode("utf-8-sig")


def content(conn: psycopg.Connection, file: dict[str, Any], download: Callable[[int], bytes]) -> bytes:
    """Der Inhalt einer Datei aus dem Plan. `download` holt ein Dokument aus Paperless."""
    if file["quelle"] == "paperless":
        return download(file["ref"])
    if file["quelle"] == "mail":
        return mail_text(conn, file["ref"])
    item = anhaenge.get(conn, file["ref"])
    if not item:
        raise LookupError("Den Anhang gibt es nicht mehr.")
    return anhaenge.read(item["digest"])


def listing(items: list[dict[str, Any]], files: list[dict[str, Any]]) -> bytes:
    """Die Belegliste als CSV, so dass Excel sie mit Umlauten und Kommazahlen richtig oeffnet."""
    names: dict[int, list[str]] = {}
    for file in files:
        names.setdefault(file["beleg"], []).append(f"{file['ordner']}/{file['name']}")
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Datum", "Absender", "Titel", "Belegart", "Betrag EUR", "In der Erklärung eingetragen", "Hinweis", "Notiz", "Dateien"])
    for item in sorted(items, key=lambda entry: (entry["art"], entry["datum"] or "")):
        day = ".".join(reversed(item["datum"].split("-"))) if item["datum"] else ""
        amount = f"{item['betrag_eur']:.2f}".replace(".", ",") if item["betrag_eur"] is not None else ""
        writer.writerow([day, item["absender"], item["titel"], item["art"], amount, "ja" if item["erledigt"] else "nein",
                         item["hinweis"], item["notiz"], " | ".join(names.get(item["id"], []))])
    return out.getvalue().encode("utf-8-sig")


def write_export(conn: psycopg.Connection, year: int, download: Callable[[int], bytes], root: Path | None = None) -> dict[str, Any]:
    """Schreibt das Steuerjahr als Ordner: je Belegart ein Unterordner, dazu die Belegliste. Was sich
    nicht holen laesst, wird genannt und uebersprungen; vorhandene Dateien gleichen Namens werden
    ersetzt, sonst bleibt im Ordner alles, wie es ist."""
    base = (root or export_root()) / tag(year)
    files, failed, written = plan(conn, year), [], 0
    base.mkdir(parents=True, exist_ok=True)
    for file in files:
        try:
            data = content(conn, file, download)
        except Exception as exc:   # ein fehlendes Dokument darf den Rest nicht aufhalten
            conn.rollback()
            failed.append({"name": file["name"], "grund": str(getattr(exc, "detail", None) or exc)[:160]})
            continue
        folder = base / file["ordner"]
        folder.mkdir(exist_ok=True)
        (folder / file["name"]).write_bytes(data)
        written += 1
    (base / f"Belege {year}.csv").write_bytes(listing(receipts(conn, year), files))
    return {"dateien": written, "fehler": failed, "ordner": shown_folder(year)}
