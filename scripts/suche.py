"""Suche im Archiv:  .venv\\Scripts\\python scripts\\suche.py "Was kostet meine Krankenversicherung?" """

import sys

from brainmanager.ai.ollama import OllamaProvider
from brainmanager.config import Settings
from brainmanager.core.db import connect
from brainmanager.core.search import search


def main() -> None:
    query = " ".join(sys.argv[1:]) or "Rechnung"
    s = Settings.load()
    ai = OllamaProvider(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model)
    with connect() as conn:
        for hit in search(conn, query, ai.embed):
            print(f"#{hit['paperless_id']} [{hit['treffer']}] {hit['datum']} "
                  f"{hit['absender']}: {hit['titel']} ({hit['kategorie']})")
            print(f"    {hit['kurzfassung'][:220]}")


if __name__ == "__main__":
    main()
