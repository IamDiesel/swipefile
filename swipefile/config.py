"""Konfiguration aus Umgebungsvariablen bzw. der Datei .env im Projektordner."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def load_env_file(path: Path) -> None:
    """Liest KEY=VALUE-Zeilen; bereits gesetzte Variablen haben Vorrang."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    ai_mode: str
    ollama_url: str
    ollama_chat_model: str
    ollama_embed_model: str
    anthropic_api_key: str
    claude_model: str
    scanner_host: str
    paperless_url: str
    paperless_token: str

    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        load_env_file(env_file or Path.cwd() / ".env")
        env = os.environ.get
        return cls(
            data_dir=Path(env("BM_DATA_DIR", "D:/BrainManager/data")),
            ai_mode=env("BM_AI_MODE", "local"),
            ollama_url=env("OLLAMA_URL", "http://localhost:11434"),
            ollama_chat_model=env("OLLAMA_CHAT_MODEL", "qwen3.5:4b"),
            ollama_embed_model=env("OLLAMA_EMBED_MODEL", "bge-m3"),
            anthropic_api_key=env("ANTHROPIC_API_KEY", ""),
            claude_model=env("CLAUDE_MODEL", "claude-sonnet-5-5"),
            scanner_host=env("BM_SCANNER_HOST", "BRW10B1DFD3BEAD"),
            paperless_url=env("PAPERLESS_API_URL", "http://localhost:8010"),
            paperless_token=env("PAPERLESS_API_TOKEN", ""),
        )
