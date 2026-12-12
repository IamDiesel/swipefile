"""Suchsprache fuer die Suche in der App und fuer das Nachschlagen der KI.

    Kündigung WWK            beide Wörter müssen vorkommen (wie bisher, als Wortteil)
    "Kündigung zum"          genau diese Wortfolge (Zeilenumbrüche dazwischen zählen als Leerraum)
    -Werbung, -"Gewinn"      darf nicht vorkommen
    Hausrat ODER Haftpflicht eines von beiden (auch: Hausrat | Haftpflicht)
    versich*bedingung        * steht für beliebig viele Buchstaben
    absender:WWK  von:WWK    nur von diesem Absender (Wortteil); Leerzeichen im Namen: absender:"Deutsche Rente"
    jahr:2024  jahr:2022-2024
    kategorie:Steuer         nur Briefe dieser Kategorie (bei Vorgängen deren Kategorie)
    art:Bescheid             nur Briefe dieser Art

Ohne diese Zeichen verhaelt sich die Suche wie bisher. Filter, die zu einem Bereich nicht passen (etwa kategorie:
bei Mails), blenden diesen Bereich aus, statt ihn ungefiltert zu zeigen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FILTERS = {"absender": "sender", "von": "sender", "jahr": "years", "kategorie": "category", "art": "kind"}
TOKEN = re.compile(r'(-?)(?:(\w+):)?(?:"([^"]*)"?|(\S+))')
OR_WORDS = {"oder", "or", "|"}


@dataclass
class Query:
    groups: list[list[str]] = field(default_factory=list)   # jede Gruppe muss treffen; in der Gruppe reicht eine
    exclude: list[str] = field(default_factory=list)
    sender: list[str] = field(default_factory=list)
    years: tuple[int, int] | None = None
    category: list[str] = field(default_factory=list)
    kind: list[str] = field(default_factory=list)
    special: bool = False   # mehr als nur Woerter: Wortfolge, Ausschluss, ODER, *, Filter

    @property
    def terms(self) -> list[str]:
        """Alle gesuchten Begriffe (ohne Ausschluesse), fuer Bedeutungssuche und Hervorheben."""
        return [term for group in self.groups for term in group]

    @property
    def plain(self) -> str:
        return " ".join(term.replace("*", "") for term in self.terms)

    @property
    def filtered(self) -> bool:
        return bool(self.sender or self.years or self.category or self.kind)

    def label(self) -> str:
        """Die Suche, wie sie verstanden wurde, in derselben Schreibweise."""
        show = lambda term: f'"{term}"' if " " in term else term
        parts = [" ODER ".join(show(t) for t in group) for group in self.groups]
        parts += [f"-{show(t)}" for t in self.exclude]
        parts += [f"absender:{show(t)}" for t in self.sender] + [f"kategorie:{show(t)}" for t in self.category]
        parts += [f"art:{show(t)}" for t in self.kind]
        if self.years:
            parts.append(f"jahr:{self.years[0]}" if self.years[0] == self.years[1] else f"jahr:{self.years[0]}-{self.years[1]}")
        return " ".join(parts)


def parse(text: str, limit: int = 6) -> Query:
    query = Query()
    joined = False   # das naechste Wort gehoert zur Gruppe davor (nach ODER)
    for match in TOKEN.finditer((text or "")[:300]):
        minus, key, quoted, bare = match.groups()
        term = (quoted if quoted is not None else bare or "").strip()
        if key and key.lower() in FILTERS:
            slot = FILTERS[key.lower()]
            query.special = True
            if slot == "years":
                if found := re.fullmatch(r"(\d{4})(?:\s*-\s*(\d{4}))?", term):
                    first, last = int(found[1]), int(found[2] or found[1])
                    query.years = (min(first, last), max(first, last))
            elif term:
                getattr(query, slot).append(term)
            continue
        if key:   # "Nr:123" ist kein Filter: als Wort nehmen
            term = f"{key}:{term}"
        if quoted is None and term.lower() in OR_WORDS:
            joined = bool(query.groups)
            query.special = True
            continue
        if len(term.replace("*", "")) < 2:
            continue
        if quoted is not None or "*" in term:
            query.special = True
        if minus:
            query.special = True
            query.exclude.append(term)
        elif joined and query.groups:
            query.groups[-1].append(term)
        elif len(query.groups) < limit:
            query.groups.append([term])
        joined = False
    return query


def pattern(term: str) -> str:
    """Regulaerer Ausdruck (Postgres, ~*) fuer einen Begriff: Wortteil, * als beliebige Buchstaben, Leerraum flexibel."""
    out = re.escape(term.strip())
    out = re.sub(r"(\\\s)+|\s+", r"\\s+", out)
    return out.replace(r"\*", r"\w*")


def like(columns: str, query: Query) -> tuple[str, list[str]]:
    """Bedingung fuer Gruppen und Ausschluesse ueber die zusammengesetzten Spalten; "true" ohne Begriffe."""
    text = f"({columns})"
    parts, params = [], []
    for group in query.groups:
        parts.append("(" + " OR ".join([f"{text} ~* %s"] * len(group)) + ")")
        params += [pattern(term) for term in group]
    for term in query.exclude:
        parts.append(f"NOT coalesce({text} ~* %s, false)")
        params.append(pattern(term))
    return " AND ".join(parts) or "true", params


def filters(query: Query, *, sender: str | None = None, year: str | None = None, category: str | None = None,
            kind: str | None = None) -> tuple[str, list] | None:
    """Bedingung fuer die Filter; die Argumente nennen die Spalte je Filter in diesem Bereich. None heisst: Ein
    Filter ist gesetzt, den dieser Bereich nicht kennt, er soll leer bleiben."""
    parts, params = [], []
    for values, column in ((query.sender, sender), (query.category, category), (query.kind, kind)):
        if not values:
            continue
        if column is None:
            return None
        parts.append("(" + " OR ".join([f"coalesce({column}, '') ~* %s"] * len(values)) + ")")
        params += [pattern(value) for value in values]
    if query.years:
        if year is None:
            return None
        parts.append(f"extract(year FROM {year}) BETWEEN %s AND %s")
        params += list(query.years)
    return " AND ".join(parts) or "true", params


def where(columns: str, query: Query, **columns_for_filters: str | None) -> tuple[str, list] | None:
    """like() und filters() zusammen; None, wenn der Bereich wegen eines unpassenden Filters leer bleibt."""
    found = filters(query, **columns_for_filters)
    if found is None:
        return None
    text, params = like(columns, query)
    return f"{text} AND {found[0]}", params + found[1]


HELP = ('Suchtipps: "genaue Wortfolge", -ausschließen, A ODER B, versich* , '
        "absender:WWK, jahr:2024 oder jahr:2022-2024, kategorie:Steuer, art:Bescheid")
