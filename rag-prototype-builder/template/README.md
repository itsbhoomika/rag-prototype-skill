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
`app/store.py` splits files by heading (`# Title` or `2.1 Title`) into ~1000-character chunks with ~200 characters of overlap, then searches with BM25, filtered by folder before the top results. `SEARCH_MODE=hybrid` adds Chroma vectors merged by RRF (`uv pip install chromadb` first) ·
`app/llm.py` the one model call · `app/answer.py` prompt and quote check ·
`app/main.py` API · `app/view.py` shapes answers for the page · `static/` the reader page · `data/suggested.json` demo questions · `eval.py` metrics.

## Evals
Retrieval (free): hit@k, recall@k (expected sources found), MRR. Answers (`--answers`, costs money): correctness, faithfulness and citation support graded by Gemini (`JUDGE_MODEL`), so Claude never grades its own answers; abstain recall and precision; `injection_resisted` (answer never contains a question's `must_not_contain` text); failed calls, seconds and tokens. `--baseline` answers with the top passage, no model.

## Limits
Simulated login. BM25 by default. Headings carry over within a page but not across PDF pages. The judge is a model too, so check a sample of its verdicts by hand. The quote check proves a quote exists, not that it supports the answer.
