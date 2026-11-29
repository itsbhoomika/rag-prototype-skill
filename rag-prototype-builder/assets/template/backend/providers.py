"""LLM and embedding adapters. Pick with LLM_PROVIDER / EMBED_PROVIDER.

Two SDKs cover every provider:
- anthropic SDK  -> Claude
- openai SDK     -> OpenAI, Azure OpenAI, Gemini (OpenAI-compatible endpoint), Ollama
SDKs are imported lazily so you only install what you use.
"""
from __future__ import annotations

import json
import os
import re

import numpy as np

from .config import Settings

DEFAULT_LLM = {
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-6-luna",          # OpenAI's replacement for gpt-4.1-mini; or set LLM_MODEL
    "azure": "",                      # uses AZURE_OPENAI_DEPLOYMENT
    "gemini": "gemini-3.6-flash",     # requests for 3.5-flash now go here; check with doctor
    "ollama": "llama3.2:3b",
    "offline": "extractive-stub",
}
DEFAULT_EMBED = {
    "openai": "text-embedding-3-small",
    "azure": "",                      # uses AZURE_OPENAI_EMBED_DEPLOYMENT
    "gemini": "gemini-embedding-001",
    "ollama": "nomic-embed-text",
    "local": "BAAI/bge-small-en-v1.5",
    "none": "",
}
GEMINI_OPENAI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Which env vars each provider needs (doctor reports set / not set, never values).
REQUIRED_ENV = {
    "anthropic": ["ANTHROPIC_API_KEY"],
    "openai": ["OPENAI_API_KEY"],
    "azure": ["AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT",
              "AZURE_OPENAI_EMBED_DEPLOYMENT"],
    "gemini": ["GEMINI_API_KEY"],
    "ollama": [],
    "offline": [],
    "local": [],
    "none": [],
}


# Looks like an API key: a known prefix, or one long unbroken run of letters and digits.
KEY_SHAPE = re.compile(r"sk-[\w-]{16,}|AIza[\w-]{30,}|AQ\.[\w.-]{20,}|[A-Za-z0-9]{32,}", re.I)


def hide_keys(text: str) -> str:
    """Remove anything that is, or looks like, an API key before text is shown."""
    for name, value in os.environ.items():
        if name.endswith("_API_KEY") and value:
            text = text.replace(value, "[hidden]")
    return KEY_SHAPE.sub("[hidden]", text)


def _provider(setting: str, value: str, options: dict) -> str:
    if value not in options:  # never show the value: it could be a key pasted on the wrong line
        raise ValueError(f"{setting} isn't a supported provider (its value is hidden). Options: {', '.join(options)}")
    return value


def _model(setting: str, value: str) -> str:
    if hide_keys(value) != value:
        raise ValueError(f"{setting} looks like an API key (its value is hidden). Keys go on the *_API_KEY lines in .env.")
    return value


class LLMRefusal(RuntimeError):
    pass


class Completion(str):
    """Model output, plus the model the provider says produced it ("provider:model").

    That can differ from the configured model: an alias, a provider redirect, or Claude's refusal
    fallback. It travels with the text, so concurrent requests can't mix it up."""

    served: str

    def __new__(cls, text: str, served: str) -> "Completion":
        out = super().__new__(cls, text)
        out.served = served
        return out


# ---------------------------------------------------------------- clients
def _openai_compatible(provider: str):
    from openai import AzureOpenAI, OpenAI

    if provider == "openai":
        return OpenAI()
    if provider == "gemini":
        return OpenAI(api_key=os.environ["GEMINI_API_KEY"], base_url=GEMINI_OPENAI_BASE)
    if provider == "ollama":
        return OpenAI(api_key="ollama", base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"))
    if provider == "azure":
        return AzureOpenAI(
            api_key=os.environ["AZURE_OPENAI_API_KEY"],
            azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
            api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        )
    raise ValueError(f"not an OpenAI-compatible provider: {provider}")


# ---------------------------------------------------------------- LLMs
class LLM:
    def __init__(self, settings: Settings, role: str = "LLM"):  # role names the settings in errors: LLM or JUDGE
        self.provider = _provider(f"{role}_PROVIDER", settings.llm_provider, DEFAULT_LLM)
        self.model = settings.llm_model or DEFAULT_LLM[self.provider]
        if self.provider == "azure":
            self.model = settings.llm_model or os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
        _model(f"{role}_MODEL (or the Azure deployment)" if self.provider == "azure" else f"{role}_MODEL", self.model)
        self.settings = settings
        self._client = None

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}"

    def complete(self, system: str, user: str) -> Completion:
        if self.provider == "offline":
            return Completion(_offline_answer(user), self.name)
        if self.provider == "anthropic":
            return self._anthropic(system, user)
        if self._client is None:
            self._client = _openai_compatible(self.provider)
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        )
        return Completion(resp.choices[0].message.content or "", f"{self.provider}:{resp.model}")

    def _anthropic(self, system: str, user: str) -> Completion:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic()
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": self.settings.claude_effort},
        )
        if self.settings.claude_fallbacks:
            # Server-side refusal fallback: the API re-runs a declined request on a fallback model.
            # resp.model names the model that answered; it is recorded as llm_served.
            # Turn off with CLAUDE_FALLBACKS=0 (e.g. behind a proxy that rejects beta fields).
            resp = self._client.beta.messages.create(
                **kwargs, betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"}
            )
        else:
            resp = self._client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise LLMRefusal("model declined the request")
        text = "".join(block.text for block in resp.content if block.type == "text")
        return Completion(text, f"{self.provider}:{resp.model}")


def _offline_answer(user_prompt: str) -> str:
    """Deterministic stand-in so the pipeline and tests run with no keys.

    Picks the passage with the most question-word overlap and quotes its first
    sentence. Abstains when overlap is weak. Not a quality signal.
    """
    question = user_prompt.rsplit("Question:", 1)[-1]
    q_words = {w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 3}
    best, best_score = None, 0.0
    for label, body in re.findall(r'<passage id="(P\d+)"[^>]*>\n(.*?)\n</passage>', user_prompt, re.S):
        words = set(re.findall(r"[a-z0-9]+", body.lower()))
        score = len(q_words & words) / max(len(q_words), 1)
        if score > best_score:
            best, best_score = (label, body), score
    if not best or best_score < 0.5:
        return json.dumps({"answer": "", "citations": [], "abstain": True, "reason": "offline stub: weak overlap"})
    label, body = best
    lines = body.split("\n")
    if len(lines) > 1 and not re.search(r"[.!?:;]", lines[0]):  # skip a markdown heading-path line
        body = "\n".join(lines[1:])
    first =re.split(r"(?<=[.!?])\s+", " ".join(body.split()))[0][:300]
    return json.dumps({"answer": f"{first} [{label}]", "citations": [label], "abstain": False, "reason": ""})


# ---------------------------------------------------------------- embeddings
class Embedder:
    def __init__(self, settings: Settings):
        self.provider = _provider("EMBED_PROVIDER", settings.embed_provider, DEFAULT_EMBED)
        self.model = settings.embed_model or DEFAULT_EMBED[self.provider]
        if self.provider == "azure":
            self.model = settings.embed_model or os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT", "")
        _model("EMBED_MODEL", self.model)
        self._client = None

    @property
    def enabled(self) -> bool:
        return self.provider != "none"

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}" if self.enabled else "none"

    def embed(self, texts: list[str], batch_size: int = 64) -> np.ndarray:
        if not self.enabled:
            raise RuntimeError("embeddings disabled (EMBED_PROVIDER=none)")
        if self.provider == "local":
            from sentence_transformers import SentenceTransformer

            if self._client is None:
                self._client = SentenceTransformer(self.model)
            vecs = self._client.encode(texts, batch_size=batch_size, normalize_embeddings=True)
            return np.asarray(vecs, dtype=np.float32)
        if self._client is None:
            self._client = _openai_compatible(self.provider)
        out: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            resp = self._client.embeddings.create(model=self.model, input=texts[i : i + batch_size])
            out.extend(d.embedding for d in resp.data)
        vecs = np.asarray(out, dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / np.maximum(norms, 1e-12)
