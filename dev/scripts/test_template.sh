#!/usr/bin/env bash
# Functional test: scaffold the template into fresh temp folders, install, and run the app's own CI.
# Proves the bundled app works as a user gets it, on both paths. No API keys needed.
#   1. with sample data: ./ci.sh passes, rule check passes, and ./ci.sh --live REFUSES the stub
#   2. each setting the skill tells owners to change: ./ci.sh still passes
#   3. --no-sample (owner brings documents): ./ci.sh still passes, because tests use tests/fixtures
#   4. the whole ./ci.sh --live path with a separate judge, against a fake model on this machine:
#      a right answer passes; a wrong answer, or a set with nothing to grade, fails
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d)"; FAKE=""
trap '[ -z "$FAKE" ] || kill "$FAKE" 2>/dev/null || true; rm -rf "$WORK"' EXIT
set_env() { sed -i.bak "s|^$1=.*|$1=$2|" .env && rm -f .env.bak; grep -q "^$1=$2$" .env; }  # fails if the setting is gone

build() {  # build DIR [scaffold flags...]
  local dir="$1"; shift
  python3 "$ROOT/rag-prototype-builder/scripts/scaffold.py" "$dir" "$@" >/dev/null
  cd "$dir"
  git init -q .   # ci.sh checks that .env is not tracked by git
  if command -v uv >/dev/null; then uv venv -q && uv pip install -q --python .venv -r requirements.txt
  else python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
  cp .env.example .env
}

echo "### 1. Sample data"
build "$WORK/my sample app"   # a folder name with spaces must work
./ci.sh
python3 "$ROOT/rag-prototype-builder/scripts/check_rules.py" .
sed -i.bak 's/^LLM_PROVIDER=.*/LLM_PROVIDER=offline/' .env && rm -f .env.bak
if ./ci.sh --live > live.log 2>&1; then
  echo "FAIL: ./ci.sh --live passed with the offline stub"; tail -20 live.log; exit 1
fi
grep -q "needs a real model" live.log || { echo "FAIL: --live failed for the wrong reason"; tail -20 live.log; exit 1; }
echo "OK: ./ci.sh --live refuses the offline stub"

echo "### 2. Settings from .env"
for setting in "JUDGE_PROVIDER=openai JUDGE_MODEL=other-judge" LOG_QUESTIONS=1 SHOW_UNSEARCHED_FOLDERS=0 \
               LLM_MODEL=my-model EMBED_MODEL=my-embedder ANSWER_EFFORT=high TOP_K=3 CHUNK_SIZE=300; do
  cp .env.example .env
  rm -f tests/data_baseline.json  # tests that the setting works, not whether it lowers search scores
  for pair in $setting; do set_env "${pair%%=*}" "${pair#*=}"; done
  ./ci.sh > settings.log 2>&1 || { echo "FAIL: ./ci.sh fails with $setting"; tail -30 settings.log; exit 1; }
  echo "OK: ./ci.sh passes with $setting"
done

echo "### 3. --no-sample"
build "$WORK/nosample" --no-sample
./ci.sh

echo "### 4. Full live check with a separate judge (fake local model)"
mkdir -p data/sample/policies data/sample/hr
printf '# Leave\n\nStaff get 25 days of annual leave.\n' > data/sample/policies/leave.md
printf 'name,salary\nAna,50000\n' > data/sample/hr/pay.csv
echo '{"users": {"staff": {"role": "Staff", "allowed_folders": ["policies"]}}}' > data/users.json
ANSWERABLE='{"id": "a1", "question": "How many days of annual leave do staff get?", "answerable": true, "user_id": "staff", "expected_sources": ["leave.md"], "expected_answer": "25 days"}'
FORBIDDEN='{"id": "u1", "question": "What is the salary of Ana?", "answerable": false, "user_id": "staff", "expected_sources": []}'
printf '%s\n%s\n' "$ANSWERABLE" "$FORBIDDEN" > data/questions.jsonl
set_env LLM_PROVIDER openai; set_env JUDGE_PROVIDER openai; set_env JUDGE_MODEL other-judge
echo right > "$WORK/mode"
.venv/bin/python "$ROOT/dev/tests/fake_model.py" "$WORK/port" "$WORK/mode" > "$WORK/fake.log" 2>&1 & FAKE=$!
for _ in $(seq 50); do [ -s "$WORK/port" ] && break; sleep 0.1; done
[ -s "$WORK/port" ] || { echo "FAIL: the fake model didn't start"; cat "$WORK/fake.log"; exit 1; }
unset GEMINI_API_KEY
export OPENAI_BASE_URL="http://127.0.0.1:$(cat "$WORK/port")/v1" OPENAI_API_KEY=local-test

./ci.sh --live > live.log 2>&1 || { echo "FAIL: --live rejects a right answer"; tail -30 live.log; exit 1; }
grep -q "Judge: openai:other-judge$" live.log || { echo "FAIL: the separate judge wasn't used"; tail -30 live.log; exit 1; }
grep -Eq "judge_accuracy +1.0" live.log || { echo "FAIL: the answer wasn't graded"; tail -30 live.log; exit 1; }
echo "OK: --live reaches the live stage, uses the separate judge and passes a right answer"

expect_live_failure() {  # expect_live_failure "message in the log" "what this proves"
  if ./ci.sh --live > live.log 2>&1; then echo "FAIL: --live passed, but should fail: $2"; exit 1; fi
  grep -q "$1" live.log || { echo "FAIL: --live failed for the wrong reason: $2"; tail -30 live.log; exit 1; }
  echo "OK: --live fails for $2"
}
runs_before=$(ls eval_runs | wc -l)
set_env JUDGE_PROVIDER gemini   # GEMINI_API_KEY is not set
expect_live_failure "JUDGE FAILED" "a judge that can't be used"
[ "$(ls eval_runs | wc -l)" = "$runs_before" ] || { echo "FAIL: the eval ran before the judge was checked"; exit 1; }
set_env JUDGE_PROVIDER openai
echo wrong > "$WORK/mode"
expect_live_failure "judge: incorrect" "a wrong answer"
echo right > "$WORK/mode"
printf '%s\n' "$FORBIDDEN" > data/questions.jsonl
rm -f tests/data_baseline.json  # the question set changed on purpose
expect_live_failure "no answerable items" "a set with nothing to grade"

echo "TEMPLATE FUNCTIONAL TEST PASSED (sample, live refuses stub, settings, no-sample, full live path)"
