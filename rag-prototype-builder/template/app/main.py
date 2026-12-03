"""FastAPI app. The server decides which folders each user may search."""
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import answer, llm, store, view

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


class Ask(BaseModel):
    user_id: str
    question: str


def create_app(docs_dir: Path = ROOT / "data/docs", users_file: Path = ROOT / "data/users.json",
               db_path: Path = ROOT / ".index/passages.db") -> FastAPI:
    app = FastAPI()
    store.build_index(docs_dir, db_path)
    users = json.loads(users_file.read_text(encoding="utf-8"))["users"]
    folders = sorted(d.name for d in docs_dir.iterdir() if d.is_dir())
    suggested_file = users_file.parent / "suggested.json"
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.get("/")
    def page():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/api/users")
    def list_users():
        return {"users": sorted(users), "login": "simulated", "roles": {u: users[u].get("role", "") for u in users}}

    @app.get("/api/health")
    def health():
        return {"index_chunks": store.stats(db_path)[0], "llm_is_test_stub": False}

    @app.get("/api/suggestions")
    def suggestions():  # demo questions for the page; made-up data
        if not suggested_file.exists():
            return {"suggestions": []}
        return {"suggestions": json.loads(suggested_file.read_text(encoding="utf-8"))}

    @app.post("/api/ask")
    def ask(body: Ask):
        user = users.get(body.user_id)
        if user is None:
            return JSONResponse({"error": "unknown user"}, status_code=403)
        allowed = user.get("allowed_folders", [])
        t0 = time.perf_counter()
        try:
            passages = store.search(db_path, body.question, allowed, int(os.getenv("TOP_K", "5")))
            t1 = time.perf_counter()
            result = answer.answer(body.question, passages, llm.ask_model)
        except llm.ModelError as e:
            return JSONResponse({"error": f"model call failed ({e})"}, status_code=502)
        searched = folders if "*" in allowed else [f for f in folders if f in allowed]
        return view.build(body.question, body.user_id, result, passages, searched,
                          [f for f in folders if f not in searched], store.stats(db_path)[1],
                          os.getenv("LLM_MODEL") or "claude-opus-5-5",
                          (t1 - t0) * 1000, (time.perf_counter() - t1) * 1000)

    return app


app = create_app()
