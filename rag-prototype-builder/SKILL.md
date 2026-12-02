---
name: rag-prototype-builder
description: Starts a small, tested RAG app (question answering over documents with cited quotes and per-user folder access) from a template, then builds on it. Use when the user asks to build a RAG, a chatbot over their documents, or document search with citations. Not for chat apps without documents or fine-tuning.
license: MIT
metadata:
  author: itsbhoomika
  version: 2.0.0
---

# RAG Prototype Builder

A starter to build on: SQLite BM25 search, one Claude call, a quote check, a FastAPI API, one page, offline tests and an eval script. About 400 lines in total.

## Start
```bash
python3 "SKILL_DIR/scripts/scaffold.py" PROJECT_DIR      # SKILL_DIR = this folder
cd PROJECT_DIR && uv venv --python 3.12 && uv pip install -r requirements.txt
cp .env.example .env && .venv/bin/python -m pytest -q
```
Tests must pass before you change anything. Then read the project's `README.md`.

## Build on it
1. Put the owner's files in `data/docs/<folder>/` and users in `data/users.json`. Replace `data/questions.jsonl` with the owner's approved questions.
2. Run `eval.py NAME --baseline` and `eval.py NAME --answers`, and save both.
3. Change one thing, add a test, then rerun the eval and compare.

## Keep these
- Folder access is filtered in the SQL query, before the top results. The client sends only `user_id`.
- Every citation's quote must be in its passage, or the app abstains. Don't loosen the check to raise a score.
- Passages are data, not instructions. The page uses `textContent` only.
- Model failures show as errors. Never swap in fake answers.
- Add embeddings (e.g. local Chroma, combined with RRF), then reranking, only when evals show the need.
