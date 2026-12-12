"""Schreibt alle Steckbriefe aus der Datenbank nach Paperless (Titel, Absender, Typ,
Schlagworte, Datum, Ablagepfad).   .venv\\Scripts\\python scripts\\paperless_sync.py
"""

from brainmanager.config import Settings
from brainmanager.core.db import connect
from brainmanager.modules.briefe.paperless import PaperlessClient
from brainmanager.modules.briefe.steckbrief import Steckbrief

COLUMNS = ["paperless_id", "titel", "absender", "dokumenttyp", "kategorie", "datum",
           "betrag_eur", "frist", "kennzeichen", "schlagworte", "kurzfassung", "handlung"]


def main() -> None:
    s = Settings.load()
    if not s.paperless_token:
        raise SystemExit("PAPERLESS_API_TOKEN fehlt in der .env")
    client = PaperlessClient(s.paperless_url, s.paperless_token)
    with connect() as conn:
        rows = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM dokument ORDER BY 1").fetchall()
    for row in rows:
        data = dict(zip(COLUMNS, row))
        doc_id = data.pop("paperless_id")
        if data["betrag_eur"] is not None:
            data["betrag_eur"] = float(data["betrag_eur"])
        brief = Steckbrief(**{k: v for k, v in data.items() if v is not None})
        client.write_back(doc_id, brief)
        print(f"[{doc_id}] {brief.kategorie} | {brief.titel}")


if __name__ == "__main__":
    main()
