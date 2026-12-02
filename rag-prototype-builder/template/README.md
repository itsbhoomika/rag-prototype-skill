# Document Q&A (RAG starter)

Ask questions about the files in `data/docs/`. Each top-level folder is an access group; `data/users.json` says who sees which. Answers must quote the passages they cite, or the app says it can't answer.

## Run
```bash
uv venv --python 3.12 && uv pip install -r requirements.txt
cp .env.example .env              # add your key in .env
.venv/bin/python -m pytest -q     # offline tests, no key needed
.venv/bin/uvicorn app.main:app    # http://127.0.0.1:8000
.venv/bin/python eval.py dev-1 --baseline
```

## How it works
`app/store.py` SQLite BM25 search, filtered by folder before the top results ·
`app/llm.py` the one model call · `app/answer.py` prompt and quote check ·
`app/main.py` API · `static/index.html` the page · `eval.py` metrics.

## Limits
Simulated login. Keyword search only (add embeddings if evals show misses). The quote check proves a quote exists, not that it supports the answer.
