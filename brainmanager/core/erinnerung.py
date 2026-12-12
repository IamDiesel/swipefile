"""Taegliche Erinnerung per Mail an dich selbst (Wunsch des Nutzers vom 10.12.2026).

Anlass: Der Eingang wurde nach dem ersten grossen Aufraeumen kaum noch angesehen (30 Entscheidungen am 1.12., seit dem 7.12.
keine). Einmal am Tag ab 8 Uhr, sobald BrainManager laeuft (der Heim-PC ist nachts aus), kommt eine kurze Mail: wie viele Karten
warten, wie viele Fristen in den naechsten sieben Tagen liegen und wann die naechste ist, was ueberfaellig und fuer heute
geplant ist. Nur Zahlen und Daten, keine Titel, Absender oder Inhalte von Schreiben: Die Mail geht ueber deinen Mailanbieter.

Sicherungen: Aus, bis du den Schalter setzt; braucht ausserdem die Freigabe "E-Mails aus BrainManager versenden" und ein
Konto, das senden kann. Empfaenger ist die Adresse, die du dafuer eintraegst. Die KI ist nicht beteiligt. Ist nichts offen,
kommt keine Mail.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable

import psycopg

from . import einstellungen, vertraege, zeit

SWITCH = "erinnerung.mail"
ACCOUNT = "erinnerung.konto"
TO = "erinnerung.an"
LAST = "erinnerung.zuletzt"   # an welchem Tag zuletzt gesendet (oder geprueft, ohne dass etwas offen war)
HOUR = 8
SOON_DAYS = 7


def settings() -> dict[str, Any]:
    return {"an": einstellungen.get(SWITCH, False), "konto": einstellungen.get_text(ACCOUNT, ""),
            "adresse": einstellungen.get_text(TO, ""), "zuletzt": einstellungen.get_text(LAST, ""), "uhrzeit": HOUR}


def now_local() -> datetime:
    return datetime.now(zeit.local_zone()).replace(tzinfo=None)


def due(now: datetime, last: str) -> bool:
    """Ab 8 Uhr einmal am Tag. War der Rechner um 8 aus, kommt sie, sobald er laeuft."""
    return now.hour >= HOUR and last != now.date().isoformat()


def summary(conn: psycopg.Connection, today: date) -> dict[str, Any]:
    """Nur Zahlen und Daten: wartende Karten, Fristen der naechsten sieben Tage (Karten und angenommene Aufgaben,
    Kuendigungsfristen laufender Vertraege), Ueberfaelliges und fuer heute Geplantes."""
    cards = conn.execute(
        "SELECT count(*) FROM aufgabe WHERE status = 'offen' AND id NOT IN "
        "(SELECT aufgabe_id FROM ki_auftrag WHERE status IN ('wartet', 'laeuft') AND art IN ('aendern', 'stapel') AND aufgabe_id IS NOT NULL)"
    ).fetchone()[0]
    soon = [row[0] for row in conn.execute(
        "SELECT faellig FROM aufgabe WHERE status IN ('offen', 'angenommen') AND faellig BETWEEN %s AND %s",
        (today, today + timedelta(days=SOON_DAYS))).fetchall()]
    soon += [date.fromisoformat(c["kuendigen_bis"]) for c in vertraege.list_contracts(conn, today)
             if c["status"] == "aktiv" and c["tage_bis_frist"] is not None and 0 <= c["tage_bis_frist"] <= SOON_DAYS]
    late, planned = conn.execute(
        "SELECT count(*) FILTER (WHERE coalesce(geplant, faellig) < %s), count(*) FILTER (WHERE coalesce(geplant, faellig) = %s) "
        "FROM aufgabe WHERE status = 'angenommen'", (today, today)).fetchone()
    return {"karten": cards, "fristen": len(soon), "naechste": min(soon) if soon else None, "ueberfaellig": late, "heute": planned}


def compose(found: dict[str, Any], today: date) -> tuple[str, str] | None:
    """Betreff und Text; None, wenn nichts offen ist."""
    if not (found["karten"] or found["fristen"] or found["ueberfaellig"] or found["heute"]):
        return None
    day = lambda d: f"{d.day}.{d.month}.{d.year}"
    head = [f"{found['karten']} {'Karte wartet' if found['karten'] == 1 else 'Karten warten'}"] if found["karten"] else []
    if found["naechste"]:
        head.append(f"nächste Frist {found['naechste'].day}.{found['naechste'].month}.")
    if found["ueberfaellig"]:
        head.append(f"{found['ueberfaellig']} überfällig")
    lines = ["Guten Morgen,", ""]
    cards = found["karten"]
    lines.append("im Eingang wartet keine Karte." if not cards else "im Eingang wartet 1 Karte auf deine Entscheidung." if cards == 1
                 else f"im Eingang warten {cards} Karten auf deine Entscheidung.")
    if found["fristen"]:
        rest = (found["naechste"] - today).days
        when = "heute" if rest == 0 else "morgen" if rest == 1 else f"in {rest} Tagen"
        lines.append(f"Fristen in den nächsten {SOON_DAYS} Tagen: {found['fristen']}, die nächste am {day(found['naechste'])} ({when}).")
    if found["ueberfaellig"]:
        lines.append(f"Überfällige Aufgaben: {found['ueberfaellig']}.")
    if found["heute"]:
        lines.append(f"Für heute geplant: {found['heute']}.")
    lines += ["", f"Diese Erinnerung schickt BrainManager einmal am Tag ab {HOUR} Uhr. Abschalten: Einstellungen, „Erinnerung per Mail“."]
    return "BrainManager: " + (", ".join(head) or "Aufgaben für heute"), "\n".join(lines)


def run(conn: psycopg.Connection, send: Callable[[str, str, str, str], Any], now: datetime | None = None,
        force: bool = False) -> str:
    """Sendet die Erinnerung, wenn sie faellig ist. force: die Probe aus den Einstellungen (sendet auch ohne Faelligkeit,
    aber nur mit gesetztem Schalter). Gibt zurueck, was geschah: aus, nicht_faellig, nichts_offen, gesendet."""
    now = now or now_local()
    if not einstellungen.get(SWITCH, False):
        return "aus"
    if not force and not due(now, einstellungen.get_text(LAST, "")):
        return "nicht_faellig"
    message = compose(summary(conn, now.date()), now.date())
    conn.commit()
    if message is None and not force:
        einstellungen.put(LAST, now.date().isoformat())
        return "nichts_offen"
    subject, text = message or ("BrainManager: Probe der Erinnerung", "Im Moment ist nichts offen. So sähe die Erinnerung aus, wenn etwas wartet.")
    send(einstellungen.get_text(ACCOUNT, ""), einstellungen.get_text(TO, ""), subject, text)
    if not force:
        einstellungen.put(LAST, now.date().isoformat())
    return "gesendet"
