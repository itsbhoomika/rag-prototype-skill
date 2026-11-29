"""All settings, read from environment variables (and .env if present)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # optional: keeps keys and settings in one git-ignored file
    from dotenv import load_dotenv

    # Only this project's .env. By default load_dotenv() also searches parent folders, which could
    # load another project's settings and keys.
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _number(name: str, default: str, kind=int):
    try:
        return kind(_env(name, default))
    except ValueError:  # the value could be a key pasted on the wrong line, so never show it
        raise ValueError(f"{name} must be a number (its value is hidden). Fix it in .env.") from None


@dataclass
class Settings:
    llm_provider: str        # anthropic | openai | azure | gemini | ollama | offline (explicit test stub)
    llm_model: str           # blank = provider default
    embed_provider: str      # none (keyword search only) | openai | azure | gemini | ollama | local
    embed_model: str
    chunk_size: int          # characters
    chunk_overlap: int
    top_k: int               # passages sent to the LLM
    candidates: int          # per-retriever candidates before fusion
    min_vector_sim: float    # relevance gate for vector search
    judge_provider: str      # eval --judge: blank = same provider as LLM_PROVIDER (flagged as self-graded)
    judge_model: str
    show_unsearched_folders: bool  # UI may name folders the user can't search (reveals they exist)
    log_questions: bool      # traces keep question text only when LOG_QUESTIONS=1 (otherwise a hash)
    claude_effort: str
    claude_fallbacks: bool
    data_dir: Path
    users_file: Path
    index_dir: Path
    log_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            llm_provider=_env("LLM_PROVIDER", "anthropic").lower(),
            llm_model=_env("LLM_MODEL", ""),
            embed_provider=_env("EMBED_PROVIDER", "none").lower(),
            embed_model=_env("EMBED_MODEL", ""),
            chunk_size=_number("CHUNK_SIZE", "1200"),
            chunk_overlap=_number("CHUNK_OVERLAP", "150"),
            top_k=_number("TOP_K", "6"),
            candidates=_number("CANDIDATES", "30"),
            min_vector_sim=_number("MIN_VECTOR_SIM", "0.25", float),
            judge_provider=_env("JUDGE_PROVIDER", "").lower(),
            judge_model=_env("JUDGE_MODEL", ""),
            log_questions=_env("LOG_QUESTIONS", "0") == "1",
            show_unsearched_folders=_env("SHOW_UNSEARCHED_FOLDERS", "1") == "1",
            claude_effort=_env("ANSWER_EFFORT", "low"),
            claude_fallbacks=_env("CLAUDE_FALLBACKS", "1") == "1",
            data_dir=Path(_env("DATA_DIR", "data/sample")),
            users_file=Path(_env("USERS_FILE", "data/users.json")),
            index_dir=Path(_env("INDEX_DIR", ".index")),
            log_dir=Path(_env("LOG_DIR", "logs")),
        )
