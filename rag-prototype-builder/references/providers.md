# Providers

All settings live in `.env`. The owner fills it in from `.env.example`. Never read, print or ask for key values.

## LLM (`LLM_PROVIDER`)
| Provider | Default model (`LLM_MODEL` overrides) | Needs |
|---|---|---|
| `anthropic` | `claude-opus-5-5` | `ANTHROPIC_API_KEY` |
| `openai` | `gpt-6-luna` (OpenAI shuts down the `gpt-4.1-mini-2025-04-14` snapshot on 2027-01-14 and recommends this) | `OPENAI_API_KEY` |
| `azure` | the deployment name | `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` |
| `gemini` | `gemini-3.6-flash` (requests for 3.5-flash now go here. Called through the OpenAI-compatible endpoint, whose docs don't name this model, so run `doctor` first) | `GEMINI_API_KEY` |
| `ollama` | `llama3.2:3b` | a local Ollama at `OLLAMA_BASE_URL` |
| `offline` | `extractive-stub` | nothing. A **test stub**, labelled `llm_is_test_stub: true` in the API, CLI and UI |

Model names checked on 2026-11-29 against the provider docs, not with live calls. They change. Run `doctor` at the start of a session and set `LLM_MODEL` to what the key allows.

### Claude specifics
- `ANSWER_EFFORT` (renamed from `CLAUDE_EFFORT` in 1.3.0, because Claude Code sets that variable itself and it overrode `.env`) (`low` / `medium` / `high`) trades speed for care. `low` is fine for short cited answers.
- `CLAUDE_FALLBACKS=1` sends the server-side refusal-fallback beta. Set it to `0` if a proxy rejects that beta, or if every answer must come from the configured model. When a fallback answers, `llm_served` names it.
- A `refusal` stop reason raises `LLMRefusal`. The pipeline turns it into an abstention.

## Embeddings (`EMBED_PROVIDER`)
| Provider | Default model | Notes |
|---|---|---|
| `none` | — | BM25 only. The default, and an explicit choice |
| `openai` | `text-embedding-3-small` | |
| `azure` | the deployment | `AZURE_OPENAI_EMBED_DEPLOYMENT` |
| `gemini` | `gemini-embedding-001` | returns 3,072 dimensions by default, which is fine for this template |
| `ollama` | `nomic-embed-text` | local |
| `local` | `BAAI/bge-small-en-v1.5` | needs `sentence-transformers` (about 1 GB download, so ask before installing) |

Changing the embedder requires re-running ingest. The index refuses mismatched vectors.

## Doctor
```bash
.venv/bin/python -m backend.cli doctor
```
`doctor` reports each provider env var (including the Azure deployment names) as set or not set, never its value. It checks every setting first. If a provider, model or number setting is wrong, it names the setting and hides the value, in case it's a key on the wrong line. Then it makes one tiny live call to the LLM, and to the embedder if one is on, and prints success or the error with keys removed. `doctor --judge` also checks the judge. Key detection matches common patterns, so it can miss some keys.

Only the `.env` in the project folder is read, never one in a parent folder. Variables already set in the shell override it.

## The offline stub
The stub exists so tests and CI run deterministically with no keys. It picks the passage with the most question-word overlap and quotes that passage's first sentence, with a citation. If the overlap is weak, it abstains.

It is never a fallback. If a real provider fails, the request fails with 502. Switching to `offline` is something the owner does explicitly in `.env`.
