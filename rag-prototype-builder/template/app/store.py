"""Load documents into SQLite and search them with BM25 (SQLite FTS5).
Access rule: the user's folders filter rows inside the SQL query, before LIMIT."""
import csv
import re
import sqlite3
from pathlib import Path

CHUNK_CHARS = 1000
STOP = set("a an and are as at be by can do does for from how i in is it of on or the this to what when where which who why with you your".split())


def read_file(path: Path) -> list[str]:
    """Text pieces from one file: whole text, one per PDF page, or one per CSV row."""
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return [path.read_text(encoding="utf-8")]
    if suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as f:
            return ["; ".join(f"{k}: {v}" for k, v in row.items()) for row in csv.DictReader(f)]
    if suffix == ".pdf":
        from pypdf import PdfReader
        return [page.extract_text() or "" for page in PdfReader(path).pages]
    return []


def chunk(text: str) -> list[str]:
    """Pack paragraphs into chunks of up to CHUNK_CHARS characters."""
    out, current = [], ""
    for para in re.split(r"\n\s*\n", text):
        if current and len(current) + len(para) > CHUNK_CHARS:
            out.append(current.strip())
            current = ""
        current += para + "\n\n"
    if current.strip():
        out.append(current.strip())
    return out


def build_index(docs_dir: Path, db_path: Path) -> int:
    """Rebuild the index. Each top-level folder under docs_dir is one access group."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("CREATE VIRTUAL TABLE passages USING fts5(text, source UNINDEXED, folder UNINDEXED)")
    count = 0
    for path in sorted(p for p in docs_dir.rglob("*") if p.is_file()):
        parts = path.relative_to(docs_dir).parts
        folder = parts[0] if len(parts) > 1 else ""
        for piece in read_file(path):
            for text in chunk(piece):
                con.execute("INSERT INTO passages VALUES (?, ?, ?)", (text, path.name, folder))
                count += 1
    con.commit()
    con.close()
    return count


def search(db_path: Path, question: str, folders: list[str], k: int = 5) -> list[dict]:
    """Top-k BM25 passages the user may see. Terms are quoted so punctuation can't break FTS5."""
    terms = [t for t in re.findall(r"\w+", question.lower()) if t not in STOP]
    if not terms or not folders:
        return []
    sql = "SELECT text, source, folder FROM passages WHERE passages MATCH ?"
    params: list = [" OR ".join(f'"{t}"' for t in terms)]
    if "*" not in folders:
        sql += f" AND folder IN ({','.join('?' * len(folders))})"
        params += folders
    sql += " ORDER BY bm25(passages) LIMIT ?"
    con = sqlite3.connect(db_path)
    rows = con.execute(sql, params + [k]).fetchall()
    con.close()
    return [{"id": f"P{i}", "text": t, "source": s, "folder": f} for i, (t, s, f) in enumerate(rows, 1)]
