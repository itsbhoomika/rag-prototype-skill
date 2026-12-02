#!/usr/bin/env python3
"""Copy the RAG template into an empty folder: python3 scaffold.py PROJECT_DIR"""
import shutil
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "template"
RENAMES = {"env.example": ".env.example", "gitignore": ".gitignore"}

if len(sys.argv) != 2:
    sys.exit(__doc__)
target = Path(sys.argv[1]).resolve()
if target.exists() and any(p.name != ".git" for p in target.iterdir()):
    sys.exit(f"{target} is not empty. Nothing was copied.")
shutil.copytree(TEMPLATE, target, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", ".venv", ".index", "eval_runs", ".pytest_cache", ".env"))
for old, new in RENAMES.items():
    (target / old).rename(target / new)
print(f"Created {target}")
