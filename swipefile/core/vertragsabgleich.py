"""Abgleich: Aus vielen Schreiben zum selben Vertrag wird EIN Vertrag mit Verlauf.

Jedes Schreiben, das zu einem Vertrag gehoert, ergibt eine *Beobachtung*: Wer ist der Anbieter,
welche Vertragsnummer, was fuer ein Schreiben (Versicherungsschein, Beitragsanpassung,
Standmitteilung ...), welcher Beitrag, welches Guthaben. Die KI liest diese Angaben heraus; alles
Weitere hier ist feste Logik ohne KI und laesst sich beliebig oft wiederholen:

- die Geldbetraege des Schreibens heraussuchen (candidates); die KI *waehlt* nur noch aus, welcher
  davon der Beitrag und welcher der Vertragswert ist. Eine Zahl, die nicht im Schreiben steht, kann
  so gar nicht erst entstehen,
- pruefen, ob Nummer und genannter Betrag der Wahl zusammenpassen (choose) und ob der gewaehlte
  Betrag nicht offensichtlich ein Wert statt eines Beitrags ist,
- Beobachtungen demselben Vertrag zuordnen (gleiche Vertragsnummer; sonst gleicher Anbieter und
  gleiche Sparte),
- aus den Beobachtungen den aktuellen Stand und den Verlauf ableiten.

Angebote und Antraege allein ergeben keinen Vertrag; sie haengen sich nur an einen an, den es
durch ein anderes Schreiben schon gibt.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from datetime import date
from typing import Any
from . import datum

BELEGARTEN = ("vertrag", "nachtrag", "beitragsanpassung", "rechnung", "standmitteilung", "bestaetigung",
              "kuendigung", "antrag", "angebot", "sonstiges")
WEAK = ("antrag", "angebot")   # belegen keinen laufenden Vertrag
BELEG_NAMES = {"vertrag": "Vertrag oder Versicherungsschein", "nachtrag": "Nachtrag", "beitragsanpassung": "Beitragsanpassung",
               "rechnung": "Beitragsrechnung", "standmitteilung": "Standmitteilung", "bestaetigung": "Bestätigung",
               "kuendigung": "Kündigung", "antrag": "Antrag", "angebot": "Angebot oder Information", "sonstiges": "Schreiben"}
INTERVALS = {"monatlich": 1, "vierteljaehrlich": 3, "halbjaehrlich": 6, "jaehrlich": 12}

# Woran man am Titel erkennt, was fuer ein Schreiben es ist. Die Reihenfolge zaehlt.
TITLE_KINDS = (
    ("angebot", r"angebot|vorschlag|produktinformation|informationsblatt|bedingungen|merkblatt|verbraucherinformation|beratungsprotokoll"),
    ("antrag", r"antrag\b"),
    ("kuendigung", r"kündigung(?!sfrist)"),
    ("standmitteilung", r"standmitteilung|jährliche mitteilung|stand ihrer|altersvorsorgebericht|entwicklung des|wertmitteilung|depotauszug"),
    ("beitragsanpassung", r"beitragsanpassung|beitragserhöhung|beitragsänderung|änderung der beiträge|preisanpassung|preisänderung|"
                          r"erhöhung versicherungsschutz|dynamik|anpassung entgelte"),
    ("nachtrag", r"nachtrag|vertragsänderung|änderung des \w*vertrag"),
    ("rechnung", r"rechnung|beitragserinnerung"),
    ("vertrag", r"versicherungsschein|police|vertrag\b"),
    ("bestaetigung", r"bestätigung"),
)

# Sparte aus Name und Titel. Die Reihenfolge zaehlt ("Rentenversicherung mit Pflegeoption" ist Rente).
SPARTEN = (
    ("bu", r"berufsunf"),
    ("rente", r"rente|altersvorsorge|riester|rürup|lebensversicherung|kapitalversicherung"),
    ("kfz", r"kraftfahr|kfz\b|vollkasko|teilkasko"),   # vor Haftpflicht: "Kraftfahrt-Haftpflicht" ist Kfz
    ("haftpflicht", r"haftpflicht"),
    ("hausrat", r"hausrat"),
    ("rechtsschutz", r"rechtsschutz"),
    ("kranken", r"kranken"),
    ("pflege", r"pflege"),
    ("unfall", r"unfall"),
    ("energie", r"strom|\bgas\b|energie"),
    ("telefon", r"mobilfunk|telefon|internet|\bdsl\b"),
    ("miete", r"\bmiet|verwalter|hausverwaltung"),
    ("depot", r"depot|bauspar|sparplan"),
    ("mitgliedschaft", r"mitglied|verein|förder"),
)
SPARTE_NAMES = {"bu": "Berufsunfähigkeitsversicherung", "rente": "Rentenversicherung", "haftpflicht": "Haftpflichtversicherung",
                "hausrat": "Hausratversicherung", "rechtsschutz": "Rechtsschutzversicherung", "kfz": "Kfz-Versicherung",
                "kranken": "Krankenversicherung", "pflege": "Pflegeversicherung", "unfall": "Unfallversicherung",
                "energie": "Energievertrag", "telefon": "Telefon und Internet", "miete": "Miete und Verwaltung",
                "depot": "Depot oder Sparvertrag", "mitgliedschaft": "Mitgliedschaft"}
INSURANCE = ("bu", "rente", "haftpflicht", "hausrat", "rechtsschutz", "kfz", "kranken", "pflege", "unfall")
SAVINGS = ("rente", "depot")   # nur hier gibt es ein Guthaben

PROVIDER_STOP = frozenset("""versicherung versicherungen lebensversicherung krankenversicherungsverein krankenversicherung
    rechtsschutz allgemeine deutsche deutscher ag a g vvag ev e v gmbh se kg co und der die des im verein kreisverband
    finanzdienstleistungen vorsorge versichern bausparen energie bank stadt""".split())
GENERIC_NAME = re.compile(r"^(versicherung|versicherungsschein|vertrag|vertragsunterlagen|mitgliedschaft|beitrag|rechnung|"
                          r"schreiben|unterlagen|information|dokument)?$", re.IGNORECASE)
NAME_PREFIX = re.compile(r"^(antrag( auf( abschluss)?)?|versicherungsschein|beitragsrechnung|nachtrag( zum versicherungsschein)?|"
                         r"standmitteilung|angebot|änderung (des|der)|beitragsanpassung|jährliche mitteilung( zum| zur)?)\s+",
                         re.IGNORECASE)

PLAIN_NAME = re.compile(r"versicherung\b|vertrag\b|mitgliedschaft\b")   # Gattungswoerter, keine Produktnamen

# Woran man die Beschriftung eines Betrags erkennt. Bewusst nur Fachwoerter, keine ganzen
# Formulierungen einzelner Versicherer: Was der Beitrag ist, waehlt die KI anhand des Satzes aus;
# diese Woerter dienen nur noch als Einspruch, wenn sie eindeutig einen Wert gewaehlt hat.
PREMIUM = re.compile(r"beitrag|beiträge|beitraege|prämie|praemie|\brate\b|sparrate|zahlen|abbuch|abgebucht|lastschrift|"
                     r"einzug|einziehen|rechnungsbetrag|\bmiete\b|abschlag|entgelt|\bpreis")
# Was ein Vertrag wert ist. (Muster, Bezeichnung, ist es der Gesamtwert?) Die Reihenfolge zaehlt.
WEALTH = ((r"altersvorsorgevermögen", "Altersvorsorgevermögen", True),
          (r"rückkaufswert|rueckkaufswert", "Rückkaufswert", True),
          (r"depotwert|depotbestand", "Depotwert", True),
          (r"fondsbestand|fondsanlage|fondsvermögen|fondsguthaben|fondswert", "Fondswert", False),
          (r"deckungskapital", "Deckungskapital", False),
          (r"guthaben|vertragswert", "Guthaben", True))
# Summen und Werte, die nie ein Beitrag sind
OTHER = re.compile(r"(?:summe der |gezahlten? |eingezahlten? )(?:\w+ ){0,2}beitr(?:ä|ae?)gen?|beitragssumme|versicherungssumme|"
                   r"kaufpreis|ablaufleistung|rentenhöhe")
MONEY = re.compile(
    r"(?<![\d.,])(?P<a>\d{1,3}(?:\.\d{3})+|\d{1,6}),(?P<ac>\d{2})(?!\d)(?!\s?(?:%|prozent|v\.\s?h\.))"                    # 1.234,56 (kein Prozentsatz)
    r"|(?<![\d.,])(?P<b>\d{1,3}(?:\.\d{3})+|\d{1,6})(?:\.(?P<bc>\d{2}))?(?:,-{1,2})?\s?(?:€|eur\b|euro\b)"                # 650 EUR, 650,- €, 36.00 €
    r"|(?:€|eur|euro)\s?(?P<c>\d{1,3}(?:\.\d{3})+|\d{1,6})(?:[.,](?P<cc>\d{2}))?(?!\d)(?![.,]\d)", re.IGNORECASE)          # EUR 650, € 36.00, € 25,59
MAX_CANDIDATES = 30   # mehr sprengt den Kontext des lokalen Modells: gemessen rund 1,7 Zeichen je Token
INTERVAL_WORDS = (("monatlich", r"monatlich|\bmtl\b|pro monat|je monat|im monat"),
                  ("vierteljaehrlich", r"viertelj|quartal"),
                  ("halbjaehrlich", r"halbj"),
                  ("jaehrlich", r"jährlich|jaehrlich|jahresbeitrag|pro jahr|im jahr|p\. ?a\.|jahresrechnung"))
MAX_MONTHLY = 2000.0   # mehr zahlt niemand im Monat fuer einen einzelnen Vertrag dieser Art; darueber ist es ein Lesefehler


# ---- Bausteine ----------------------------------------------------------------------------

def number_norm(value: Any) -> str:
    """Vertragsnummer zum Vergleichen: nur die Ziffern. IBAN und Glaeubiger-ID zaehlen nicht."""
    text = str(value or "").strip()
    text = re.sub(r"\.0$", "", text)   # 7849761.0: eine als Kommazahl gelesene Nummer
    if re.match(r"^[A-Za-z]{2}\d{2}", text.replace(" ", "")):
        return ""
    digits = re.sub(r"\D", "", text)
    return digits if len(digits) >= 5 else ""


def same_number(a: str, b: str) -> bool:
    """Gleiche Nummer; auch wenn von einer vorn ein Stueck fehlt ("897 376" statt "25 897 376")."""
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 6 and (a.endswith(b) or b.endswith(a)))


def provider_core(name: str | None) -> str:
    """Das kennzeichnende Wort eines Anbieters ("NÜRNBERGER Versicherung Lebensversicherung AG" -> "nürnberger")."""
    words = re.sub(r"[^a-z0-9äöüß ]+", " ", (name or "").lower().replace("&", " und ")).split()
    return next((word for word in words if word not in PROVIDER_STOP and len(word) > 2), words[0] if words else "")


def same_provider(a: str, b: str) -> bool:
    """Gleicher Anbieter, auch bei abgeschnittener oder gebeugter Schreibweise (debek/debeka)."""
    if not a or not b:
        return False
    common = len(os.path.commonprefix([a, b]))
    return a == b or common >= max(5, min(len(a), len(b)) - 1)


def sparte_of(*texts: str | None) -> str:
    joined = " ".join(text or "" for text in texts).lower()
    return next((key for key, pattern in SPARTEN if re.search(pattern, joined)), "")


def belegart_of(title: str | None, doc_type: str | None, from_model: str | None = None) -> str:
    """Was fuer ein Schreiben es ist. Der Titel ist verlaesslicher als die Einschaetzung der KI."""
    for text in (title, doc_type):
        lowered = (text or "").lower()
        for kind, pattern in TITLE_KINDS:
            if re.search(pattern, lowered):
                return kind
    return from_model if from_model in BELEGARTEN else "sonstiges"


def name_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", "", (name or "").lower())


def clean_name(name: str | None, text: str = "", owners: tuple[str, ...] = ()) -> str:
    """Produktname ohne Vorspann ("Antrag ..."), ohne Personennamen und ohne Allerweltswoerter."""
    cleaned = " ".join(str(name or "").split())
    cleaned = NAME_PREFIX.sub("", cleaned).strip(" -–:,")
    if GENERIC_NAME.match(cleaned):
        return ""
    lowered = cleaned.lower()
    if any(owner and owner.lower() in lowered for owner in owners):
        return ""
    # steht der Name im Schreiben hinter "Herrn", "Frau" oder "Versicherungsnehmer", ist es eine Person
    if re.fullmatch(r"[A-ZÄÖÜ][\wäöüß-]+(?: [A-ZÄÖÜ][\wäöüß-]+){1,2}", cleaned) and re.search(
            r"(herrn?|frau|versicherungsnehmer(?:in)?|mitglied|kunde)\W{1,4}" + re.escape(cleaned), text, re.IGNORECASE):
        return ""
    return cleaned[:120]


def _amount_patterns(amount: float) -> list[str]:
    whole, cents = divmod(round(amount * 100), 100)
    grouped = f"{whole:,}".replace(",", ".")
    numbers = {str(whole), grouped}
    patterns = [rf"(?<![\d.,]){re.escape(number)}\s?[,.]\s?{cents:02d}(?!\d)" for number in numbers]
    if cents == 0:   # glatte Betraege stehen oft ohne Cent da; dann muss die Waehrung dabeistehen
        patterns += [rf"(?<![\d.,]){re.escape(number)}(?:,-)?\s?(?:€|eur\b|euro\b)" for number in numbers]
        patterns += [rf"(?:€|eur|euro)\s?{re.escape(number)}(?![\d.,]\d)" for number in numbers]
    return patterns


def find_amount(amount: float, text: str) -> list[tuple[int, int]]:
    """Wo der Betrag im Schreiben steht (Anfang, Ende), in ueblichen Schreibweisen."""
    lowered, found = text.lower(), []
    for pattern in _amount_patterns(amount):
        found += [match.span() for match in re.finditer(pattern, lowered)]
    return sorted(set(found))


def _label_before(before: str) -> tuple[str, str, bool]:
    """Welche Beschriftung dem Betrag am naechsten vorausgeht: ("beitrag" | "guthaben" | "anderes" |
    "", Bezeichnung, Gesamtwert?)."""
    best: tuple[int, str, str, bool] = (-1, "", "", False)
    for match in PREMIUM.finditer(before):
        if match.end() > best[0]:
            best = (match.end(), "beitrag", "", False)
    for match in OTHER.finditer(before):
        if match.end() >= best[0]:
            best = (match.end(), "anderes", "", False)
    for pattern, label, total in WEALTH:
        for match in re.finditer(pattern, before):
            if match.end() > best[0]:
                best = (match.end(), "guthaben", label, total)
    return best[1], best[2], best[3]


def classify_amount(amount: float | None, text: str) -> str | None:
    """Was der Betrag im Schreiben ist: "beitrag", "guthaben", "anderes" (z. B. Versicherungssumme),
    "unklar" oder None, wenn er dort gar nicht steht. Entscheidend ist die Beschriftung, die dem
    Betrag am naechsten vorausgeht."""
    if not amount or amount <= 0:
        return None
    spots = find_amount(amount, text)
    if not spots:
        return None
    lowered, verdicts = text.lower(), set()
    for start, end in spots:
        verdict = _label_before(lowered[max(0, start - 45):start])[0]   # nur was unmittelbar davor steht, ist die Beschriftung
        if not verdict:
            verdict = "beitrag" if PREMIUM.search(lowered[end:end + 30]) else "unklar"
        verdicts.add(verdict)
    return next(verdict for verdict in ("beitrag", "guthaben", "anderes", "unklar") if verdict in verdicts)


def balance_label(amount: float | None, text: str) -> tuple[str, bool]:
    """Wie das Schreiben den Wert nennt und ob es der Gesamtwert des Vertrags ist. Ein Fondswert
    oder Deckungskapital ist nur ein Teil davon."""
    lowered, found = text.lower(), []
    for start, _ in (find_amount(amount, text) if amount else []):
        verdict, label, total = _label_before(lowered[max(0, start - 60):start])   # Bezeichnungen wie "Altersvorsorgevermoegen zum 31.12.2025" sind lang
        if verdict == "guthaben":
            found.append((total, label))
    if not found:
        return "", False
    total, label = max(found)
    return label, total


def candidates(text: str, limit: int = MAX_CANDIDATES) -> list[dict[str, Any]]:
    """Alle Geldbetraege des Schreibens in der Reihenfolge ihres Auftretens, jeder mit dem Satz
    drumherum. Gleiche Betraege zaehlen einmal (mit bis zu zwei Fundstellen). Daraus waehlt die KI."""
    found: dict[float, dict[str, Any]] = {}
    for match in MONEY.finditer(text or ""):
        whole = match.group("a") or match.group("b") or match.group("c")
        cents = match.group("ac") or match.group("bc") or match.group("cc")
        value = float(whole.replace(".", "")) + (int(cents) / 100 if cents else 0)
        if value <= 0:
            continue
        entry = found.setdefault(round(value, 2), {"betrag": round(value, 2), "stellen": []})
        if len(entry["stellen"]) < 2:
            before = " ".join(text[max(0, match.start() - 70):match.start()].split())
            after = " ".join(text[match.end():match.end() + 30].split())
            entry["stellen"].append(f"{before} [{match.group().strip()}] {after}".strip())
    listed = list(found.values())[:limit]
    for number, entry in enumerate(listed, 1):
        entry["nr"] = number
    return listed


def render_candidates(found: list[dict[str, Any]]) -> str:
    """Die Liste, aus der die KI auswaehlt: eine Zeile je Betrag, der Betrag steht in [Klammern]."""
    return "\n".join(f"{entry['nr']}: … {entry['stellen'][0]} …" for entry in found) or "(keine Betraege im Schreiben)"


def _pick(number: Any, amount: Any, found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Die Wahl der KI gilt, wenn Nummer und genannter Betrag zusammenpassen. Passt nur eines, zaehlt
    es, sofern es eindeutig ist; widersprechen sie sich, gilt nichts."""
    by_number = found[number - 1] if isinstance(number, int) and not isinstance(number, bool) and 1 <= number <= len(found) else None
    value = _money(amount)
    if value is None:
        return by_number
    if by_number and abs(by_number["betrag"] - value) < 0.005:
        return by_number
    exact = [entry for entry in found if abs(entry["betrag"] - value) < 0.005]
    if len(exact) == 1:
        return exact[0]           # die Nummer war verrutscht, der Betrag ist eindeutig
    if value == int(value):       # die KI hat die Cent weggelassen (24 statt 24,35)
        if by_number and int(by_number["betrag"]) == int(value):
            return by_number
        close = [entry for entry in found if int(entry["betrag"]) == int(value)]
        if len(close) == 1:
            return close[0]
    return None


def choose(raw: dict[str, Any], found: list[dict[str, Any]]) -> dict[str, Any]:
    """Uebersetzt die Auswahl der KI (Nummern) in Betraege mit Belegstelle. Das Ergebnis wird
    gespeichert; alles Weitere laesst sich daraus ohne KI neu rechnen."""
    out = dict(raw)
    premium = _pick(raw.get("beitrag_nr"), raw.get("beitrag_eur"), found)
    balance = _pick(raw.get("guthaben_nr"), raw.get("guthaben_eur"), found)
    if premium and balance and premium is balance:
        balance = None
    out["beitrag_gewaehlt"], out["beitrag_beleg"] = (premium["betrag"], premium["stellen"][0]) if premium else (None, "")
    out["guthaben_gewaehlt"], out["guthaben_beleg"] = (balance["betrag"], balance["stellen"][0]) if balance else (None, "")
    return out


def clean_provider(provider: str | None, owners: tuple[str, ...] = ()) -> str:
    """Anbieter ohne die Anschrift des Empfaengers, die beim Einlesen manchmal dazwischengeraet."""
    cleaned = " ".join(str(provider or "").split())
    for owner in owners:
        cleaned = re.sub(rf"(?:herrn?|frau)?\s*{re.escape(owner)}", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:Herrn?|Frau)\s+[A-ZÄÖÜ][\wäöüß-]+\s+[A-ZÄÖÜ][\wäöüß-]+", " ", cleaned)   # "Herrn Max Mustermann"
    cleaned = re.sub(r"\b[A-ZÄÖÜ][\wäöüß.-]*(?:straße|strasse|str\.|weg|platz|allee|gasse)\s+\d+\s?[a-z]?\b", " ", cleaned)
    return " ".join(cleaned.split())[:120]


def interval_near(amount: float | None, text: str, from_model: str | None = "") -> str:
    """Zahlweise: das Wort, das dem Betrag am naechsten steht. Die Angabe der KI gilt nur, wenn
    das passende Wort irgendwo im Schreiben vorkommt."""
    lowered = text.lower()
    best: tuple[int, str] | None = None
    for start, end in (find_amount(amount, text) if amount else []):
        window_start = max(0, start - 110)
        window = lowered[window_start:end + 110]
        for key, pattern in INTERVAL_WORDS:
            for match in re.finditer(pattern, window):
                distance = min(abs(window_start + match.start() - end), abs(start - (window_start + match.end())))
                if best is None or distance < best[0]:
                    best = (distance, key)
    if best:
        return best[1]
    if from_model in INTERVALS and re.search(dict(INTERVAL_WORDS)[from_model], lowered):
        return from_model
    return ""


def monthly(amount: float | None, interval: str) -> float | None:
    return amount / INTERVALS[interval] if amount and interval in INTERVALS else None


def _money(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return None
    return round(float(value), 2) if 0 < value < 50_000_000 else None


def clean_observation(raw: dict[str, Any], text: str, *, title: str = "", doc_type: str = "", doc_date: date | None = None,
                      provider: str = "", year_hint: int = 0, owners: tuple[str, ...] = (),
                      today: date | None = None) -> dict[str, Any] | None:
    """Macht aus der Antwort der KI eine gepruefte Beobachtung; None, wenn das Schreiben zu keinem
    Vertrag gehoert. Betraege, die nicht im Schreiben stehen oder dort etwas anderes bedeuten,
    werden verworfen bzw. als Guthaben gefuehrt."""
    if raw.get("ist_vertrag") is not True:
        return None
    today = today or date.today()
    kind = belegart_of(title, doc_type, raw.get("belegart"))
    who = clean_provider(provider or raw.get("anbieter"), owners)
    name = clean_name(raw.get("name"), text, owners)
    branch = sparte_of(name, title) or (raw.get("sparte") if raw.get("sparte") in SPARTE_NAMES else "")
    if not who and not name:
        return None

    if "beitrag_gewaehlt" not in raw:   # ohne Auswahlliste gelesen: die genannten Betraege muessen im Schreiben stehen
        raw = choose({**raw, "beitrag_nr": None, "guthaben_nr": None}, candidates(text, limit=10_000))
    premium, balance = _money(raw.get("beitrag_gewaehlt")), _money(raw.get("guthaben_gewaehlt"))
    proof, balance_proof = (raw.get("beitrag_beleg") or "") if premium else "", (raw.get("guthaben_beleg") or "") if balance else ""
    savings = branch in SAVINGS or (kind == "standmitteilung" and branch not in INSURANCE)
    verdict = classify_amount(premium, text)
    if verdict == "guthaben":   # Einspruch: ueberall, wo der Betrag steht, ist er als Wert beschriftet
        if not balance:
            balance, balance_proof = premium, proof
        premium, proof = None, ""
    elif verdict == "anderes":  # eine Summe oder Versicherungssumme
        premium, proof = None, ""
    interval = interval_near(premium, text, raw.get("turnus")) if premium else ""
    per_month = monthly(premium, interval) if interval else premium
    if premium and per_month and per_month > MAX_MONTHLY:
        premium, interval, proof = None, "", ""
    label, total = balance_label(balance, text) if balance and savings else ("", False)
    if balance and savings and not label:   # die KI nennt ihn Gesamt- oder Teilwert; eine Bezeichnung steht nicht davor
        label, total = ("Teilwert", False) if raw.get("guthaben_art") == "teilwert" else ("Guthaben", True)
    if not savings or classify_amount(balance, text) in ("beitrag", "anderes"):
        balance, label, balance_proof = None, "", ""

    written = doc_date or datum.parse(raw.get("datum"))
    if written and written > today:   # ein Schreiben aus der Zukunft gibt es nicht
        written = None
    guessed = False
    if not written and 1990 <= year_hint <= today.year:
        written, guessed = date(year_hint, 1, 1), True
    end = datum.parse(raw.get("laufzeit_ende"))

    def positive(value: Any, limit: int) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= limit else None

    contact = str(raw.get("kontakt") or "").strip()
    number = " ".join(str(raw.get("vertragsnummer") or "").split())[:60]
    number = re.sub(r"\.0$", "", number)
    if len(number) > 32 or sum(char.isalpha() for char in number) > 8:   # ein Satz, keine Nummer
        number = ""
    return {
        "belegart": kind, "anbieter": who, "name": name, "sparte": branch,
        "nummer": number if number_norm(number) else "", "nummer_norm": number_norm(number),
        "betrag_eur": premium, "turnus": interval, "guthaben_eur": balance,
        "guthaben_art": label, "guthaben_gesamt": total,
        "beitrag_beleg": proof[:300], "guthaben_beleg": balance_proof[:300],
        "datum": written, "datum_geschaetzt": guessed,
        "laufzeit_ende": end if end and end > date(2000, 1, 1) else None,
        "frist_wert": positive(raw.get("frist_wert"), 365),
        "frist_einheit": raw.get("frist_einheit") if raw.get("frist_einheit") in ("tage", "wochen", "monate") else "monate",
        "verlaengerung_monate": positive(raw.get("verlaengerung_monate"), 60),
        "kontakt": contact[:200] if "@" in contact else "",
        "aenderung": " ".join(str(raw.get("aenderung") or "").split())[:200],
        "titel": " ".join((title or "").split())[:200],
    }


# ---- Zuordnen -----------------------------------------------------------------------------

def stable_numbers(observations: list[dict[str, Any]]) -> set[str]:
    """Nummern, die in mindestens zwei Schreiben stehen. Eine Vertragsnummer kehrt wieder; eine
    Rechnungs-, Vorgangs- oder Formularnummer steht nur einmal da. Nur wiederkehrende Nummern
    trennen zwei Vertraege desselben Anbieters voneinander."""
    numbers = [obs["nummer_norm"] for obs in observations if obs["nummer_norm"] and obs["belegart"] not in WEAK]
    return {number for number in numbers if sum(1 for other in numbers if same_number(number, other)) >= 2}


def profile(contract: dict[str, Any], observations: list[dict[str, Any]], stable: set[str] | None = None) -> dict[str, Any]:
    """Woran man einen Vertrag wiedererkennt: seine Nummern, Anbieter, Sparte und Namen, aus den
    eigenen Angaben und allen Schreiben, die schon zu ihm gehoeren."""
    strong = [obs for obs in observations if obs["belegart"] not in WEAK]
    own = number_norm(contract.get("kundennummer"))
    numbers = {own} | {obs["nummer_norm"] for obs in strong}
    names = {name_key(contract.get("name"))} | {name_key(obs["name"]) for obs in observations}
    return {
        "nummern": {number for number in numbers if number},
        "stabil": {number for number in numbers if number and (number == own or number in (stable or set()))},
        "anbieter": {core for core in ({provider_core(contract.get("anbieter"))}
                                       | {provider_core(obs["anbieter"]) for obs in observations}) if core},
        "sparte": contract.get("sparte") or sparte_of(contract.get("name")) or next((obs["sparte"] for obs in strong if obs["sparte"]), ""),
        "namen": {name for name in names if name and len(name) >= 6},
    }


def match(obs: dict[str, Any], prof: dict[str, Any], stable: set[str] | None = None) -> int:
    """Wie sicher ein Schreiben zu einem Vertrag gehoert: 3 gleiche Nummer, 2 gleicher Anbieter
    und gleiche Sparte, 1 gleicher Name und gleiche Sparte, 0 gehoert nicht dazu."""
    weak = obs["belegart"] in WEAK   # Antraege tragen eine Antragsnummer, keine Vertragsnummer
    number = "" if weak else obs["nummer_norm"]
    if number and any(same_number(number, known) for known in prof["nummern"]):
        return 3
    if number and number in (stable or set()) and prof.get("stabil"):
        return 0   # beide haben eine wiederkehrende Nummer, und es sind verschiedene: zwei Vertraege
    same_branch = bool(obs["sparte"]) and obs["sparte"] == prof["sparte"]
    core = provider_core(obs["anbieter"])
    if same_branch and any(same_provider(core, known) for known in prof["anbieter"]):
        return 2
    same_name = name_key(obs["name"]) in prof["namen"]
    if same_branch and same_name and not PLAIN_NAME.search(obs["name"].lower()):
        return 1   # ein eigener Produktname ("Freunde des Skisports"), kein Gattungswort wie "Haftpflichtversicherung"
    if not obs["sparte"] and not prof["sparte"] and same_name and any(same_provider(core, known) for known in prof["anbieter"]):
        return 1   # ohne erkennbare Sparte: gleicher Anbieter und gleicher Name
    return 0


def order_key(obs: dict[str, Any]) -> tuple:
    """Zeitliche Reihenfolge; Schreiben ohne Datum zaehlen als die aeltesten."""
    return (obs.get("datum") or date.min, obs.get("ref") or 0)


def assign(observations: list[dict[str, Any]], contracts: list[dict[str, Any]]) -> tuple[dict[int, Any], list[dict[str, Any]]]:
    """Ordnet Beobachtungen ohne Vertrag zu. Gibt zurueck: Beobachtungs-ID -> Vertrags-ID (oder
    ("neu", n) fuer einen neu anzulegenden Vertrag) und die Liste der neuen Vertraege als
    Platzhalter. contracts tragen "id" und die Felder fuer profile(); observations tragen "id" und
    "vertrag_id" (None = noch nicht zugeordnet)."""
    by_contract: dict[Any, list[dict[str, Any]]] = {}
    for obs in observations:
        if obs.get("vertrag_id") is not None:
            by_contract.setdefault(obs["vertrag_id"], []).append(obs)
    known: dict[Any, dict[str, Any]] = {c["id"]: c for c in contracts}
    result: dict[int, Any] = {}
    created: list[dict[str, Any]] = []
    stable = stable_numbers(observations)
    # zuerst die Schreiben mit wiederkehrender Nummer (sie bilden das Geruest), dann der Rest, jeweils nach Datum
    open_ = sorted((obs for obs in observations if obs.get("vertrag_id") is None),
                   key=lambda obs: (obs["nummer_norm"] not in stable, *order_key(obs)))

    def best_for(obs):
        scored = []
        for key in known:
            prof = profile(known[key], by_contract.get(key, []), stable)
            score = match(obs, prof, stable)
            if score:   # bei Gleichstand: der Vertrag mit demselben Namen, dann der mit den meisten Schreiben
                scored.append((score, name_key(obs["name"]) in prof["namen"], len(by_contract.get(key, [])), key))
        return max(scored, key=lambda item: item[:3])[3] if scored else None

    for obs in (o for o in open_ if o["belegart"] not in WEAK):
        target = best_for(obs)
        if target is None and not (obs.get("betrag_eur") or obs.get("nummer_norm") or obs.get("guthaben_eur")):
            continue   # weder Beitrag noch Vertragsnummer noch Wert: zu wenig fuer einen neuen Vertrag
        if target is None:
            target = ("neu", len(created))
            placeholder = {"id": target, "name": "", "anbieter": "", "kundennummer": "", "sparte": ""}
            known[target] = placeholder
            created.append(placeholder)
        by_contract.setdefault(target, []).append(obs)
        result[obs["id"]] = target
    for obs in (o for o in open_ if o["belegart"] in WEAK):   # haengen sich nur an Bestehendes
        target = best_for(obs)
        if target is not None:
            by_contract.setdefault(target, []).append(obs)
            result[obs["id"]] = target
    return result, created


def twins(contracts: list[dict[str, Any]]) -> tuple[list[tuple[Any, Any, str]], dict[Any, dict[str, Any]]]:
    """Doppelte Eintraege desselben Vertrags. contracts tragen id, name, anbieter, nummer
    (normalisiert), sparte, status, schreiben (Anzahl) und getrennt (von dir bewusst abgetrennt).

    Sicher ist nur: ein Vorschlag mit gleichem Anbieter UND gleicher Nummer wie ein anderer Eintrag.
    Das ergibt (behalten, aufgehen, Nummer). Alles Aehnliche (gleicher Anbieter und gleiche Sparte
    oder gleicher Name, aber keine gemeinsame Nummer) ist nur ein Tipp: Zwei Vertraege beim selben
    Anbieter sind genauso gut moeglich."""
    def rank(contract: dict[str, Any]) -> tuple:
        return (contract["status"] != "vorschlag", contract.get("schreiben") or 0, -contract["id"])

    cores = {contract["id"]: provider_core(contract.get("anbieter")) for contract in contracts}
    sure: list[tuple[Any, Any, str]] = []
    hints: dict[Any, dict[str, Any]] = {}
    seen: set[frozenset] = set()
    for proposal in contracts:
        if proposal["status"] != "vorschlag" or proposal.get("getrennt"):
            continue
        options = []
        for other in contracts:
            if other["id"] == proposal["id"] or other.get("getrennt") or not same_provider(cores[proposal["id"]], cores[other["id"]]):
                continue
            if same_number(proposal.get("nummer") or "", other.get("nummer") or ""):
                pair = frozenset((proposal["id"], other["id"]))
                if pair not in seen:
                    seen.add(pair)
                    keep, gone = (other, proposal) if rank(other) >= rank(proposal) else (proposal, other)
                    sure.append((keep["id"], gone["id"], gone.get("nummer") or ""))
                continue
            same_branch = bool(proposal.get("sparte")) and proposal["sparte"] == other.get("sparte")
            key = name_key(proposal.get("name"))
            same_name = len(key) >= 6 and key == name_key(other.get("name"))
            if same_branch or same_name:
                options.append((rank(other), other, "gleicher Anbieter und gleiche Sparte" if same_branch else "gleicher Anbieter und gleicher Name"))
        if options:
            _, other, reason = max(options, key=lambda item: item[0])
            hints[proposal["id"]] = {"id": other["id"], "name": other.get("name") or "", "grund": reason}
    merged = {gone for _, gone, _ in sure}
    return sure, {key: hint for key, hint in hints.items() if key not in merged and hint["id"] not in merged}


# ---- Stand und Verlauf --------------------------------------------------------------------

def _eur(value: float) -> str:
    whole, cents = divmod(round(value * 100), 100)
    return f"{whole:,}".replace(",", ".") + f",{cents:02d} €"


def _same_premium(a: dict, b: dict) -> bool:
    """Derselbe Beitrag, auch wenn einmal der Jahres- und einmal der Monatsbetrag genannt ist."""
    first, second = a["betrag_eur"], b["betrag_eur"]
    if abs(first - second) < 0.005:
        return True
    month_a, month_b = monthly(first, a["turnus"]), monthly(second, b["turnus"])
    if month_a and month_b:
        return abs(month_a - month_b) < 0.02
    return any(abs(first / second - factor) < 0.03 * factor for factor in (12, 1 / 12, 4, 1 / 4, 2, 1 / 2))


def premiums(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Die Schreiben, die einen glaubhaften Beitrag nennen, in zeitlicher Folge. Ein Wert, der um
    ein Vielfaches vom ueblichen Beitrag dieses Vertrags abweicht, gilt als Lesefehler."""
    candidates = [obs for obs in sorted(observations, key=order_key) if obs.get("betrag_eur") and obs["belegart"] not in WEAK]
    # Eine Standmitteilung nennt den Beitrag von gestern, oft nach dem Schreiben, das den neuen ankuendigt:
    # Sie zaehlt fuer den Beitrag nur, wenn es nichts anderes gibt.
    candidates = [obs for obs in candidates if obs["belegart"] != "standmitteilung"] or candidates
    per_month = sorted(monthly(obs["betrag_eur"], obs["turnus"]) for obs in candidates if obs["turnus"] in INTERVALS)
    if not per_month:
        return candidates
    usual = per_month[len(per_month) // 2]

    def fits(obs: dict[str, Any]) -> bool:
        values = [monthly(obs["betrag_eur"], obs["turnus"])] if obs["turnus"] in INTERVALS else \
            [obs["betrag_eur"] / months for months in INTERVALS.values()]   # ohne Zahlweise: passt irgendeine?
        return any(usual / 4 <= value <= usual * 4 for value in values)
    return [obs for obs in candidates if fits(obs)]


def premium_source(observations: list[dict[str, Any]], amount: Any, interval: str = "") -> dict[str, Any] | None:
    """Das juengste Schreiben, das genau diesen Beitrag nennt: Von dort stammt er."""
    if not amount:
        return None
    for obs in reversed(premiums(observations)):
        if _same_premium(obs, {"betrag_eur": float(amount), "turnus": interval or obs["turnus"]}):
            return obs
    return None


def premium_question(observations: list[dict[str, Any]], amount: Any, interval: str, own_since: date | None,
                     declined: str = "") -> dict[str, Any] | None:
    """Du hast den Beitrag am own_since selbst eingetragen. Nennt ein Schreiben, das danach datiert,
    einen anderen, ist das eine Frage an dich und keine stille Aenderung. Gibt dieses Schreiben
    zurueck. declined: das Schreiben ("art/ref"), dessen Wert du schon abgelehnt hast."""
    chain = premiums(observations)
    if own_since is None or not chain:
        return None
    latest = chain[-1]
    if not latest.get("datum") or latest["datum"] <= own_since or f"{latest['art']}/{latest['ref']}" == declined:
        return None
    if amount and _same_premium(latest, {"betrag_eur": float(amount), "turnus": interval or latest["turnus"]}):
        return None
    return latest


def best_name(observations: list[dict[str, Any]], branch: str) -> str:
    """Der Name, unter dem der Vertrag gefuehrt wird: ein Produktname, wenn es einen gibt
    ("BasisRente Invest"), sonst die Bezeichnung der Sparte."""
    names = Counter(obs["name"] for obs in observations if obs["name"] and obs["belegart"] not in WEAK)
    if not names:
        names = Counter(obs["name"] for obs in observations if obs["name"])
    generic = SPARTE_NAMES.get(branch, "")

    def rank(item):
        name, count = item
        plain = bool(PLAIN_NAME.search(name.lower())) or name_key(name) == name_key(generic)
        return (not plain, count, -len(name))
    return max(names.items(), key=rank)[0] if names else generic


def state_of(observations: list[dict[str, Any]]) -> dict[str, Any]:
    """Der aktuelle Stand eines Vertrags aus allen seinen Schreiben."""
    ordered = sorted(observations, key=order_key)
    strong = [obs for obs in ordered if obs["belegart"] not in WEAK] or ordered
    chain = premiums(ordered)
    latest = chain[-1] if chain else None
    balances = [obs for obs in ordered if obs.get("guthaben_eur")]
    balances = [obs for obs in balances if obs.get("guthaben_gesamt", True)] or balances   # der Gesamtwert geht vor Teilwerten
    branch = Counter(obs["sparte"] for obs in strong if obs["sparte"]).most_common(1)
    branch = branch[0][0] if branch else ""
    numbers = Counter(obs["nummer"] for obs in strong if obs["nummer"])   # die haeufigste Nummer ist die Vertragsnummer
    by_norm = Counter(obs["nummer_norm"] for obs in strong if obs["nummer_norm"])
    if by_norm:   # abweichende Schreibweisen derselben Nummer zusammenzaehlen
        numbers = Counter({number: count for number, count in numbers.items() if number_norm(number) == by_norm.most_common(1)[0][0]})
    providers = Counter(obs["anbieter"] for obs in strong if obs["anbieter"])
    dated = [obs["datum"] for obs in ordered if obs.get("datum")]

    def last(field):
        return next((obs[field] for obs in reversed(strong) if obs.get(field)), None)

    # Ein Ablaufdatum gilt nur aus Vertrag oder Nachtrag (Rechnungen nennen Abrechnungszeitraeume), und
    # nur, solange danach kein weiteres Schreiben kam: Dann lief der Vertrag offensichtlich weiter.
    def real_end(obs: dict[str, Any]) -> bool:
        if not obs.get("laufzeit_ende"):
            return False
        far = obs.get("datum") and (obs["laufzeit_ende"] - obs["datum"]).days > 800   # deutlich weiter weg als ein Abrechnungszeitraum
        return obs["belegart"] in ("vertrag", "nachtrag", "kuendigung", "sonstiges") or bool(far)
    end = next((obs["laufzeit_ende"] for obs in reversed(strong) if real_end(obs)), None)
    if end and dated and end <= max(dated) and not last("verlaengerung_monate"):
        end = None
    interval = latest["turnus"] if latest else ""
    if latest and not interval:   # die Zahlweise stand in einem frueheren Schreiben mit demselben Beitrag
        interval = next((obs["turnus"] for obs in reversed(chain) if obs["turnus"] and _same_premium(obs, {**latest, "turnus": obs["turnus"]})), "")
    return {
        "name": best_name(ordered, branch) or (providers.most_common(1)[0][0] if providers else "Vertrag"),
        "anbieter": providers.most_common(1)[0][0] if providers else "",
        "sparte": branch,
        "art": "versicherung" if branch in INSURANCE else "mitgliedschaft" if branch == "mitgliedschaft" else "vertrag",
        "kundennummer": numbers.most_common(1)[0][0] if numbers else "",
        "nummer_norm": number_norm(numbers.most_common(1)[0][0]) if numbers else "",
        "betrag_eur": latest["betrag_eur"] if latest else None,
        "turnus": interval,
        "guthaben_eur": balances[-1]["guthaben_eur"] if balances else None,
        "guthaben_stand": balances[-1].get("datum") if balances else None,
        "guthaben_art": (balances[-1].get("guthaben_art") or "Guthaben") if balances else "",
        "laufzeit_ende": end,
        "frist_wert": last("frist_wert"), "frist_einheit": last("frist_einheit") or "monate",
        "verlaengerung_monate": last("verlaengerung_monate"),
        "kontakt": last("kontakt") or "",
        "stand": max(dated) if dated else None,
        "seit": min(dated) if dated else None,
        "gekuendigt": any(obs["belegart"] == "kuendigung" for obs in strong),
    }


def events_of(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Der Verlauf auf hohem Flugniveau: erste Unterlage, jede Aenderung des Beitrags, jede
    Standmitteilung, Nachtraege und Kuendigungen. Unveraenderte Rechnungen ergeben keinen Eintrag."""
    ordered = sorted(observations, key=order_key)
    chain_ids = {id(obs) for obs in premiums(ordered)}
    events: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    started = False
    for obs in ordered:
        kind, text, old, new, art = obs["belegart"], "", None, None, ""
        in_chain = id(obs) in chain_ids
        cost = f"{_eur(obs['betrag_eur'])}{' ' + obs['turnus'].replace('ae', 'ä') if obs['turnus'] else ''}" if in_chain else ""
        if in_chain and previous is not None and not _same_premium(previous, obs):
            art, old, new = "beitrag", previous["betrag_eur"], obs["betrag_eur"]
            text = f"Beitrag {_eur(old)} → {cost}"
        elif kind == "kuendigung":
            art, text = "kuendigung", obs["aenderung"] or "Kündigung"
        elif kind == "standmitteilung" and obs.get("guthaben_eur"):
            art, text = "stand", f"Standmitteilung: {obs.get('guthaben_art') or 'Guthaben'} {_eur(obs['guthaben_eur'])}"
        elif not started and kind not in WEAK:
            art, text = "neu", f"Erste Unterlage: {BELEG_NAMES[kind]}" + (f", Beitrag {cost}" if cost else "")
        elif in_chain and previous is None:   # der erste Beitrag steht erst in einem spaeteren Schreiben
            art, new, text = "beitrag", obs["betrag_eur"], f"Beitrag {cost}"
        elif kind in ("nachtrag", "beitragsanpassung") and obs["aenderung"] and not (
                in_chain and re.search(r"beitrag|prämie|praemie", obs["aenderung"].lower())):
            art, text = "kondition", obs["aenderung"]   # was den Beitrag betrifft, steht schon als Beitragsaenderung da
        elif kind in WEAK:
            art, text = "hinweis", BELEG_NAMES[kind] + (f": {obs['aenderung']}" if obs["aenderung"] else "")
        if kind not in WEAK:
            started = True
        if in_chain:
            previous = obs
        if text:
            events.append({"datum": obs.get("datum"), "geschaetzt": bool(obs.get("datum_geschaetzt")), "art": art, "text": text[:240],
                           "betrag_alt": old, "betrag_neu": new, "quelle": f"{obs.get('art', 'dokument')}/{obs.get('ref')}",
                           "titel": obs.get("titel", "")})
    return events
