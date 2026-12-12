"""Erzeugt Steckbriefe und Suchindex fuer alle Paperless-Dokumente.

  .venv\\Scripts\\python scripts\\steckbriefe.py          nur neue Dokumente
  .venv\\Scripts\\python scripts\\steckbriefe.py --alle   alle neu erzeugen

Dasselbe macht die App im Bereich "Import" ("Jetzt auswerten"). Laeuft dort gerade eine
Auswertung, wartet dieses Skript, bis sie ein Dokument fertig hat, und umgekehrt.
"""

import argparse
import time
from pathlib import Path

from brainmanager.ai.ollama import OllamaProvider
from brainmanager.ai.router import AIRouter
from brainmanager.config import Settings
from brainmanager.core import absender
from brainmanager.core.db import connect, ensure_schema
from brainmanager.modules.briefe import indexer
from brainmanager.modules.briefe.paperless import PaperlessClient, list_documents


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--alle", action="store_true")
    args = parser.parse_args()

    s = Settings.load()
    repo = Path(__file__).resolve().parent.parent
    router = AIRouter(local=OllamaProvider(s.ollama_url, s.ollama_chat_model,
                                           s.ollama_embed_model))
    client = PaperlessClient(s.paperless_url, s.paperless_token) if s.paperless_token else None
    documents = client.documents() if client else list_documents(repo)

    with connect() as conn:
        ensure_schema(conn)
        absender.ensure_schema(conn)
        known = {row[0] for row in conn.execute("SELECT paperless_id FROM dokument")}
        current = {d.id for d in documents}
        if stale := sorted(known - current):  # in Paperless entfernt
            conn.execute("DELETE FROM dokument WHERE paperless_id = ANY(%s)", (stale,))
            conn.commit()
            print(f"Aus dem Index entfernt: {stale}")

        failed: list[int] = []
        for doc in documents:
            if doc.id in known and not args.alle:
                continue
            start = time.time()
            indexer.lock(conn)   # nie gleichzeitig mit dem Import-Dienst der App
            try:
                if not args.alle and indexer.is_indexed(conn, doc.id):
                    continue   # die App war schneller
                brief, chunks = indexer.index_document(conn, router, doc, client=client)
            except Exception as exc:   # ein Dokument, das sich nicht auswerten laesst, haelt die anderen nicht auf
                conn.rollback()
                failed.append(doc.id)
                print(f"[{doc.id}] nicht ausgewertet: {str(exc)[:160]}", flush=True)
                continue
            finally:
                indexer.unlock(conn)
            print(f"[{doc.id}] {brief.datum} | {brief.kategorie} | {brief.absender} | "
                  f"{brief.titel} | {chunks} Abschnitte | {time.time() - start:.0f} s", flush=True)
        if failed:
            print(f"Nicht ausgewertet: {failed}. Ein neuer Lauf versucht sie noch einmal.")


if __name__ == "__main__":
    main()
