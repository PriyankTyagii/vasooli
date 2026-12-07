"""Paths, settings and the SIE model choices, read from the environment and .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INBOX = DATA / "inbox"
OUT = ROOT / "out"

SERVERLESS_URL = "https://api.superlinked.com"

# One model per job. Every one can be overridden with an env var of the same name.
DEFAULT_MODELS = {
    # Cross-encoder that ranks customers against a messy reference (multilingual).
    "SIE_MODEL_RERANK": "BAAI/bge-reranker-v2-m3",
    # Decide model: what does the sender want?
    "SIE_MODEL_DECIDE": "convaiinnovations/laya-multilingual",
    # Zero-shot classifier used if the Decide call fails.
    "SIE_MODEL_CLASSIFY": "knowledgator/gliclass-multilang-mini",
    # Entity extraction: amounts, cheque numbers, invoice numbers, dates, names.
    "SIE_MODEL_EXTRACT": "urchade/gliner_multi-v2.1",
    # Handwritten / photographed documents.
    "SIE_MODEL_OCR": "zai-org/GLM-OCR",
    # Born-digital PDFs.
    "SIE_MODEL_PDF": "docling",
    # Speech to text for voice notes.
    "SIE_MODEL_ASR": "openai/whisper-large-v3-turbo",
    # Safety check on every outgoing reply.
    "SIE_MODEL_GUARD": "Qwen/Qwen3Guard-Gen-4B",
}


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader so the project needs no third-party packages."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


@dataclass
class Settings:
    api_key: str | None
    base_url: str
    models: dict[str, str] = field(default_factory=dict)
    offline: bool = False

    @property
    def live(self) -> bool:
        return bool(self.api_key) and not self.offline

    def model(self, name: str) -> str:
        return self.models[name]


def get_settings(offline: bool = False) -> Settings:
    load_dotenv()
    models = {k: os.environ.get(k, v) for k, v in DEFAULT_MODELS.items()}
    return Settings(
        api_key=os.environ.get("SIE_API_KEY") or None,
        base_url=(os.environ.get("SIE_BASE_URL") or SERVERLESS_URL).rstrip("/"),
        models=models,
        offline=offline,
    )
