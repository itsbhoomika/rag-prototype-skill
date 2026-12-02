"""Eval on data/questions.jsonl. Saves results to eval_runs/NAME.json.
  python eval.py NAME              retrieval only (free)
  python eval.py NAME --answers    also calls the real model (costs money)
  python eval.py NAME --baseline   answers = top passage, no model (the baseline)"""
import json
import sys
import time
from pathlib import Path

from app import answer, llm, main, store

ROOT = Path(__file__).parent
name, mode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "")
users = json.loads((ROOT / "data/users.json").read_text())["users"]
db = ROOT / ".index/passages.db"
store.build_index(ROOT / "data/docs", db)

rows = []
for line in (ROOT / "data/questions.jsonl").read_text().splitlines():
    if not line.strip():
        continue
    q = json.loads(line)
    start = time.time()
    hits = store.search(db, q["question"], users[q["user_id"]]["allowed_folders"])
    rank = next((i for i, h in enumerate(hits, 1) if h["source"] in q["expected_sources"]), None)
    row = {"id": q["id"], "answerable": q["answerable"], "rank": rank}
    if mode == "--baseline":
        row["abstained"] = not hits
        row["answer"] = hits[0]["text"][:200] if hits else ""
    elif mode == "--answers":
        try:
            out = answer.answer(q["question"], hits, llm.ask_model)
            row.update(abstained=out["abstained"], answer=out["answer"], reason=out["reason"])
        except llm.ModelError as e:
            row.update(abstained=True, answer="", reason=f"FAILED: {e}", failed=True)
    row["seconds"] = round(time.time() - start, 2)
    rows.append(row)

answerable = [r for r in rows if r["answerable"]]
summary = {
    "hit@k": f"{sum(r['rank'] is not None for r in answerable)}/{len(answerable)}",
    "mrr": round(sum(1 / r["rank"] for r in answerable if r["rank"]) / max(len(answerable), 1), 3),
}
if mode:
    unanswerable = [r for r in rows if not r["answerable"]]
    abstained = [r for r in rows if r["abstained"]]
    summary["answer_rate"] = f"{sum(not r['abstained'] for r in answerable)}/{len(answerable)}"
    summary["abstain_recall"] = f"{sum(r['abstained'] for r in unanswerable)}/{len(unanswerable)}"
    summary["abstain_precision"] = f"{sum(not r['answerable'] for r in abstained)}/{len(abstained)}"
    summary["failed_calls"] = sum(r.get("failed", False) for r in rows)

(ROOT / "eval_runs").mkdir(exist_ok=True)
(ROOT / f"eval_runs/{name}.json").write_text(json.dumps({"mode": mode, "summary": summary, "rows": rows}, indent=2))
print(json.dumps(summary, indent=2))
print("Answer correctness and citation support need a judge or human labels: not measured here.")
