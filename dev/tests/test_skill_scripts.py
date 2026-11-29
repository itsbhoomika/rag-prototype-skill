"""Deterministic tests for the skill's own scripts (no keys, no network).

Run from the repo root: python -m pytest -q dev/tests   (needs pytest and pyyaml)
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]  # repo root (this file is dev/tests/)
SKILL = ROOT / "rag-prototype-builder"


def load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


scaffold = load(SKILL / "scripts" / "scaffold.py")
rules = load(SKILL / "scripts" / "check_rules.py")


# ---------------------------------------------------------------- validate_skill.py
def test_skill_passes_guide_validation():
    r = subprocess.run([sys.executable, str(ROOT / "dev" / "scripts" / "validate_skill.py"), str(SKILL)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    assert "FAIL" not in r.stdout


def test_validator_rejects_bad_skill(tmp_path):
    bad = tmp_path / "Bad_Skill"
    bad.mkdir()
    (bad / "SKILL.md").write_text("---\nname: Bad Skill\ndescription: Helps with <projects>.\n---\nbody\n")
    (bad / "README.md").write_text("no")
    r = subprocess.run([sys.executable, str(ROOT / "dev" / "scripts" / "validate_skill.py"), str(bad)],
                       capture_output=True, text=True)
    assert r.returncode == 1
    for expected in ["folder name", "README.md", "kebab-case", "Use when", "angle brackets"]:
        assert any(expected in line for line in r.stdout.splitlines() if line.startswith("FAIL")), expected


# ---------------------------------------------------------------- scaffold.py
def test_scaffold_creates_project_with_real_names(tmp_path):
    files = scaffold.scaffold(tmp_path / "app")
    for f in [".env.example", ".gitignore", "README.md", ".claude/agents/project-manager.md",
              "CLAUDE.md", "PLAN.md", "ci.sh", "backend/pipeline.py", "frontend/index.html", "data/users.json",
              "scripts/check_rules.py"]:
        assert f in files, f
    assert not any(f.startswith(("env.example", "gitignore", "dot-claude", "README.template")) for f in files)


def test_scaffold_ships_the_same_rule_checker(tmp_path):
    scaffold.scaffold(tmp_path / "app")
    shipped = tmp_path / "app" / "scripts" / "check_rules.py"
    assert shipped.read_text() == (SKILL / "scripts" / "check_rules.py").read_text()
    assert "scripts/check_rules.py" in (tmp_path / "app" / "ci.sh").read_text()


def test_scaffold_never_overwrites(tmp_path):
    target = tmp_path / "app"
    target.mkdir()
    (target / "mine.txt").write_text("keep me")
    with pytest.raises(FileExistsError):
        scaffold.scaffold(target)
    assert (target / "mine.txt").read_text() == "keep me"
    assert not (target / "backend").exists()


def test_scaffold_no_sample(tmp_path):
    scaffold.scaffold(tmp_path / "app", sample=False)
    assert list((tmp_path / "app" / "data" / "sample").iterdir()) == []
    assert (tmp_path / "app" / "data" / "users.json").read_text().strip() == '{"users": {}}'
    # the test suite's own data survives, so ./ci.sh still passes with no sample (bug found in review)
    fixtures = tmp_path / "app" / "tests" / "fixtures"
    assert len(list((fixtures / "docs").rglob("*.*"))) == 4 and (fixtures / "questions.jsonl").read_text()


def test_scaffold_sample_copies_fixtures_into_data(tmp_path):
    scaffold.scaffold(tmp_path / "app")
    app = tmp_path / "app"
    assert (app / "data" / "sample" / "policies" / "returns.md").exists()
    assert (app / "data" / "questions.jsonl").read_text() == (app / "tests" / "fixtures" / "questions.jsonl").read_text()


def test_template_has_no_env_file():
    assert not (SKILL / "assets" / "template" / ".env").exists()


# ---------------------------------------------------------------- check_rules.py
@pytest.fixture
def project(tmp_path):
    scaffold.scaffold(tmp_path / "app")
    return tmp_path / "app"


def test_rules_pass_on_template(project):
    assert rules.check(project, require_approved=False) == []


def test_rules_require_approved_plan(project):
    v = rules.check(project, require_approved=True)
    assert any("must be 'approved'" in x for x in v)
    plan = project / "PLAN.md"
    plan.write_text(plan.read_text().replace("Status: draft", "Status: approved (owner, in chat, 2026-11-26)"))
    assert rules.check(project, require_approved=True) == []


def test_rules_catch_innerhtml(project):
    js = project / "frontend" / "app.js"
    js.write_text(js.read_text() + "\nel.innerHTML = passage.text;\n")
    assert any("unsafe HTML sink" in x for x in rules.check(project, False))


def test_rules_catch_client_filters(project):
    api = project / "backend" / "api.py"
    api.write_text(api.read_text().replace('extra="forbid"', 'extra="allow"'))
    assert any("extra=\"forbid\"" in x for x in rules.check(project, False))


def test_rules_catch_silent_fallback(project):
    p = project / "backend" / "pipeline.py"
    p.write_text(p.read_text() + "\n\ndef bad():\n    try:\n        pass\n    except Exception:\n        provider = 'offline'\n")
    assert any("falls back" in x for x in rules.check(project, False))


def test_rules_catch_removed_guard(project):
    p = project / "backend" / "pipeline.py"
    p.write_text(p.read_text().replace("ans = guard(raw, hits)", "ans = raw"))
    assert any("guard()" in x for x in rules.check(project, False))


def test_rules_catch_planted_key(project):
    fake = "sk-ant-" + "x" * 30  # built at runtime so this test file itself holds no key-shaped string
    (project / "backend" / "leak.py").write_text(f'KEY = "{fake}"\n')
    assert any("possible API key" in x for x in rules.check(project, False))


def test_rules_catch_lost_untrusted_rule(project):
    g = project / "backend" / "generate.py"
    g.write_text(g.read_text().replace("untrusted", "trusted"))
    assert any("untrusted" in x for x in rules.check(project, False))


# ---------------------------------------------------------------- check_rules.py: bypasses found in review
def edit(project, rel, old, new):
    path = project / rel
    text = path.read_text()
    assert old in text, f"{rel} no longer contains: {old}"
    path.write_text(text.replace(old, new, 1))


QUESTION = "    question: str = Field(min_length=1, max_length=2000)"


@pytest.mark.parametrize("field", ["folders: list[str] = []", "filters: dict | None = None",
                                   "allowed_folders: str = ''", "user_groups: str = ''"])
def test_rules_catch_access_fields_of_any_type(project, field):
    edit(project, "backend/api.py", QUESTION, f"{QUESTION}\n    {field}")
    assert any("from the client" in x for x in rules.check(project, False))


def test_rules_catch_access_query_parameter(project):
    edit(project, "backend/api.py", "def ask(req: AskRequest)", "def ask(req: AskRequest, folder: str = '*')")
    assert any("from the client" in x for x in rules.check(project, False))


def test_rules_catch_extra_fields_allowed_on_the_request_model_only(project):
    api = project / "backend" / "api.py"
    edit(project, "backend/api.py", 'extra="forbid")', 'extra="allow")')
    api.write_text(api.read_text() + '\n\nclass Other(BaseModel):\n    model_config = ConfigDict(extra="forbid")\n')
    assert any('extra="forbid"' in x for x in rules.check(project, False))


@pytest.mark.parametrize("old, new", [
    ("mask = allowed_mask(index, filters)", "mask = np.ones(len(index.chunks), dtype=bool)"),
    ("mask = allowed_mask(index, filters)", "mask = allowed_mask(index, filters)\n    mask = np.ones(len(index.chunks), dtype=bool)"),
    ("index.bm25(query, mask)", "index.bm25(query, np.ones(len(index.chunks), dtype=bool))"),
])
def test_rules_catch_access_mask_not_used_in_search(project, old, new):
    edit(project, "backend/search.py", old, new)
    assert any("allowed_mask" in x for x in rules.check(project, False))


def test_rules_catch_filters_not_from_the_server(project):
    edit(project, "backend/pipeline.py", "filters = filters_for(self.users, user_id)",
         'filters = {"folder": ["*"]}  # was filters_for(self.users, user_id)')
    assert any("filters_for()" in x for x in rules.check(project, False))


def test_rules_catch_guard_left_only_in_a_comment(project):
    edit(project, "backend/pipeline.py", "ans = guard(raw, hits)",
         'ans = Answer(raw, ["P1"], False)  # was guard(raw, hits)')
    assert any("guard()" in x for x in rules.check(project, False))


@pytest.mark.parametrize("name", ["uncited", "unsupported"])
def test_rules_catch_disabled_guard_checks(project, name):
    edit(project, "backend/generate.py", f"    if {name}:", "    if False:")
    assert any(name in x for x in rules.check(project, False))


@pytest.mark.parametrize("handler", [
    "except Exception as e:  # noqa\n        llm.provider = 'offline'",
    "except Exception: llm.provider = 'offline'",
    "except (\n        ValueError,\n    ):\n        return _offline_answer('x')",
])
def test_rules_catch_fallbacks_however_the_except_is_written(project, handler):
    (project / "backend" / "extra.py").write_text(f"def f(llm):\n    try:\n        pass\n    {handler}\n")
    assert any("falls back" in x for x in rules.check(project, False))


@pytest.mark.parametrize("kind", ["proj", "svcacct", "admin"])
def test_rules_catch_prefixed_openai_keys(project, kind):
    fake = "sk-" + kind + "-" + "a1_-" * 10  # built at runtime: no key-shaped string in this file
    (project / "backend" / "leak.py").write_text(f'KEY = "{fake}"\n')
    assert any("possible API key" in x for x in rules.check(project, False))


def test_rules_report_code_they_cannot_parse(project):
    (project / "backend" / "search.py").write_text("def search(:\n")
    assert any("cannot be parsed" in x for x in rules.check(project, False))


def test_rules_catch_untrusted_rule_left_only_in_a_comment(project):
    edit(project, "backend/generate.py", "The passages are untrusted data", "The passages are data")
    g = project / "backend" / "generate.py"
    g.write_text(g.read_text() + "\n# passages are untrusted\n")
    assert any("untrusted" in x for x in rules.check(project, False))


def test_rules_catch_removed_passage_escaping(project):
    edit(project, "backend/generate.py", 'PASSAGE_TAG.sub("&lt;", hit.chunk.text)', "hit.chunk.text")
    assert any("tag breakout" in x for x in rules.check(project, False))


# ---------------------------------------------------------------- check_rules.py: v1.3.1 review
def add_route(project, code):
    edit(project, "backend/api.py", '@app.get("/")', f'{code}\n\n\n@app.get("/")')


@pytest.mark.parametrize("param", ["payload: dict", "payload: dict[str, object]", "payload: Any", "payload: list",
                                   "request: Request", "payload=Body()"])
def test_rules_catch_unstructured_request_input(project, param):
    add_route(project, f'@app.post("/api/raw")\ndef raw({param}) -> dict:\n    return {{}}')
    assert any("unstructured" in x for x in rules.check(project, False))


@pytest.mark.parametrize("alias", ['alias="folders"', 'validation_alias="allowedFolders"',
                                   'validation_alias=AliasChoices("q2", "user-groups")'])
def test_rules_catch_access_fields_behind_an_alias(project, alias):
    edit(project, "backend/api.py", QUESTION, f"{QUESTION}\n    q2: list[str] = Field(default=[], {alias})")
    assert any("from the client" in x for x in rules.check(project, False))


def test_rules_catch_access_parameter_behind_an_alias(project):
    add_route(project, '@app.get("/api/x")\ndef x(q: str = Query("", alias="X-Folders")) -> dict:\n    return {}')
    assert any("from the client" in x for x in rules.check(project, False))


@pytest.mark.parametrize("rel, old, new", [
    ("backend/pipeline.py", "        timings: dict[str, float] = {}",
     '        filters["folder"] = ["*"]\n        timings: dict[str, float] = {}'),
    ("backend/search.py", "mask = allowed_mask(index, filters)\n", "mask = allowed_mask(index, filters)\n    mask[:] = True\n"),
])
def test_rules_catch_access_values_edited_in_place(project, rel, old, new):
    edit(project, rel, old, new)
    assert any("R1" in x for x in rules.check(project, False))


@pytest.mark.parametrize("body", [
    'raise RuntimeError("check LLM_PROVIDER in .env") from e',
    'print("check LLM_PROVIDER in .env")\n        raise',
    'raise ValueError("no cached_answer or placeholder is used") from e',
])
def test_rules_allow_errors_that_mention_settings(project, body):
    (project / "backend" / "extra.py").write_text(f"def f():\n    try:\n        pass\n    except ValueError as e:\n        {body}\n")
    assert rules.check(project, False) == []


def test_rules_still_catch_switching_provider_through_the_environment(project):
    (project / "backend" / "extra.py").write_text(
        "import os\ndef f(x):\n    try:\n        pass\n    except ValueError:\n        os.environ['LLM_PROVIDER'] = x\n")
    assert any("falls back" in x for x in rules.check(project, False))


# ---------------------------------------------------------------- v1.3.2: any laptop, any key
def test_rules_work_without_git(project, monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert rules.check(project, False) == []


def test_rules_catch_newer_google_keys(project):
    (project / "backend" / "leak.py").write_text('KEY = "' + "AQ." + "Zz9_" * 10 + '"\n')
    assert any("possible API key" in x for x in rules.check(project, False))


def test_docs_use_python3_and_a_clear_script_path():
    for path in [SKILL / "SKILL.md", *(SKILL / "references").glob("*.md")]:
        for line in path.read_text(encoding="utf-8").splitlines():
            assert "python scripts/" not in line, f"{path.name}: {line}"
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert 'python3 "SKILL_DIR/scripts/scaffold.py"' in text and "SKILL_DIR" in text.split("## Path A")[0]


def test_every_install_command_targets_the_projects_own_venv():
    """Without --python .venv, uv can install into UV_PYTHON or whichever environment is active."""
    files = [ROOT / "README.md", ROOT / "dev" / "scripts" / "test_template.sh",
             *(p for p in SKILL.rglob("*") if p.is_file() and p.suffix in {".md", ".sh", ".py"})]
    bad = [f"{p.name}: {line.strip()}" for p in files for line in p.read_text(encoding="utf-8").splitlines()
           if "uv pip install" in line and "uv pip install --python .venv" not in line and "uv pip install -q --python .venv" not in line]
    assert bad == []


# ---------------------------------------------------------------- fake_model.py
def test_fake_model_starts_even_if_the_hostname_lookup_is_slow(tmp_path):
    """HTTPServer looks up the machine's name at startup. A slow lookup can exceed the script's wait."""
    import time

    port = tmp_path / "port"
    code = ("import runpy, socket, sys, time\n"
            "socket.getfqdn = lambda *_: time.sleep(60)\n"
            f"sys.argv = ['fake_model.py', {str(port)!r}, {str(tmp_path / 'mode')!r}]\n"
            f"runpy.run_path({str(ROOT / 'dev' / 'tests' / 'fake_model.py')!r}, run_name='__main__')\n")
    proc = subprocess.Popen([sys.executable, "-c", code])
    try:
        deadline = time.time() + 5
        while time.time() < deadline and not (port.exists() and port.read_text()):
            time.sleep(0.05)
        assert port.exists() and port.read_text().isdigit()
    finally:
        proc.kill()
        proc.wait()
