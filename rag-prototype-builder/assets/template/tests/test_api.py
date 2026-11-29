"""API contract, authorization at the HTTP boundary, error reporting, and frontend escaping."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def client(rag, monkeypatch):
    import backend.api as api

    monkeypatch.setattr(api, "_rag", rag)
    return TestClient(api.app)


def test_health_reports_stub_and_index(client):
    h = client.get("/api/health").json()
    assert h["llm_is_test_stub"] is True and h["index_chunks"] > 0


def test_users_list_exposes_no_permissions(client):
    users = client.get("/api/users").json()
    assert {"id", "role"} == set(users[0]) and {u["id"] for u in users} >= {"admin", "alice", "bob"}


def test_ask_returns_contract(client):
    r = client.post("/api/ask", json={"user_id": "admin", "question": "What is the return window for kayaks?"})
    assert r.status_code == 200
    body = r.json()
    assert {"answer", "abstained", "citations", "retrieved", "llm_is_test_stub", "llm_served", "numbers_checked",
            "searched_folders", "unsearched_folders", "ignored_instructions"} <= set(body)
    assert {"doc_id", "position"} <= set(body["retrieved"][0])


def test_unknown_user_gets_403(client):
    r = client.post("/api/ask", json={"user_id": "mallory", "question": "hi"})
    assert r.status_code == 403


def test_client_cannot_send_its_own_filters(client):
    r = client.post("/api/ask", json={"user_id": "alice", "question": "kayak warranty", "filters": {"folder": "*"}})
    assert r.status_code == 422


ACCESS = re.compile(r"(?:^|[^a-z])(filter|folder|group|role|permission|scope|allowed)s?(?:[^a-z]|$)", re.I)


def unsafe_inputs(spec: dict) -> list[str]:
    """Request inputs that could carry access rules, read from the schema FastAPI generates. It uses
    the names clients really send, so aliases and models defined in other files are covered."""
    found: list[str] = []

    def check_name(where: str, name: str) -> None:
        if ACCESS.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name)):
            found.append(f"{where}: {name}")

    def walk(where: str, schema: dict, seen: tuple = ()) -> None:
        ref = schema.get("$ref")
        if ref:
            if ref not in seen:
                walk(where, spec["components"]["schemas"][ref.rsplit("/", 1)[1]], (*seen, ref))
            return
        options = [*schema.get("anyOf", []), *schema.get("oneOf", []), *schema.get("allOf", [])]
        if not options and "type" not in schema and "enum" not in schema and "const" not in schema:
            found.append(f"{where}: accepts anything")
        if schema.get("type") == "object" and schema.get("additionalProperties") is not False:
            found.append(f"{where}: accepts extra fields")
        for name, child in schema.get("properties", {}).items():
            check_name(where, name)
            walk(f"{where}.{name}", child, seen)
        for child in [*options, *([schema["items"]] if "items" in schema else [])]:
            walk(where, child, seen)

    for path, methods in spec["paths"].items():
        for verb, op in methods.items():
            for param in op.get("parameters", []):
                check_name(f"{verb} {path}", param["name"])
            for body in op.get("requestBody", {}).get("content", {}).values():
                walk(f"{verb} {path}", body.get("schema", {}))
    return found


class Aliased(BaseModel):  # an unsafe model for the test below
    model_config = ConfigDict(extra="forbid")
    q2: list[str] = Field(default=[], alias="allowedFolders")


def test_no_route_accepts_access_rules_or_unstructured_json(client):
    assert unsafe_inputs(client.app.openapi()) == []


def test_the_request_schema_check_catches_unsafe_routes():
    bad = FastAPI()

    @bad.post("/raw")
    def raw(payload: dict): ...

    @bad.post("/alias")
    def alias(req: Aliased): ...

    @bad.get("/query")
    def query(q: str = Query(alias="x-folders")): ...

    found = " | ".join(unsafe_inputs(bad.openapi()))
    assert "post /raw: accepts extra fields" in found and "allowedFolders" in found and "x-folders" in found


def test_authorization_enforced_over_http(client):
    body = client.post("/api/ask", json={"user_id": "alice", "question": "Ridgeline 12 Touring Kayak warranty"}).json()
    assert not any(p["source"].startswith("catalog/") for p in body["retrieved"])


def test_provider_failure_is_reported_not_faked(client, rag, monkeypatch):
    def broken(*_a, **_k):
        raise ConnectionError("provider down")

    monkeypatch.setattr(rag.llm, "complete", broken)
    r = client.post("/api/ask", json={"user_id": "admin", "question": "What is the return window for kayaks?"})
    assert r.status_code == 502 and "ConnectionError" in r.json()["detail"]


def test_provider_error_details_stay_in_the_server_log(client, rag, monkeypatch, caplog):
    def broken(*_a, **_k):
        raise RuntimeError("401 for https://my-company.openai.azure.com/deployments/secret-name")

    monkeypatch.setattr(rag.llm, "complete", broken)
    r = client.post("/api/ask", json={"user_id": "admin", "question": "What is the return window for kayaks?"})
    assert r.status_code == 502 and "my-company" not in r.text and "RuntimeError" in r.json()["detail"]
    assert "my-company" in caplog.text  # the owner can still see the real cause


def test_frontend_is_served_and_never_uses_innerhtml(client):
    assert client.get("/").status_code == 200 and client.get("/static/app.js").status_code == 200
    js = (ROOT / "frontend" / "app.js").read_text()
    assert "innerHTML" not in js.replace("never innerHTML", "")
    assert "http://" not in (ROOT / "frontend" / "index.html").read_text()  # no external CDN
