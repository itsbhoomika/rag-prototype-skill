"""Offline tests. Only the model is faked."""
import json

import pytest
from fastapi.testclient import TestClient

from app import answer, llm, main, store

PASSAGES = [{"id": "P1", "text": "Kayaks can be returned within 30 days.", "source": "returns.md", "folder": "policies"}]


@pytest.fixture
def setup(tmp_path):
    (tmp_path / "docs/policies").mkdir(parents=True)
    (tmp_path / "docs/catalog").mkdir()
    (tmp_path / "docs/policies/returns.md").write_text("Kayaks can be returned within 30 days.")
    (tmp_path / "docs/catalog/kayaks.csv").write_text("name,price\nRidgeline Kayak,899\n")
    users = {"users": {"admin": {"allowed_folders": ["*"]}, "bob": {"allowed_folders": ["catalog"]}}}
    (tmp_path / "users.json").write_text(json.dumps(users))
    app = main.create_app(tmp_path / "docs", tmp_path / "users.json", tmp_path / "db.sqlite")
    return TestClient(app), tmp_path / "db.sqlite"


def reply(answer_text, cites, abstain=False):
    return json.dumps({"answer": answer_text, "abstain": abstain, "citations": cites})


def test_search_filters_folders_before_limit(setup):
    _, db = setup
    assert {p["folder"] for p in store.search(db, "kayak returned", ["*"])} == {"policies", "catalog"}
    assert {p["folder"] for p in store.search(db, "kayak returned", ["catalog"], k=1)} == {"catalog"}
    assert store.search(db, "kayak", []) == []


def test_punctuation_does_not_break_search(setup):
    _, db = setup
    store.search(db, 'what\'s "kayak" AND (NOT) - * ?', ["*"])


def test_valid_quote_passes():
    out = answer.check(reply("30 days.", [{"id": "P1", "quote": "within 30 days"}]), PASSAGES)
    assert not out["abstained"] and out["citations"][0]["source"] == "returns.md"


@pytest.mark.parametrize("raw", [
    "not json",
    json.dumps({"answer": 5}),
    reply("60 days.", [{"id": "P1", "quote": "within 60 days"}]),   # made-up quote
    reply("30 days.", [{"id": "P9", "quote": "within 30 days"}]),   # unknown passage
    reply("30 days.", []),                                          # no citation
    reply("", [], abstain=True),
])
def test_bad_output_abstains(raw):
    assert answer.check(raw, PASSAGES)["abstained"]


def test_api_access_and_failures(setup, monkeypatch):
    client, _ = setup
    assert client.post("/api/ask", json={"user_id": "mallory", "question": "kayak"}).status_code == 403

    seen = []
    monkeypatch.setattr(llm, "ask_model", lambda s, p: seen.append(p) or reply("", [], True))
    client.post("/api/ask", json={"user_id": "bob", "question": "kayak returned"})
    assert "returns.md" not in seen[0]  # bob never sees policies

    def fail(s, p):
        raise llm.ModelError("APIConnectionError")
    monkeypatch.setattr(llm, "ask_model", fail)
    r = client.post("/api/ask", json={"user_id": "admin", "question": "kayak"})
    assert r.status_code == 502 and "APIConnectionError" in r.json()["error"]


def test_missing_key_is_a_model_error(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    with pytest.raises(llm.ModelError):
        llm.ask_model("s", "p")
