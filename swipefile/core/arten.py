"""Die Art eines Schreibens aus einer festen Auswahl (Wunsch des Nutzers vom 10.12.2026).

Bis dahin war die Art frei: auf dem Heim-PC gab es 160 verschiedene fuer 404 Briefe ("Steuerbescheinigung / Steuerliche
Information", "Versicherung", "Steckbrief"). Listen und Filter nach Art (art:Bescheid, "alle Bescheide") trafen so nur
einen Teil. Jetzt waehlt das Modell aus ARTEN; was es frei geschrieben hat (oder was frueher dort stand), bleibt als
`art_frei` erhalten und durchsuchbar. Alte Werte ordnet `normalize` nach Wortregeln zu, ohne Modell.
"""

from __future__ import annotations

import re

import psycopg

ARTEN: dict[str, str] = {
    "Rechnung": "Rechnung, Beitragsrechnung, Quittung, Kassenbon, Gebuehren zum Zahlen",
    "Mahnung": "Mahnung, Zahlungserinnerung, Inkasso, Mahnbescheid",
    "Bescheid": "Bescheid einer Behoerde oder Kasse: Steuerbescheid, Gebuehrenbescheid, Verwarnung",
    "Beitragsänderung": "Beitrags-, Preis- oder Tarifanpassung, Vertragsanpassung",
    "Abrechnung": "Abrechnung, Kontoauszug, Depotauszug, Gehaltsabrechnung, Wirtschaftsplan, Ertraegnisaufstellung",
    "Vertrag": "Vertrag, Versicherungsschein, Police, Nachtrag, Bedingungen, Lizenz",
    "Angebot": "Angebot, Kostenvoranschlag, Vorschlag",
    "Bestätigung": "Bestell-, Versand-, Auftrags- oder Eingangsbestaetigung, Lieferschein",
    "Kündigung": "Kuendigung oder Kuendigungsbestaetigung",
    "Bescheinigung": "Bescheinigung, Nachweis, Urkunde, Ausweis, Zeugnis, Spendenbestaetigung",
    "Antrag": "Antrag, Formular, Fragebogen, Erklaerung, Vollmacht, Lastschriftmandat",
    "Befund": "Arztbrief, Befund, Entlassungs- oder OP-Bericht, Attest, Rezept",
    "Protokoll": "Protokoll einer Versammlung, Beratung oder Reparatur",
    "Mitteilung": "Mitteilung, Information, Standmitteilung, Renteninformation, Merkblatt, allgemeines Schreiben",
    "Werbung": "Werbung, Newsletter, Prospekt",
    "Sonstiges": "nur wenn nichts davon passt",
}
FALLBACK = "Sonstiges"

# Reihenfolge zaehlt: die genauere Regel zuerst ("Lohnsteuerbescheinigung" ist eine Bescheinigung, kein Bescheid;
# "Gebuehrenbescheid" ein Bescheid, keine Rechnung; "Vorankuendigung" keine Kuendigung).
RULES: list[tuple[str, re.Pattern]] = [(name, re.compile(rx, re.IGNORECASE)) for name, rx in [
    ("Beitragsänderung", r"beitragsanpass|preisanpass|beitragserh[öo]|preiserh[öo]|tarif[äa]e?nder|vertragsanpass|zustimmungserford|beitrags[äa]e?nder"),
    ("Mahnung", r"mahn|zahlungserinner|beitragserinner|inkasso"),
    ("Kündigung", r"(?<!voran)k[üu]e?ndig"),
    ("Werbung", r"werbung|newsletter|prospekt|pr[äa]e?sentation"),
    ("Angebot", r"angebot|kostenvoranschlag|vorschlag"),
    ("Befund", r"arztbrief|befund|entlassungsbericht|op-bericht|attest|rezept"),
    ("Protokoll", r"protokoll"),
    ("Bescheinigung", r"bescheinigung|nachweis|zertifikat|urkunde|ausweis|zeugnis|grundbuch|zuwendungsbest|spendenbest|teilnahmebest"),
    ("Bescheid", r"bescheid|verwarnung|festsetzung"),
    ("Abrechnung", r"abrechnung|auszug|umsatzanzeige|depotwert|wirtschaftsplan|ertr[äa]e?gnis|rechnungsabschluss|steuerberechnung"),
    ("Rechnung", r"rechnung|quittung|kassenbon|kundenbeleg|^beleg$|geb[üu]e?hr"),
    ("Bestätigung", r"best[äa]e?tigung|lieferschein"),
    ("Mitteilung", r"mitteilung|information|merkbl[äa]e?tt|altersvorsorgebericht|datenschutz|schreiben|(?<!steck)brief\b"),
    ("Antrag", r"antrag|formular|fragebogen|erkl[äa]e?rung|vollmacht|verf[üu]e?gung|anzeige|r[üu]e?ckmeldebogen|anmeldung|mandat"),
    ("Vertrag", r"vertrag|versicherungsschein|police|nachtrag|vereinbarung|bedingungen|lizenz|satzung"),
]]
# Bei mehreren Arten in einem ("Rechnung mit SEPA-Mandat", "Kontoauszug/Rechnungsabschluss") zaehlt die erste.
HEAD = re.compile(r"\s*(?:/|;|\bmit\b|\bund\b|\bzur?\b|\bzum\b|\bsowie\b)\s*", re.IGNORECASE)


def _match(text: str) -> str:
    return next((name for name, rule in RULES if rule.search(text)), "")


def normalize(kind: str, title: str = "") -> str:
    """Die feste Art zu einer freien Angabe: schon gueltig bleibt sie; sonst der erste Teil, dann das Ganze nach den
    Wortregeln, dann der Titel des Schreibens (wenn die Angabe nur ein Bereich war: "Versicherung", "Steuer").
    Passt nichts, ist es Sonstiges."""
    kind = " ".join(str(kind or "").split())
    for name in ARTEN:
        if kind.lower() == name.lower():
            return name
    head = HEAD.split(kind, maxsplit=1)[0].strip(" -")
    return _match(head) or _match(kind) or _match(" ".join(str(title or "").split())) or FALLBACK


def described() -> str:
    """Die Arten mit Beschreibung, eine je Zeile, fuer die Anweisung an das Modell."""
    return "\n".join(f"- {name}: {text}" for name, text in ARTEN.items())


def ensure_schema(conn: psycopg.Connection, force: bool = False) -> None:
    """Spalte art_frei; schon abgelegte Briefe bekommen einmalig die feste Art (die alte bleibt in art_frei).
    Danach findet die Abfrage nichts mehr: Das kostet beim Start nichts."""
    conn.execute("ALTER TABLE dokument ADD COLUMN IF NOT EXISTS art_frei text NOT NULL DEFAULT ''")
    rows = conn.execute("SELECT paperless_id, coalesce(dokumenttyp, ''), coalesce(titel, '') FROM dokument "
                        "WHERE NOT (coalesce(dokumenttyp, '') = ANY(%s))", (list(ARTEN),)).fetchall()
    for doc_id, kind, title in rows:
        conn.execute("UPDATE dokument SET dokumenttyp = %s, art_frei = CASE WHEN art_frei = '' THEN %s ELSE art_frei END "
                     "WHERE paperless_id = %s", (normalize(kind, title), kind, doc_id))
    conn.commit()


def counts(conn: psycopg.Connection) -> dict[str, int]:
    return dict(conn.execute("SELECT dokumenttyp, count(*) FROM dokument GROUP BY 1").fetchall())
