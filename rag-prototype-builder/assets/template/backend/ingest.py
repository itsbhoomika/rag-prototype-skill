"""Ingestion: files -> Docs -> Chunks.

Loaders: md/txt, pdf (one Doc per page), csv/tsv and json (rows as 'column: value'), html.
Unknown file types, and files or PDF pages with no text (such as scans), are reported as skipped.
So is text that isn't UTF-8 (or UTF-16 with a byte order mark): guessing the encoding could garble it.
Hidden files and folders (names starting with ".") are ignored.
"""
from __future__ import annotations

import codecs
import csv
import io
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path


@dataclass
class Doc:
    id: str
    source: str              # path relative to the data folder
    text: str
    meta: dict = field(default_factory=dict)


@dataclass
class Chunk:
    id: str                  # "<doc id>::<n>"
    doc_id: str
    source: str
    text: str                # indexed and shown; includes section/table context line
    meta: dict = field(default_factory=dict)


TEXT_TYPES = {".md", ".markdown", ".txt", ".rst"}
SUPPORTED = TEXT_TYPES | {".pdf", ".csv", ".tsv", ".json", ".jsonl", ".html", ".htm"}


# ---------------------------------------------------------------- loading
def load_corpus(root: str | Path) -> tuple[list[Doc], list[str]]:
    """Return (docs, skipped). meta['folder'] is the top-level folder, used for authorization."""
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"Data folder not found: {root}")
    docs: list[Doc] = []
    skipped: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or any(part.startswith(".") for part in rel.split("/")):
            continue
        if path.suffix.lower() not in SUPPORTED:
            skipped.append(rel)
            continue
        base = {"source": rel, "folder": rel.split("/")[0] if "/" in rel else "", "type": path.suffix.lower().lstrip(".")}
        try:
            loaded = _load_file(path, rel)
        except UnicodeDecodeError:
            skipped.append(f"{rel} (not UTF-8: save it as UTF-8 and ingest again)")
            continue
        if not loaded:
            skipped.append(f"{rel} (no text found)")
        for doc in loaded:
            doc.meta = {**base, **doc.meta}
            if doc.text.strip():
                docs.append(doc)
            else:
                skipped.append(f"{doc.id} (no text found)")
    return docs, skipped


def _load_file(path: Path, rel: str) -> list[Doc]:
    suffix = path.suffix.lower()
    if suffix in TEXT_TYPES:
        return [Doc(rel, rel, _read(path), {"kind": "markdown" if suffix in {".md", ".markdown"} else "text"})]
    if suffix == ".pdf":
        from pypdf import PdfReader

        return [
            Doc(f"{rel}#page-{i}", rel, page.extract_text() or "", {"kind": "text", "page": i})
            for i, page in enumerate(PdfReader(str(path)).pages, start=1)
        ]
    if suffix in {".csv", ".tsv"}:
        raw = _read(path)
        delimiter = "\t" if suffix == ".tsv" else _delimiter(raw)
        reader = csv.DictReader(io.StringIO(raw, newline=""), delimiter=delimiter, restkey="extra")
        rows = [_record({k: ", ".join(v) if isinstance(v, list) else v for k, v in r.items()}) for r in reader]
        return [Doc(rel, rel, "\n".join(rows), {"kind": "records"})]
    if suffix in {".json", ".jsonl"}:
        raw = _read(path)
        data = [json.loads(l) for l in raw.splitlines() if l.strip()] if suffix == ".jsonl" else json.loads(raw)
        if _is_records(data):
            return [Doc(rel, rel, "\n".join(_json_record(r) for r in data), {"kind": "records"})]
        lists = {k: v for k, v in data.items() if _is_records(v)} if isinstance(data, dict) else {}
        if lists:  # keep every list, and the fields around them
            rest = _json_record({k: v for k, v in data.items() if k not in lists})
            rows = [f"[{k}] {_json_record(r)}" for k, v in lists.items() for r in v]
            return [Doc(rel, rel, "\n".join(([rest] if rest else []) + rows), {"kind": "records"})]
        return [Doc(rel, rel, json.dumps(data, indent=2, ensure_ascii=False), {"kind": "text"})]
    if suffix in {".html", ".htm"}:
        return [Doc(rel, rel, _html_to_text(_read(path)), {"kind": "text"})]
    return []


def _read(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")  # drops a byte order mark; raises if the text isn't UTF-8


def _delimiter(raw: str) -> str:
    """Comma, unless the header has no commas and another separator splits it into columns."""
    def columns(sep: str) -> int:
        return len(next(csv.reader(io.StringIO(raw, newline=""), delimiter=sep), []))

    if columns(",") > 1:
        return ","
    return max([",", ";", "\t", "|"], key=columns)


def _record(row: dict) -> str:
    """'column: value; column: value' keeps every value next to its header. Line breaks inside a
    value become spaces, because one line is one row."""
    return "; ".join(" ".join(f"{k}: {v}".split()) for k, v in row.items() if v not in (None, ""))


def _is_records(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(x, dict) for x in value)


def _json_record(row: dict) -> str:
    return _record({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()})


class _TextExtractor(HTMLParser):
    # Tags that can sit inside a word. Every other tag separates text: cells with " | ", the rest by line.
    INLINE = set("a abbr b bdi bdo cite code data del dfn em font i ins kbd mark q s samp small span strong sub "
                 "sup time tt u var wbr".split())
    CELL = {"td", "th"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        else:
            self._separate(tag)
        if tag in {"h1", "h2", "h3"}:
            self.parts.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        else:
            self._separate(tag)

    def _separate(self, tag):
        if tag in self.CELL:
            self.parts.append(" | ")
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    lines = [" | ".join(c for c in (" ".join(cell.split()) for cell in l.split(" | ")) if c)
             for l in "".join(parser.parts).splitlines()]
    return "\n".join(l for l in lines if l)


# ---------------------------------------------------------------- chunking
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def chunk_docs(docs: list[Doc], size: int = 1200, overlap: int = 150) -> list[Chunk]:
    chunks: list[Chunk] = []
    for doc in docs:
        kind = doc.meta.get("kind")
        if kind == "records":
            pieces = [(f"Records from {doc.source}", p) for p in _pack(doc.text.splitlines(), size, 0, split=False)]
        elif kind == "markdown":
            pieces = [(h, p) for h, body in _sections(doc.text) for p in _pack(_paragraphs(body), size, overlap)]
        else:
            pieces = [("", p) for p in _pack(_paragraphs(doc.text), size, overlap)]
        for n, (heading, body) in enumerate(pieces):
            text = f"{heading}\n{body}" if heading else body
            chunks.append(Chunk(f"{doc.id}::{n}", doc.id, doc.source, text.strip(), {**doc.meta, "section": heading}))
    return [c for c in chunks if c.text]


def _sections(text: str) -> list[tuple[str, str]]:
    """Split markdown on headings; keep the heading path ('Returns > Kayaks') as context.
    A "#" line inside a fenced code block is code, not a heading."""
    path: list[tuple[int, str]] = []  # (level, title), so a skipped level (# then ###) nests correctly
    fence = ""
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        f = FENCE.match(line)
        if f and not fence:
            fence = f.group(1)
        elif f and f.group(1).startswith(fence) and not f.group(2).strip():
            fence = ""  # closed by the same character, at least as long
        m = None if fence or f else HEADING.match(line)
        if m:
            level = len(m.group(1))
            path = [(n, title) for n, title in path if n < level] + [(level, m.group(2))]
            sections.append((" > ".join(title for _, title in path), []))
        else:
            sections[-1][1].append(line)
    return [(h, "\n".join(ls).strip()) for h, ls in sections if "\n".join(ls).strip()]


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _split_long(piece: str, size: int) -> list[str]:
    if len(piece) <= size:
        return [piece]
    out, cur = [], ""
    for s in re.split(r"(?<=[.!?])\s+", piece):
        if len(s) > size and cur:  # flush what came before, so the text stays in order
            out.append(cur)
            cur = ""
        while len(s) > size:
            out.append(s[:size])
            s = s[size:]
        if cur and len(cur) + len(s) + 1 > size:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    return out + ([cur] if cur else [])


def _pack(units: list[str], size: int, overlap: int, split: bool = True) -> list[str]:
    """Greedily pack paragraphs/rows into chunks of at most `size` characters, carrying up to
    `overlap` characters forward (fewer if they wouldn't fit). With split=False (table rows) a
    unit is never cut, so one row longer than `size` becomes its own larger chunk. The heading
    line added by chunk_docs() comes on top of `size`."""
    out: list[str] = []
    cur = ""
    for p in (p for u in units for p in (_split_long(u, size) if split else [u])):
        if cur and len(cur) + len(p) + 2 > size:
            out.append(cur)
            room = min(overlap, size - len(p) - 2)
            tail = cur[-room:] if room > 0 else ""
            cur = f"{tail}\n\n{p}".strip() if tail else p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    return out + ([cur] if cur else [])
