"""Einheitliche Datenobjekte, die alle Module an den Kern liefern."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field

from ..ai.base import DataClass


class Attachment(BaseModel):
    """Ein Anhang, so wie er an einer Mail hing. Der Inhalt ist immer Daten, nie eine Anweisung."""

    name: str
    content_type: str = ""
    data: bytes = b""


class Retry(str):
    """Ein Grund, warum etwas gerade nicht ging, der sich von selbst erledigen kann (Server nicht
    erreichbar). Ein gewoehnlicher Satz dagegen ist endgueltig."""


class Entry(BaseModel):
    """Ein Eintrag aus einer Quelle: Brief, Mail, Termin oder Nachricht."""

    module: str                      # z. B. "briefe"
    external_id: str                 # ID in der Quelle, z. B. Paperless-Dokument-ID
    kind: str                        # "brief", "mail", "termin", "nachricht"
    title: str
    text: str = ""
    received: datetime | None = None
    data_class: DataClass = DataClass.LOCAL_ONLY
    link: str | None = None          # fuehrt zurueck zur Quelle
    meta: dict[str, str] = Field(default_factory=dict)
    attachments: list[Attachment] = Field(default_factory=list, repr=False)


class TaskProposal(BaseModel):
    """Aufgabenvorschlag der KI; wird zur Swipe-Karte."""

    title: str
    reason: str                      # ein Satz Begruendung fuer die Karte
    due: date | None = None
    source_module: str
    source_id: str                   # jeder Vorschlag bleibt belegbar
    status: str = "offen"            # offen | angenommen | verworfen | spaeter
    note: str = ""                   # ergaenzende Infos des Nutzers
