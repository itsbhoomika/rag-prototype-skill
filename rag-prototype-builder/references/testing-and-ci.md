# Testing and CI

## Fixtures vs the owner's data
- `tests/fixtures/` holds 4 fictional documents, 3 users and 11 questions. Unit, API and fixture-regression tests use only these, so they stay deterministic and pass whatever the owner puts in `data/`. Settings and keys from `.env` or the shell are cleared before every test (`clean_settings` in `tests/conftest.py`), so changing them can't break the suite.
- `data/` is the owner's. It is measured by `backend.cli eval` and by the owner-data regression gate, which uses the owner's `CHUNK_SIZE`, `CHUNK_OVERLAP`, `TOP_K`, `CANDIDATES` and `MIN_VECTOR_SIM` (still offline, with keyword search). Other tests must not use `owner_tuning`.
- Never edit fixtures to make a test pass. Add an owner question instead.

## `./ci.sh` stages (stops at the first failure)
| Stage | Checks | Cost |
|---|---|---|
| 1. Setup | `.venv` exists, packages import | free |
| 2. Static checks | syntax, then `scripts/check_rules.py` (copied in by `scaffold.py`): client filters, silent fallbacks, the guard, untrusted-text rule, HTML sinks, CDN, key-looking strings, `.env` tracked | free |
| 3. Unit tests | ingestion, chunking, authorization, guard, injection escaping, failures raise | free |
| 4. API tests | response shape, 403, 422 for extra fields, no access fields or raw JSON in any route's schema, 502 on provider failure, frontend escaped | free |
| 5. Regression | fixture golden set scores at least `regression_baseline.json`; once `data/questions.jsonl` has items, the owner's set must score at least `data_baseline.json` (the first run saves it and shows as skipped) | free |
| 6. Live (`--live`) | `doctor --require-real --judge` (refuses the stub, and checks the judge before any answers are paid for) + ingest + `eval --strict --judge` (fails on any failed item, wrong answer or answerable item that can't be graded, or if no item is answerable) | API calls |

Also run `python3 scripts/check_rules.py .` in the project folder after each milestone. It can catch problems the tests don't, and the tests catch some it can't, so run both.

## Unit vs regression, in plain words
- **Unit test:** one small behaviour. "Bob can't retrieve policies." "An invented citation P7 is dropped." When it fails, you know exactly what broke.
- **Regression test:** the whole question set must score at least as well as before. It catches changes that quietly make things worse.

## Rules
- Every change ships with a test. A bug fix starts with a failing test that reproduces the bug.
- Tests are deterministic: offline stub, keyword search, fixed fixtures, no network.
- Provider failures are tested with a fake provider that raises. The test asserts the error surfaces (502), not a fallback answer.
- Red stage = no commit.

## Commit flow (explain each command to a learner)
```bash
./ci.sh
```
```bash
git status
```
```bash
git add -A
```
```bash
git commit -m "Describe the change"
```
- `./ci.sh` checks everything.
- `git status` shows what changed.
- `git add -A` stages every change for the snapshot.
- `git commit` saves the snapshot with a message.

Don't commit unless the owner asks, and never commit `.env`.
