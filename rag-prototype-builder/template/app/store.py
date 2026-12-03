"""Load documents, chunk them by heading, and search them.
SEARCH_MODE=bm25 (default): keyword search with SQLite FTS5.
SEARCH_MODE=hybrid: BM25 + Chroma vectors, merged with RRF. Needs `uv pip install chromadb`.
Access rule: the user's folders filter rows inside each query, before the top results."""
import csv
import os
import re
import sqlite3
from pathlib import Path

CHUNK_CHARS = 1000
OVERLAP_CHARS = 200  # last sentences of a chunk are repeated at the start of the next one
STOP = set("a an and are as at be by can do does for from how i in is it of on or the this to what when where which who why with you your".split())
HEADING = re.compile(r"^#{1,6} |^\d+(\.\d+)* [A-Z]")  # "# Returns" or "2.1 Returns"
EMBED = None  # Chroma embedding function. None = Chroma's local default model. Tests use a fake.


def read_file(path: Path) -> list[tuple[str, int]]:
    """(text, page) pieces from one file. Page is 0 except for PDFs."""
    suffix = path.suffix.lower()
    if suffix in (".md", ".txt"):
        return [(path.read_text(encoding="utf-8"), 0)]
    if suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as f:
            return [("; ".join(f"{k}: {v}" for k, v in row.items()), 0) for row in csv.DictReader(f)]
    if suffix == ".pdf":
        from pypdf import PdfReader
        return [(page.extract_text() or "", n) for n, page in enumerate(PdfReader(path).pages, 1)]
    return []


def sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", text.strip())


def overlap(text: str) -> str:
    """The last whole sentences of text, up to OVERLAP_CHARS."""
    tail = ""
    for s in reversed(sentences(text)):
        if len(tail) + len(s) > OVERLAP_CHARS:
            break
        tail = f"{s} {tail}".strip()
    return tail


def chunk(text: str) -> list[str]:
    """One section per heading. Each section is packed into chunks of up to CHUNK_CHARS,
    with overlap between chunks, and each chunk starts with its section's heading."""
    sections, title, body = [], "", []
    for line in text.splitlines():
        if HEADING.match(line):
            sections.append((title, "\n".join(body)))
            title, body = line.lstrip("# ").strip(), []
        else:
            body.append(line)
    sections.append((title, "\n".join(body)))

    out = []
    for title, body in sections:
        pieces = []
        for para in re.split(r"\n\s*\n", body.strip()):
            pieces += sentences(para) if len(para) > CHUNK_CHARS else [para]
        current = ""
        for piece in filter(str.strip, pieces):
            if current and len(current) + len(piece) > CHUNK_CHARS:
                out.append(f"{title}\n{current}".strip())
                current = overlap(current)
            current = f"{current}\n\n{piece}".strip()
        if current:
            out.append(f"{title}\n{current}".strip())
    return out


def hybrid() -> bool:
    return os.getenv("SEARCH_MODE", "bm25") == "hybrid"


def vector_store(db_path: Path):
    import chromadb
    client = chromadb.PersistentClient(path=str(db_path.with_suffix(".chroma")))
    return client.get_or_create_collection("passages", **({"embedding_function": EMBED} if EMBED else {}))


def build_index(docs_dir: Path, db_path: Path) -> int:
    """Rebuild the index. Each top-level folder under docs_dir is one access group."""
    rows = []
    for path in sorted(p for p in docs_dir.rglob("*") if p.is_file()):
        parts = path.relative_to(docs_dir).parts
        folder = parts[0] if len(parts) > 1 else ""
        for text, page in read_file(path):
            rows += [(c, path.name, folder, page) for c in chunk(text)]

    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("CREATE VIRTUAL TABLE passages USING fts5(text, source UNINDEXED, folder UNINDEXED, page UNINDEXED)")
    con.executemany("INSERT INTO passages VALUES (?, ?, ?, ?)", rows)
    con.commit()
    con.close()

    if hybrid() and rows:
        store = vector_store(db_path)
        if store.count():
            store.delete(ids=store.get()["ids"])  # rebuild from scratch
        store.add(ids=[str(i) for i in range(len(rows))], documents=[r[0] for r in rows],
                  metadatas=[{"source": s, "folder": f, "page": p} for _, s, f, p in rows])
    return len(rows)


def keyword_search(db_path: Path, question: str, folders: list[str], n: int) -> list[tuple]:
    terms = [t for t in re.findall(r"\w+", question.lower()) if t not in STOP]
    if not terms:
        return []
    sql = "SELECT text, source, folder, page FROM passages WHERE passages MATCH ?"
    params: list = [" OR ".join(f'"{t}"' for t in terms)]  # quoted so punctuation can't break FTS5
    if "*" not in folders:
        sql += f" AND folder IN ({','.join('?' * len(folders))})"
        params += folders
    con = sqlite3.connect(db_path)
    rows = con.execute(sql + " ORDER BY bm25(passages) LIMIT ?", params + [n]).fetchall()
    con.close()
    return rows


def vector_search(db_path: Path, question: str, folders: list[str], n: int) -> list[tuple]:
    where = None if "*" in folders else {"folder": {"$in": folders}}
    r = vector_store(db_path).query(query_texts=[question], n_results=n, where=where)
    return [(t, m["source"], m["folder"], m["page"]) for t, m in zip(r["documents"][0], r["metadatas"][0])]


def search(db_path: Path, question: str, folders: list[str], k: int = 5) -> list[dict]:
    """Top-k passages the user may see."""
    if not folders:
        return []
    if hybrid():
        # Reciprocal rank fusion: a passage scores 1/(60 + rank) in each list it appears in.
        scores: dict[tuple, float] = {}
        for results in (keyword_search(db_path, question, folders, k * 4),
                        vector_search(db_path, question, folders, k * 4)):
            for rank, row in enumerate(results, 1):
                scores[row] = scores.get(row, 0) + 1 / (60 + rank)
        rows = sorted(scores, key=scores.get, reverse=True)[:k]
    else:
        rows = keyword_search(db_path, question, folders, k)
    return [{"id": f"P{i}", "text": t, "source": s, "folder": f, "page": p}
            for i, (t, s, f, p) in enumerate(rows, 1)]


def stats(db_path: Path) -> tuple[int, dict]:
    """(number of chunks, first row per source file). Used by the reader page."""
    con = sqlite3.connect(db_path)
    total = con.execute("SELECT count(*) FROM passages").fetchone()[0]
    first = dict(con.execute("SELECT source, min(rowid) FROM passages GROUP BY source").fetchall())
    con.close()
    return total, first
