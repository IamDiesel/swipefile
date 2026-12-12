"""Prueft die lokale KI: Chat, Extraktion nach Schema, Embeddings.

Aufruf im Projektordner:  .venv\\Scripts\\python scripts\\check_local_ai.py
"""

import time

from brainmanager.ai.ollama import OllamaProvider
from brainmanager.config import Settings

BRIEF = """Stadtwerke Musterstadt GmbH, Postfach 12 34, 12345 Musterstadt
Musterstadt, 12.11.2026
Kundennummer 4711-0815
Jahresabrechnung Strom 2026
Sehr geehrter Herr Mustermann, aus Ihrer Jahresabrechnung ergibt sich eine
Nachzahlung von 187,43 EUR. Bitte ueberweisen Sie den Betrag bis zum 03.12.2026."""

SCHEMA = {
    "type": "object",
    "properties": {
        "absender": {"type": "string"},
        "dokumenttyp": {"type": "string"},
        "datum": {"type": "string", "description": "JJJJ-MM-TT"},
        "betrag_eur": {"type": "number"},
        "frist": {"type": "string", "description": "JJJJ-MM-TT oder leer"},
        "aufgabe": {"type": "string"},
    },
    "required": ["absender", "dokumenttyp", "datum", "betrag_eur", "frist", "aufgabe"],
}


def main() -> None:
    s = Settings.load()
    ai = OllamaProvider(s.ollama_url, s.ollama_chat_model, s.ollama_embed_model)
    print("Ollama erreichbar:", ai.available())

    start = time.time()
    print("Chat:", ai.chat("Antworte mit einem kurzen deutschen Satz: Was ist ein Archiv?"))
    print(f"  ({time.time() - start:.1f} s)")

    start = time.time()
    print("Extraktion:", ai.extract(
        BRIEF, SCHEMA,
        instruction="Extrahiere die Felder aus dem deutschen Brief. Antworte nur mit JSON."))
    print(f"  ({time.time() - start:.1f} s)")

    vectors = ai.embed(["Stromrechnung", "Nachzahlung Energie", "Gartenzaun"])
    print("Embeddings:", len(vectors), "Vektoren, Dimension", len(vectors[0]))


if __name__ == "__main__":
    main()
