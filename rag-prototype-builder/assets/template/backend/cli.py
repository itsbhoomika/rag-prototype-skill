"""Command line.

    python -m backend.cli doctor [--require-real] [--judge]   # check settings, then each model
    python -m backend.cli ingest [data_dir]              # build the index
    python -m backend.cli ask "question" --user alice    # ask as a user
    python -m backend.cli eval [--judge] [--label name] [--compare label] [--strict]
                                                         # run data/questions.jsonl; --strict exits 1
                                                         # if any item fails or the set is empty (and, with
                                                         # --judge, if no item is answerable or one can't be graded);
                                                         # --compare baseline diffs against that run
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from .config import Settings
from .providers import LLM, REQUIRED_ENV, Embedder, hide_keys


def _ping(label: str, name: str, call) -> bool:
    try:
        t = time.perf_counter()
        detail = call()
        print(f"{label} {name}: OK in {time.perf_counter() - t:.1f}s{detail}")
        return True
    except Exception as e:  # noqa: BLE001 - doctor reports every failure
        print(f"{label} FAILED: {type(e).__name__}: {hide_keys(str(e))}")
        return False


def doctor(require_real: bool = False, judge: bool = False) -> int:
    """Check every setting first (free), then make one tiny call to each model in use."""
    from .evaluate import judge_llm

    try:
        s = Settings.from_env()
        llm, emb = LLM(s), Embedder(s)
        grader = judge_llm(s) if judge else None
    except ValueError as e:  # these messages name the setting and never include its value
        print(f"FAILED: {e}")
        return 1
    print(f"LLM_PROVIDER={llm.provider}  EMBED_PROVIDER={emb.provider}" + (f"  JUDGE={grader.name}" if grader else ""))
    if llm.provider == "offline":
        print("  WARNING: offline is a test stub, not a real model.")
    if require_real and "offline" in (llm.provider, grader.provider if grader else ""):
        print("FAILED: a live check needs a real model. Set LLM_PROVIDER (and JUDGE_PROVIDER, if you use it) and the keys in .env.")
        return 1
    for name in sorted({k for v in REQUIRED_ENV.values() for k in v}):
        print(f"  {name}: {'set' if os.getenv(name) else 'not set'}")  # never print values

    def ask(model: LLM) -> str:
        model.complete("Reply with the single word OK.", "Question: ping")
        return ""

    ok = _ping("LLM ", llm.name, lambda: ask(llm))
    if grader and grader.name == llm.name:
        print("JUDGE is the same model as the LLM, so grades will be marked self-graded")
    elif grader:
        ok = _ping("JUDGE", grader.name, lambda: ask(grader)) and ok
    if emb.enabled:
        ok = _ping("EMB ", emb.name, lambda: f", dim={emb.embed(['hello']).shape[1]}") and ok
    else:
        print("EMB  none: keyword (BM25) search only")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m backend.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    pd = sub.add_parser("doctor")
    pd.add_argument("--require-real", action="store_true", help="fail if LLM_PROVIDER is the offline stub")
    pd.add_argument("--judge", action="store_true", help="also check the judge model used by eval --judge")
    pi = sub.add_parser("ingest")
    pi.add_argument("data_dir", nargs="?")
    pa = sub.add_parser("ask")
    pa.add_argument("question")
    pa.add_argument("--user", required=True, help="user id from data/users.json")
    pe = sub.add_parser("eval")
    pe.add_argument("questions", nargs="?", default="data/questions.jsonl")
    pe.add_argument("--judge", action="store_true")
    pe.add_argument("--label", default="")
    pe.add_argument("--compare", default="", help="label of the run to compare with (default: the latest run)")
    pe.add_argument("--strict", action="store_true", help="exit 1 if any item fails or there are no items")
    args = p.parse_args(argv)

    if args.cmd == "doctor":
        return doctor(args.require_real, args.judge)

    from .pipeline import RAG

    if args.cmd == "ingest":
        print(json.dumps(RAG().ingest(args.data_dir), indent=2))
    elif args.cmd == "ask":
        r = RAG().ask(args.question, args.user)
        print(f"\nABSTAINED: {r['reason']}" if r["abstained"] else f"\n{r['answer']}")
        for c in r["citations"]:
            print(f"  [{c['label']}] {c['source']}" + (f" > {c['section']}" if c["section"] else ""))
        for w in r["warnings"]:
            print(f"  warning: {w}")
        print(f"  ({r['llm']}{' TEST STUB' if r['llm_is_test_stub'] else ''}, {r['timings']})")
    elif args.cmd == "eval":
        from .evaluate import run

        try:
            summary = run(args.questions, judge=args.judge, label=args.label, compare=args.compare)
        except (FileNotFoundError, ValueError) as e:  # e.g. an unknown --compare label, or a bad setting or question
            print(f"EVAL FAILED: {hide_keys(str(e))}")
            return 1
        if args.strict and (summary["n"] == 0 or summary["n_failed"] > 0):
            why = "no golden questions" if summary["n"] == 0 else f"{summary['n_failed']} of {summary['n']} items failed"
            print(f"STRICT EVAL FAILED: {why}")
            return 1
        if args.strict and args.judge and not summary["n_answerable"]:
            print("STRICT EVAL FAILED: there are no answerable items, so no answers were graded. Add at least one.")
            return 1
        if args.strict and args.judge and summary["n_ungraded"]:
            print(f"STRICT EVAL FAILED: {summary['n_ungraded']} answerable items have no expected_answer, "
                  "so their answers can't be graded. Add one to each.")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
