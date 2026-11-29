# Changelog

## 1.3.2 (2026-11-29)
Fixes from the first live run, and from checking setup on other laptops. The code bugs were reproduced with failing tests first.

**Behaviour changes:** answers that abstain show a fixed reason. `eval` refuses an unanswerable question that has an `expected_answer` (use `note`). Package versions are pinned. Each live check makes one more small call, to the judge.
- Keys: only the project's own `.env` is loaded. Before, a project without one could load another project's keys from a parent folder. Bad provider, model and number settings are named, but their values are hidden. `doctor` removes keys from errors, and the rule checker recognises keys that start with `AQ.`.
- Live check: `doctor --judge` checks the judge before any answers are paid for.
- Sample question q10 (the planted instruction) was marked unanswerable, though the catalog answers it. In the live run, the model gave a correct, safe answer and was marked as failing. It is now answerable. That changes the offline baseline: `mrr` 1.0 to 0.917, `citation_hit` 0.714 to 0.625 and `abstain_recall` 0.5 to 0.667. Search, and the stub's answers to the other questions, did not change.
- Abstentions no longer show the model's own reason, which wasn't cited or checked.
- Setup: `uv pip install` now uses `--python .venv`. Without it, packages could be installed into another Python (if `UV_PYTHON` was set) or another active environment.
- Any laptop: exact package versions for Python 3.10 and later (`requirements.in` holds the ranges). The rule checker works without git, text files are always read as UTF-8, and commands use `python3` and the full path to the skill. GitHub tests run on Linux and macOS. Windows needs WSL, which is untested.

## 1.3.1 (2026-11-29)
Fixes from a second accuracy review. The code bugs were reproduced with failing tests first.

**Behaviour changes:** text files that aren't UTF-8 are now skipped and reported. The guard's number checks changed. Files in hidden folders are no longer indexed. Re-ingest existing projects and re-run your evals.
- Separate judge: setting `JUDGE_PROVIDER` / `JUDGE_MODEL`, as the docs say to, made the unit tests fail, so `./ci.sh --live` never reached the live check. `LOG_QUESTIONS=1` and `SHOW_UNSEARCHED_FOLDERS=0` also broke CI. Tests now ignore settings and keys from `.env` and the shell. The owner-data regression check still uses the owner's search settings.
- Live check: `--strict --judge` fails if no item is answerable. `dev/scripts/test_template.sh` now runs CI with each common setting changed, and all of `--live` with a separate judge against a local fake model.
- Loading: HTML table cells and blocks no longer run together. Non-UTF-8 text is reported, not garbled. Byte order marks, other CSV separators and extra CSV values are handled. Hidden folders are ignored.
- Guard: "1,5" no longer matches "15". Minus signs, percent signs and million/billion must match. "1" matches "one", and longer number words work. A missing space after a full stop no longer hides an uncited sentence.
- Escaping: also covers common lookalike passage tags.
- Access: `tests/test_api.py` checks every route's generated schema for access fields, aliases and raw JSON. `check_rules.py` also catches raw request input, access-like aliases, and filters or masks edited by item assignment. It no longer flags errors that only mention a setting. Its description now says what it can't see.
- Docs: added the remaining limits for units, separators, list introductions, nested JSON, HTML tables and lookalike tags.

## 1.3.0 (2026-11-29)
Fixes from an accuracy review. Each code bug was reproduced with a failing test first (`tests/test_review_fixes.py` and `dev/tests/`).

**Behaviour changes:** answers with an uncited sentence now abstain, and `./ci.sh --live` makes extra judge calls. Re-run your evals before comparing with older runs. Re-ingest existing projects to get the file-loading fixes.
- Rule checker: it now reads the code's structure, not its text. It catches access fields of any type (and in route parameters), a bypassed access mask, a guard left only in a comment, disabled guard checks, stub fallbacks however the `except` is written, prefixed OpenAI keys, a lost "untrusted" rule, missing passage escaping, and code it can't parse. The docs no longer say a pass is proof, or that it detects extra services.
- Guard: every sentence needs an inline citation, and its numbers must be in the passages it cites. Number words are checked too. `[P1, P2]` no longer causes a false abstention. Extreme JSON abstains instead of crashing. Its limits are listed in `generation-and-guardrails.md`.
- Live check: `./ci.sh --live` now runs `--judge`, as the docs already said. `--strict --judge` fails if an answerable item has no `expected_answer`.
- Escaping: opening and closing passage tags are escaped in any case or spacing, and so are source paths.
- Ingestion: table rows are never split, JSON objects keep every list and field, and files or PDF pages with no text are reported. Skipped heading levels and `#` lines in code blocks are handled. Overlap no longer pushes chunks over `CHUNK_SIZE`, and splitting a long sentence no longer puts text out of order.
- Search: the keyword tokenizer supports accents, combining marks, Chinese and Japanese.
- Models: the new `llm_served` field (API, UI and trace), and `llms_served` / `judges_served` in eval runs, record which model really ran. `self_graded` uses them too. Defaults: `gpt-4.1-mini` -> `gpt-6-luna`, `gemini-3.5-flash` -> `gemini-3.6-flash` (checked against the docs, not with live calls). `doctor` lists the Azure deployment variables.
- Settings: `CLAUDE_EFFORT` is now `ANSWER_EFFORT`. Claude Code sets `CLAUDE_EFFORT` in its sessions, which overrode `.env` and could change eval results. Rename it in `.env` if you move an existing project to this code.
- Docs: corrected the access claims (Python and Supabase), HNSW advice, Gemini vector size, milestone numbers, index contents and trace contents. Removed a dead link. Path C now covers projects not built from this template.

## 1.2.0 (2026-11-27)
Fixes from a second review, each with a test:
- The judge graded its own answers: `eval --judge` now uses `JUDGE_PROVIDER` / `JUDGE_MODEL`; if they are blank the run is printed and saved as `self_graded`.
- The delta column compared with whichever run was last: `eval --compare LABEL` compares with a named run and fails if it doesn't exist.
- Generated projects only had a weaker grep copy of the rules: `scaffold.py` now copies `check_rules.py` in and `./ci.sh` runs it.
- Privacy: a 502 sends only the error type to the browser (full details go to the server log), and traces keep a hash of the question unless `LOG_QUESTIONS=1`.
- Reader UI: the answer on the left, its sources on the right rebuilt from the retrieved chunks in document order (gaps marked "not retrieved"), the cited passage highlighted. Markers move keyboard focus to the passage; on a phone the sources open as a bottom sheet. Designed states for welcome, loading, no answer, error, test mode, server down and nothing indexed. Checked in Chrome: contrast at least 4.7:1 in light and dark mode. Still one page, no CDN, `textContent` only.
- New response fields for the UI, each tested: `searched_folders`, `unsearched_folders` (hide with `SHOW_UNSEARCHED_FOLDERS=0`), `numbers_checked`, chunk `doc_id` and `position`, and `ignored_instructions` from a new heuristic `find_instructions()` that flags passages talking to the model. Flagged passages are shown, never silently dropped.
- The offline stub no longer starts its answer with the markdown heading path.

## 1.1.0 (2026-11-26)
Fixes from an independent review, each reproduced first:
- `--no-sample` projects failed CI (13 errors): tests now use `tests/fixtures/`; the scaffold copies fixtures into `data/` only for the sample path. Owner questions get their own regression gate (`tests/data_baseline.json`).
- `./ci.sh --live` passed with the offline stub and 4 failed items: live now runs `doctor --require-real` and `eval --strict`.
- The guard crashed on wrong-shape JSON and accepted invented numbers that cited a real passage: it now checks shape and that every number appears in a cited passage.
- `judge_accuracy` ignored abstentions: an abstention on an answerable question now counts as incorrect.
- Wording: the access mask's exact guarantee (dense scores everything then masks; BM25 statistics are corpus-wide) and simulated identity are stated in code, docs and UI.
- Gemini default `gemini-2.5-flash` (deprecated) -> `gemini-3.5-flash`.
- SKILL.md reorganised into three paths (sample, new build, improve); body 1,614 -> about 1,240 words. Access rules and a small golden set moved into M1. Plan approval can be given in chat. `project-manager` agent made optional and cut from 491 to 200 words.

Versions match `metadata.version` in `rag-prototype-builder/SKILL.md`.

## 1.0.0 (2026-11-26)
- First release: SKILL.md workflow with validation gates, 12 reference files, `scaffold.py`, `check_rules.py`.
- Bundled template: the tested FastAPI + one-page RAG prototype (26 offline tests, local CI).
- Next.js + Supabase pgvector variant notes and schema (schema not yet run against a live database).
- Repo tooling: guide-based validator, packager, template functional test, triggering tests.
