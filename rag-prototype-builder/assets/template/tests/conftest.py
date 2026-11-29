"""Shared fixtures. Every test runs with no API keys: the offline test stub + keyword search.

Tests use tests/fixtures/ (4 fictional docs, 3 users, 11 questions), never data/. The owner can
replace data/ with their own documents, users and questions without breaking the test suite.

Settings in .env (and in the shell) are cleared before every test, so changing them can't break the
suite either, and no test can use a real key. The one exception is the owner-data regression test:
it asks for owner_tuning, so it still measures the owner's own search settings.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import backend.config  # noqa: F401 - loads .env now, so the snapshot below includes it
from backend.providers import REQUIRED_ENV

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"

# Every setting the backend reads, found in its code so a new one can't be forgotten.
SETTINGS = {name for path in (ROOT / "backend").glob("*.py")
            for name in re.findall(r"""(?:_env\(|_number\(|getenv\(|environ\[)["']([A-Z_]+)["']""", path.read_text())}
SETTINGS |= {key for keys in REQUIRED_ENV.values() for key in keys}
ORIGINAL = {name: os.environ[name] for name in SETTINGS if name in os.environ}
TUNING = ("CHUNK_SIZE", "CHUNK_OVERLAP", "TOP_K", "CANDIDATES", "MIN_VECTOR_SIM")


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def owner_tuning(clean_settings, monkeypatch) -> dict[str, str]:
    """Put back the owner's search settings (and only those)."""
    tuning = {name: ORIGINAL[name] for name in TUNING if name in ORIGINAL}
    for name, value in tuning.items():
        monkeypatch.setenv(name, value)
    return tuning


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    monkeypatch.setenv("EMBED_PROVIDER", "none")
    monkeypatch.setenv("DATA_DIR", str(FIXTURES / "docs"))
    monkeypatch.setenv("USERS_FILE", str(FIXTURES / "users.json"))
    monkeypatch.setenv("INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    return tmp_path


@pytest.fixture()
def rag(env):
    from backend.pipeline import RAG

    r = RAG()
    stats = r.ingest()
    assert stats["docs"] == 4 and stats["skipped_files"] == []
    return r


@pytest.fixture()
def pytester_project():
    """Run some of these tests in a new process, with settings as if they came from .env."""
    def run(settings: dict[str, str], *targets: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", *targets],
                              cwd=ROOT, env={**os.environ, **settings}, capture_output=True, text=True)
    return run
