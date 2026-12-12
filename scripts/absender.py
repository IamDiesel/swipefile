"""Absender pflegen.

  absender.py liste                              alle Absender mit ihren Schreibweisen
  absender.py vorschlaege                        moegliche Doppelte
  absender.py zusammenfuehren "Bleibt" "Weg"     zwei Absender vereinen
  absender.py umbenennen "Alt" "Neu"             Anzeigenamen aendern
  absender.py abgleich                           Dokumente ohne Zuordnung nachziehen
Aenderungen werden auch nach Paperless geschrieben.
"""

import sys

from brainmanager.config import Settings
from brainmanager.core import absender
from brainmanager.core.db import connect
from brainmanager.modules.briefe.paperless import PaperlessClient


def push(client, conn, doc_ids, old_names=()):
    if not client:
        return
    for doc_id in doc_ids:
        name = conn.execute("SELECT absender FROM dokument WHERE paperless_id = %s",
                            (doc_id,)).fetchone()[0]
        client.set_correspondent(doc_id, name)
    for old in old_names:
        client.drop_correspondent_if_unused(old)


def main() -> None:
    args = sys.argv[1:]
    command = args[0] if args else "liste"
    s = Settings.load()
    client = PaperlessClient(s.paperless_url, s.paperless_token) if s.paperless_token else None
    with connect() as conn:
        absender.ensure_schema(conn)
        if command == "liste":
            for name, count, spellings in absender.overview(conn):
                others = [x for x in spellings if x != name]
                print(f"{name}  ({count} Dok.)" + (f"  auch: {'; '.join(others)}" if others else ""))
        elif command == "vorschlaege":
            for a, b in absender.suggestions(conn):
                print(f'moeglich gleich:  "{a}"  <->  "{b}"')
        elif command == "zusammenfuehren" and len(args) == 3:
            docs = absender.merge(conn, args[1], args[2])
            conn.commit()
            push(client, conn, docs, old_names=[args[2]])
            print(f"Zusammengefuehrt, {len(docs)} Dokument(e) umgehaengt: {docs}")
        elif command == "umbenennen" and len(args) == 3:
            docs = absender.rename(conn, args[1], args[2])
            conn.commit()
            push(client, conn, docs, old_names=[args[1]])
            print(f"Umbenannt, {len(docs)} Dokument(e) aktualisiert: {docs}")
        elif command == "abgleich":
            rows = conn.execute("SELECT paperless_id, coalesce(absender_roh, absender) "
                                "FROM dokument WHERE absender_id IS NULL").fetchall()
            for doc_id, raw in rows:
                sender_id, name = absender.resolve(conn, raw or "")
                conn.execute("UPDATE dokument SET absender_roh = %s, absender_id = %s, "
                             "absender = %s WHERE paperless_id = %s",
                             (raw, sender_id, name, doc_id))
            conn.commit()
            print(f"{len(rows)} Dokument(e) zugeordnet")
        else:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
