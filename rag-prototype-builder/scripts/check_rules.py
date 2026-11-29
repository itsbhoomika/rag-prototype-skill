#!/usr/bin/env python3
"""Checks for common violations of the RAG rules, read from the code's structure (not its comments).

Usage:
    python scripts/check_rules.py PROJECT_DIR [--require-approved-plan]

Exit code 0 = nothing found, 1 = at least one violation (printed with its file, and line where known).
A pass is not proof. This reads code and never runs it, it expects this template's layout, and it
only knows the patterns below. The tests prove behaviour; review access, guard and error-handling
changes by hand as well.

Checks (R numbers match the project's CLAUDE.md):
  R1 authorization  - looks at routes in backend/api.py and the models defined in that file: models
                      must forbid extra fields, and inputs must not be raw JSON (dict, list, Any,
                      Request) or have access-like names or aliases (folders, filters, groups,
                      roles...). ask() must pass filters_for() to search(), and search() must pass
                      allowed_mask() to bm25() and dense(), without changing them by assignment.
                      Other rankings, other files and changes made through a function call need
                      tests and review. tests/test_api.py also checks the API's real request schema.
  R2 no silent fakes - no except block that switches to the offline stub, keyword-only search or a
                      canned answer (errors that only mention these are fine). Fallbacks outside an
                      except block are not detected. The API labels the stub (llm_is_test_stub).
  R3 cite or abstain - ask() calls guard(), and the pipeline never builds its own non-abstaining
                      Answer. guard() still has its two "abstain if found" branches. Whether those
                      checks find anything is for the tests to prove.
  R4 untrusted text  - passages are escaped against tag breakout; no innerHTML and similar in
                      frontend/; system prompt keeps the "untrusted data" rule.
  R6 secrets         - no strings shaped like Anthropic, OpenAI or Google keys; .env not tracked by
                      git. Other key formats (such as Azure) are not recognised.
  R7 keep it small   - one HTML page and no external CDN only. Extra services, queues and
                      databases need a human check against PLAN.md.
  Gate               - PLAN.md has a Status line (and is approved, with --require-approved-plan).
                      It can't tell who wrote "approved".
"""
from __future__ import annotations

import argparse
import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

KEY_PATTERN = re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}|sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|AQ\.[0-9A-Za-z_-]{20,}")
ACCESS_NAME = re.compile(r"(?:^|_)(filters?|folders?|groups?|roles?|permissions?|scopes?|allowed)(?:_|$)", re.I)
RAW_TYPES = {"dict", "Dict", "list", "List", "Any", "object", "Mapping", "Request"}
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".index", "logs", "eval_runs", ".pytest_cache"}
FAKE_FALLBACK = re.compile(r"""=\s*["']offline["']|_offline_answer|LLM_PROVIDER['"]\]\s*=|(?:setdefault|putenv)\(['"]LLM_PROVIDER|keyword[_ ]only|bm25_only|canned|cached_answer|placeholder|sample answer""", re.I)


def parse(root: Path, rel: str, v: list[str]) -> ast.Module:
    try:
        return ast.parse(read(root, rel))
    except SyntaxError as e:
        v.append(f"{rel}:{e.lineno}: cannot be parsed, so its rules can't be checked")
        return ast.Module(body=[], type_ignores=[])


def function(tree: ast.AST, name: str):
    return next((n for n in ast.walk(tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)


def calls(tree: ast.AST | None, name: str) -> list[ast.Call]:
    """Calls to name(...) or anything.name(...)."""
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and (getattr(n.func, "id", None) == name or getattr(n.func, "attr", None) == name)] if tree else []


def is_access_name(name: str) -> bool:
    """Matches user_groups, allowedFolders and X-Folders alike."""
    return bool(ACCESS_NAME.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name).replace("-", "_")))


def alias_names(*nodes: ast.AST | None) -> list[str]:
    """Names given as alias=... or validation_alias=..., including inside AliasChoices(...)."""
    return [c.value for node in nodes if node is not None for call in ast.walk(node) if isinstance(call, ast.Call)
            for k in call.keywords if k.arg in {"alias", "validation_alias"}
            for c in ast.walk(k.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)]


def without_errors(body: list[ast.stmt]) -> str:
    """The code in an except block, minus raise, print and log calls: reporting isn't falling back."""
    class Drop(ast.NodeTransformer):
        def visit_Raise(self, node):
            return ast.Pass()

        def visit_Expr(self, node):
            f = node.value.func if isinstance(node.value, ast.Call) else None
            name = getattr(f, "id", "") or getattr(getattr(f, "value", None), "id", "")
            return ast.Pass() if name in {"print", "log", "logger", "logging"} else node

    return "\n".join(ast.unparse(Drop().visit(stmt)) for stmt in body)


def only_assigned_from(tree: ast.AST, source: str) -> set[str]:
    """Variables assigned once, from source(...), and never changed by item assignment (x[...] = ...)."""
    edited = {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name)
              and isinstance(n.ctx, (ast.Store, ast.Del))}
    stores = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
    return {n.targets[0].id for n in ast.walk(tree)
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
            and n.value in calls(n.value, source) and stores.count(n.targets[0].id) == 1} - edited


def passes(call: ast.Call, names: set[str]) -> bool:
    return any(isinstance(a, ast.Name) and a.id in names for a in [*call.args, *(k.value for k in call.keywords)])


def abstains(call: ast.Call) -> bool:
    """True for Answer(text, citations, True, ...) or Answer(..., abstained=True)."""
    flag = call.args[2] if len(call.args) > 2 else next((k.value for k in call.keywords if k.arg == "abstained"), None)
    return isinstance(flag, ast.Constant) and flag.value is True


def check_requests(tree: ast.Module, v: list[str]) -> None:
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    n_models = 0
    for fn in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        verbs = {d.func.attr for d in fn.decorator_list if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)}
        if not verbs & {"get", "post", "put", "patch", "delete", "api_route"}:
            continue
        positional = [*fn.args.posonlyargs, *fn.args.args]
        defaults = [None] * (len(positional) - len(fn.args.defaults)) + list(fn.args.defaults)
        for arg, default in [*zip(positional, defaults), *zip(fn.args.kwonlyargs, fn.args.kw_defaults)]:
            for name in (n for n in [arg.arg, *alias_names(arg.annotation, default)] if is_access_name(n)):
                v.append(f"backend/api.py:{arg.lineno}: request accepts '{name}' from the client (R1)")
            used = {n.id for n in ast.walk(arg.annotation) if isinstance(n, ast.Name)} if arg.annotation else set()
            used |= {n.attr for n in ast.walk(arg.annotation) if isinstance(n, ast.Attribute)} if arg.annotation else set()
            if used & RAW_TYPES or (not arg.annotation and calls(default, "Body")):
                v.append(f"backend/api.py:{arg.lineno}: '{arg.arg}' takes unstructured input from the client; "
                         "use a model with extra=\"forbid\" (R1)")
            for cls in (classes[name] for name in used & set(classes)):
                n_models += 1
                forbids = any(k.arg == "extra" and getattr(k.value, "value", None) == "forbid"
                              for c in calls(cls, "ConfigDict") for k in c.keywords)
                if not forbids:
                    v.append(f"backend/api.py:{cls.lineno}: request model {cls.name} must set extra=\"forbid\" "
                             "so clients cannot send filters (R1)")
                for f in cls.body:
                    if isinstance(f, ast.AnnAssign) and isinstance(f.target, ast.Name):
                        for name in (n for n in [f.target.id, *alias_names(f.annotation, f.value)] if is_access_name(n)):
                            v.append(f"backend/api.py:{f.lineno}: request accepts '{name}' from the client (R1)")
    if not n_models:
        v.append("backend/api.py: no request model found; /api/ask needs one with extra=\"forbid\" (R1)")


def check_search(tree: ast.Module, v: list[str]) -> None:
    fn = function(tree, "search")
    rankings = calls(fn, "bm25") + calls(fn, "dense")
    masks = only_assigned_from(fn, "allowed_mask") if fn else set()
    if not rankings or not masks or not all(passes(c, masks) for c in rankings):
        where = f":{fn.lineno}" if fn else ""
        v.append(f"backend/search.py{where}: search() must pass the unchanged allowed_mask() result to every "
                 "ranking (bm25 and dense), before any top-k cut (R1)")


def check_pipeline(tree: ast.Module, v: list[str]) -> None:
    ask = function(tree, "ask")
    filters = only_assigned_from(ask, "filters_for") if ask else set()
    searches = calls(ask, "search")
    if not filters or not searches or not all(passes(c, filters) for c in searches):
        v.append("backend/pipeline.py: ask() must get its filters from auth.filters_for() and pass them, "
                 "unchanged, to search() (R1)")
    if not calls(ask, "guard"):
        v.append("backend/pipeline.py: model output must pass through generate.guard() (R3)")
    for c in calls(tree, "Answer"):
        if not abstains(c):
            v.append(f"backend/pipeline.py:{c.lineno}: only guard() may build an answer that doesn't abstain (R3)")


def check_guard(tree: ast.Module, v: list[str]) -> None:
    guard = function(tree, "guard")
    for name, what in (("uncited", "sentences with no citation"), ("unsupported", "numbers not in the cited passages")):
        ok = guard and any(isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == name
                           and any(isinstance(b, ast.Return) and isinstance(b.value, ast.Call) and abstains(b.value)
                                   for b in n.body) for n in ast.walk(guard))
        if not ok:
            v.append(f"backend/generate.py: guard() must abstain on {what} (`if {name}: return Answer(..., True, ...)`) (R3)")


def project_files(root: Path):
    for p in root.rglob("*"):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS) and p.name != ".env":
            yield p


def line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def read(root: Path, rel: str) -> str:
    p = root / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def check(root: Path, require_approved: bool) -> list[str]:
    v: list[str] = []

    # R1 authorization
    api = read(root, "backend/api.py")
    if not api:
        v.append("backend/api.py: missing")
    else:
        check_requests(parse(root, "backend/api.py", v), v)
    check_search(parse(root, "backend/search.py", v), v)
    check_pipeline(parse(root, "backend/pipeline.py", v), v)

    # R2 no silent fakes
    for p in (root / "backend").glob("*.py") if (root / "backend").is_dir() else []:
        rel = p.relative_to(root).as_posix()
        tree = parse(root, rel, v) if p.name not in {"api.py", "search.py", "pipeline.py"} else parse(root, rel, [])
        for handler in (n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)):
            m = FAKE_FALLBACK.search(without_errors(handler.body))
            if m:
                v.append(f"{rel}:{handler.lineno}: except block falls back to '{m.group(0)}' (R2)")
    if api and "llm_is_test_stub" not in api:
        v.append("backend/api.py: responses must expose llm_is_test_stub so the stub is labelled (R2)")

    # R3 cite or abstain (the pipeline part is in check_pipeline)
    check_guard(parse(root, "backend/generate.py", []), v)

    # R4 untrusted text
    gen = read(root, "backend/generate.py")
    if gen:
        gen_tree = parse(root, "backend/generate.py", [])
        prompt = " ".join(n.value.value for n in gen_tree.body if isinstance(n, ast.Assign)
                          and getattr(n.targets[0], "id", "") == "SYSTEM_PROMPT"
                          and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str))
        if "untrusted" not in prompt.lower():
            v.append("backend/generate.py: system prompt lost the 'passages are untrusted data' rule (R4)")
        builder = function(gen_tree, "build_user_prompt")
        if not any(isinstance(c.func, ast.Attribute) and getattr(c.func.value, "id", "") == "PASSAGE_TAG"
                   for c in calls(builder, "sub")):
            v.append("backend/generate.py: passage text must be escaped against tag breakout (R4)")
    for p in (root / "frontend").glob("*") if (root / "frontend").is_dir() else []:
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"(innerHTML|outerHTML)\s*\+?=|insertAdjacentHTML|document\.write\(", text):
            v.append(f"{p.relative_to(root)}:{line_of(text, m.start())}: unsafe HTML sink '{m.group(0)}', use textContent (R4)")
        for m in re.finditer(r"(src|href)=\"https?://", text):
            v.append(f"{p.relative_to(root)}:{line_of(text, m.start())}: external CDN/link in frontend (R7)")
    pages = list((root / "frontend").glob("*.html")) if (root / "frontend").is_dir() else []
    if len(pages) > 1:
        v.append(f"frontend/: {len(pages)} HTML pages; the rule is one page unless PLAN.md justifies more (R7)")

    # R6 secrets
    for p in project_files(root):
        if p.suffix in {".zip", ".pdf", ".png", ".jpg", ".npy", ".pkl"}:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in KEY_PATTERN.finditer(text):
            v.append(f"{p.relative_to(root)}:{line_of(text, m.start())}: possible API key (R6)")
    git = shutil.which("git")  # without git, nothing can be tracked
    if git and subprocess.run([git, "ls-files", "--error-unmatch", ".env"], cwd=root,
                              capture_output=True, text=True).returncode == 0:
        v.append(".env is tracked by git (R6)")

    # Gate
    plan = read(root, "PLAN.md")
    status = re.search(r"^Status:\s*(\w+)", plan, re.M)
    if not status:
        v.append("PLAN.md: missing 'Status:' line (gate)")
    elif require_approved and status.group(1).lower() != "approved":
        v.append(f"PLAN.md: Status is '{status.group(1)}', must be 'approved' before feature code (gate)")
    return v


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", type=Path)
    ap.add_argument("--require-approved-plan", action="store_true")
    args = ap.parse_args()
    root = args.project.resolve()
    if not root.is_dir():
        print(f"ERROR: {root} is not a folder", file=sys.stderr)
        return 1
    violations = check(root, args.require_approved_plan)
    if violations:
        print(f"RULE CHECK FAILED: {len(violations)} violation(s)")
        for item in violations:
            print(f"  - {item}")
        return 1
    print("RULE CHECK PASSED: no known violations found (not proof: run the tests and review the diff too)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
