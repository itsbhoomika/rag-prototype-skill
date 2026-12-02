"""The only module that calls a model. Settings come from .env."""
import os

import anthropic

SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "abstain": {"type": "boolean"},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "quote": {"type": "string"}},
                "required": ["id", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer", "abstain", "citations"],
    "additionalProperties": False,
}


class ModelError(Exception):
    pass


def ask_model(system: str, prompt: str) -> str:
    """One call. Returns the model's JSON text, or raises ModelError."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise ModelError("no ANTHROPIC_API_KEY in .env")
    try:
        response = anthropic.Anthropic().messages.create(
            model=os.getenv("LLM_MODEL", "claude-opus-5-5"),
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": os.getenv("LLM_EFFORT", "low"),
                           "format": {"type": "json_schema", "schema": SCHEMA}},
        )
    except anthropic.AnthropicError as e:
        raise ModelError(type(e).__name__) from e
    if response.stop_reason != "end_turn":
        raise ModelError(f"stop_reason={response.stop_reason}")
    return next(b.text for b in response.content if b.type == "text")
