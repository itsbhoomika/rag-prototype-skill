"""Evaluation: run the golden questions, score them, save the run, compare with the previous run.

data/questions.jsonl, one object per line:
  {"id": "q1", "question": "...", "answerable": true, "user_id": "admin",
   "expected_sources": ["returns.md"],          # substrings of chunk ids
   "expected_answer": "30 days",                # answerable items only, used by --judge
   "note": "..."}                               # optional, for people; never scored
"""
from __future__ import annotations

import dataclasses
import json
import statistics
import time
from pathlib import Path

from .config import Settings
from .generate import parse_output
from .pipeline import RAG
from .providers import LLM

RUNS_DIR = Path("eval_runs")
JUDGE_SYSTEM = """You grade a RAG system's answer against an expected answer.
Return only JSON: {"correct": true|false, "why": "<one sentence>"}.
Correct means the answer states the same key facts as the expected answer and adds nothing that contradicts it."""


def _matches(chunk_id: str, expected: list[str]) -> bool:
    return any(e.lower() in chunk_id.lower() for e in expected)


def score_item(item: dict, r: dict) -> dict:
    expected = item.get("expected_sources", [])
    answerable = item.get("answerable", True)
    ids = [x["chunk_id"] for x in r["retrieved"]]
    first = next((i for i, cid in enumerate(ids, 1) if _matches(cid, expected)), None)
    return {
        "id": item.get("id"),
        "question": item["question"],
        "user_id": r["user_id"],
        "answerable": answerable,
        "abstained": r["abstained"],
        "reason": r["reason"],
        "answer": r["answer"],
        "llm_served": r["llm_served"],
        "hit": (first is not None) if answerable else None,
        "rr": (1 / first if first else 0.0) if answerable else None,
        "cited_expected": any(_matches(c["chunk_id"], expected) for c in r["citations"]) if answerable else None,
        "latency_ms": sum(r["timings"].values()),
    }


def summarize(rows: list[dict]) -> dict:
    ans = [r for r in rows if r["answerable"]]
    unans = [r for r in rows if not r["answerable"]]
    abstained = [r for r in rows if r["abstained"]]
    judged = [r["judge_correct"] for r in rows if r.get("judge_correct") is not None]
    lat = sorted(r["latency_ms"] for r in rows)

    def rate(xs):
        return round(sum(xs) / len(xs), 3) if xs else None

    return {
        "n": len(rows),
        "n_answerable": len(ans),
        "hit@k": rate([r["hit"] for r in ans]),
        "mrr": rate([r["rr"] for r in ans]),
        "citation_hit": rate([r["cited_expected"] for r in ans]),
        "abstain_recall": rate([r["abstained"] for r in unans]),
        "abstain_precision": rate([not r["answerable"] for r in abstained]),
        "judge_accuracy": rate(judged),
        "latency_p50_ms": round(statistics.median(lat), 1) if lat else None,
    }


def judge_row(row: dict, item: dict, llm) -> None:
    """Grade an answerable item against expected_answer. An abstention on an answerable
    question counts as incorrect (no model call), so judge_accuracy is "correct answers out of
    answerable questions", not "correct out of the ones it chose to answer"."""
    if not (row["answerable"] and item.get("expected_answer")):
        return
    if row["abstained"]:
        row["judge_correct"] = False
        return
    prompt = f"Question: {item['question']}\nExpected: {item['expected_answer']}\nSystem: {row['answer']}"
    raw = llm.complete(JUDGE_SYSTEM, prompt)
    row["judge_served"] = getattr(raw, "served", "")
    verdict = parse_output(raw)
    if not isinstance(verdict, dict) or not isinstance(verdict.get("correct"), bool):
        raise RuntimeError(f"judge returned unparseable output for {item.get('id')}")
    row["judge_correct"] = verdict["correct"]


def judge_llm(settings: Settings) -> LLM:
    """The judge is its own model: JUDGE_PROVIDER / JUDGE_MODEL, defaulting to the generator's provider.

    A model grading its own answers tends to agree with itself, so when the judge is the same
    model as the generator the run is flagged as self-graded (printed and saved), not hidden.
    """
    provider = (settings.judge_provider or settings.llm_provider).lower()
    model = settings.judge_model if (settings.judge_provider or settings.judge_model) else settings.llm_model
    role = "JUDGE" if settings.judge_provider or settings.judge_model else "LLM"
    return LLM(dataclasses.replace(settings, llm_provider=provider, llm_model=model), role)


def _runs() -> list[Path]:
    return sorted(RUNS_DIR.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))


def find_comparison(compare: str = "") -> tuple[Path | None, dict]:
    """compare="" -> the most recent run. compare=LABEL -> the most recent run saved with that label.

    A named comparison that doesn't exist raises: comparing with some other run silently would
    make the delta column lie.
    """
    runs = _runs()
    if compare:
        runs = [p for p in runs if json.loads(p.read_text(encoding="utf-8")).get("label") == compare]
        if not runs:
            raise FileNotFoundError(f"No eval run labelled '{compare}' in {RUNS_DIR}/. "
                                    f"Run: python -m backend.cli eval --label {compare}")
    if not runs:
        return None, {}
    return runs[-1], json.loads(runs[-1].read_text(encoding="utf-8"))["summary"]


def run(questions_path: str, judge: bool = False, label: str = "", compare: str = "") -> dict:
    items = [json.loads(l) for l in Path(questions_path).read_text(encoding="utf-8").splitlines() if l.strip()]
    mixed = [str(i.get("id")) for i in items if not i.get("answerable", True) and i.get("expected_answer")]
    if mixed:
        raise ValueError(f"{', '.join(mixed)}: marked unanswerable but has an expected_answer. If the documents "
                         "answer it (even with 'no'), set answerable to true. If not, put the text in 'note'.")
    prev_path, prev = find_comparison(compare)  # before running, so a bad --compare fails fast
    rag = RAG()
    judge_model = judge_llm(rag.s) if judge else None
    rows = []
    for item in items:
        row = score_item(item, rag.ask(item["question"], item.get("user_id", "admin")))
        if judge_model:
            judge_row(row, item, judge_model)
        rows.append(row)

    # Compare the models that really ran too: two names can resolve to the same model.
    llms_served = sorted({r["llm_served"] for r in rows if r["llm_served"]})
    judges_served = sorted({r["judge_served"] for r in rows if r.get("judge_served")})
    self_graded = bool(judge_model) and (judge_model.name == rag.llm.name
                                         or bool(set(llms_served) & set(judges_served)))
    n_ungraded = sum(1 for i in items if judge_model and i.get("answerable", True) and not i.get("expected_answer"))

    summary = summarize(rows)
    RUNS_DIR.mkdir(exist_ok=True)
    path = RUNS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}{'-' + label if label else ''}.json"
    path.write_text(json.dumps({"label": label, "llm": rag.llm.name, "embedder": rag.embedder.name,
                                "llms_served": llms_served, "judges_served": judges_served,
                                "judge": judge_model.name if judge_model else None, "self_graded": self_graded,
                                "compared_with": prev_path.name if prev_path else None,
                                "summary": summary, "rows": rows}, indent=2), encoding="utf-8")

    stub = "  (TEST STUB LLM: scores are not quality)" if rag.llm.provider == "offline" else ""
    print(f"\nEval {questions_path} with {rag.llm.name}, {rag.embedder.name}{stub}\nSaved {path}")
    if llms_served and llms_served != [rag.llm.name]:
        print(f"Answered by: {', '.join(llms_served)} (as reported by the provider)")
    print(f"Compared with: {prev_path.name if prev_path else 'nothing (first run)'}")
    if judge_model:
        print(f"Judge: {judge_model.name}" + ("  WARNING: same model as the generator (self-graded); "
                                              "set JUDGE_PROVIDER/JUDGE_MODEL to a different model" if self_graded else ""))
    print(f"{'metric':<20}{'value':>8}{'prev':>8}{'delta':>8}")
    for key, val in summary.items():
        p = prev.get(key)
        delta = f"{val - p:+.3f}" if isinstance(val, (int, float)) and isinstance(p, (int, float)) else ""
        print(f"{key:<20}{str(val):>8}{str('' if p is None else p):>8}{delta:>8}")

    fails = [r for r in rows if (r["answerable"] and (not r["hit"] or r["abstained"] or not r["cited_expected"]))
             or (not r["answerable"] and not r["abstained"]) or r.get("judge_correct") is False]
    for r in fails:
        kind = ("retrieval miss" if r["answerable"] and not r["hit"] else
                "wrongly abstained" if r["answerable"] and r["abstained"] else
                "cited wrong source" if r["answerable"] and not r["cited_expected"] else
                "answered unanswerable" if not r["answerable"] else "judge: incorrect")
        print(f"  FAIL {r['id']}: {kind} | {r['question'][:60]}")
    print(f"{summary['n']} items: one item = {100 / max(summary['n'], 1):.0f} points on a rate.")
    summary["n_failed"] = len(fails)
    summary["compared_with"] = prev_path.name if prev_path else None
    summary["self_graded"] = self_graded
    summary["n_ungraded"] = n_ungraded
    return summary
