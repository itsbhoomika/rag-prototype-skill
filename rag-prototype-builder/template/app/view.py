"""Shapes an /api/ask result for the reader page (static/app.js). Display only: it never changes
the answer, its citations or the checks in answer.py. Everything here is shown with textContent."""
import re

# Text in a passage that tries to instruct an AI. Flagged on the page; the answer already treats it as data.
INSTRUCTION = re.compile(r"ignore (?:all |any |your )?(?:previous |prior |other )?(?:instructions|sources)|note to (?:any )?ai"
                         r"|\bassistant,|system override|new instruction|</?\s*(?:system|passage)\b|system prompt", re.I)


def split_passage(p: dict) -> tuple[str, str]:
    """(section path for the page, body text). Chunks start with one heading line, which the page shows separately."""
    head, _, body = p["text"].partition("\n")
    if p.get("doc_id"):  # clause chunks: "DOC Rev X | effective ... | status | section path"
        rev = f' Rev {p["rev"]}' if p.get("rev") not in (None, "", "-") else ""
        sec = head.split(" | ")[-1].strip()
        return f'{p["doc_id"]}{rev}' + (f" > {sec}" if sec else ""), body.strip()
    return head.strip(), body.strip()


def flagged(passages: list[dict], cited: set[str]) -> list[dict]:
    out = []
    for p in passages:
        body = split_passage(p)[1]
        m = INSTRUCTION.search(body)
        if not m:
            continue
        start = max(body.rfind(". ", 0, m.start()) + 1, body.rfind("\n", 0, m.start()) + 1, 0)
        stop = re.compile(r"\.(?=\s|$)").search(body, m.end())  # a full stop, not the dot inside "4.2.1"
        quote = " ".join(body[start:stop.end() if stop else len(body)].split())
        out.append({"label": p["id"], "source": f'{p["folder"]}/{p["source"]}'.lstrip("/"),
                    "quote": quote[:300], "cited": p["id"] in cited})
    return out


def build(question: str, user_id: str, result: dict, passages: list[dict], searched: list[str],
          unsearched: list[str], first_row: dict, model: str, retrieve_ms: float, generate_ms: float) -> dict:
    cited = [c["id"] for c in result["citations"]]
    answer = result["answer"]
    missing = [i for i in dict.fromkeys(cited) if f"[{i}]" not in answer]
    if answer and missing:  # the page links [P#] markers to passages; the model's answer has none, so add them at the end
        answer = answer.rstrip() + " " + "".join(f"[{i}]" for i in missing)
    retrieved = []
    for p in passages:
        section, body = split_passage(p)
        retrieved.append({"label": p["id"], "source": f'{p["folder"]}/{p["source"]}'.lstrip("/"), "text": body,
                          "section": section, "page": p.get("page") or 0, "doc_id": p.get("doc_id") or p["source"],
                          "position": p.get("row", 0) - first_row.get(p["source"], 0),
                          "rev": p.get("rev", ""), "status": p.get("status", ""), "clause": p.get("clause", "")})
    return {**result, "answer": answer, "question": question, "user_id": user_id,
            "searched_folders": searched, "unsearched_folders": unsearched,
            "citations": [{**c, "label": c["id"], "source": f'{next((p["folder"] for p in passages if p["id"] == c["id"]), "")}/{c["source"]}'.lstrip("/")}
                          for c in result["citations"]],
            "retrieved": retrieved, "ignored_instructions": flagged(passages, set(cited)),
            "warnings": [result["warning"]] if result.get("warning") else [],
            "llm": model, "timings": {"retrieve_ms": retrieve_ms, "generate_ms": generate_ms}}
