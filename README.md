# rag-prototype-builder: a skill that builds a reliable RAG POC

A Claude Code skill that starts a small, tested RAG app and lets you build on it.

**What you get:** heading-aware chunking with overlap, SQLite BM25 search with per-user folder access (Chroma hybrid ready, off by default), one Claude call, a check that every cited quote really is in its source, a FastAPI API, a reader page (answer on the left, cited source highlighted on the right, planted instructions flagged), offline tests and an eval script: retrieval hit@k, recall@k and MRR, plus correctness, faithfulness and citation support graded by a Gemini judge, and prompt-injection checks.

## Install
```bash
cp -R rag-prototype-builder ~/.claude/skills/
```
Then ask Claude Code: "build a RAG over my documents".

## Try the template directly
```bash
python3 rag-prototype-builder/scripts/scaffold.py ~/my-rag
cd ~/my-rag && uv venv --python 3.12 && uv pip install -r requirements.txt
cp .env.example .env && .venv/bin/python -m pytest -q
```

## Layout
- `rag-prototype-builder/SKILL.md`: what Claude reads
- `rag-prototype-builder/scripts/scaffold.py`: copies the template
- `rag-prototype-builder/template/`: the app, with fictional sample data

MIT licence.
