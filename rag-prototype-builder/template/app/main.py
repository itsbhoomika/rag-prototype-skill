"""FastAPI app. The server decides which folders each user may search."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import answer, llm, store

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

    @app.get("/")
    def page():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/api/users")
    def list_users():
        return {"users": sorted(users), "login": "simulated"}

    @app.post("/api/ask")
    def ask(body: Ask):
        user = users.get(body.user_id)
        if user is None:
            return JSONResponse({"error": "unknown user"}, status_code=403)
        passages = store.search(db_path, body.question, user.get("allowed_folders", []),
                                int(os.getenv("TOP_K", "5")))
        try:
            return answer.answer(body.question, passages, llm.ask_model)
        except llm.ModelError as e:
            return JSONResponse({"error": f"model call failed ({e})"}, status_code=502)

    return app


app = create_app()
