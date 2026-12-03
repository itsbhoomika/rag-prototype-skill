"""The only module that calls models: Claude answers, Gemini judges (eval only). Settings come from .env."""
import os

import anthropic
import httpx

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


USAGE = {"claude_in": 0, "claude_out": 0, "gemini_in": 0, "gemini_out": 0}  # token totals, reported by eval.py


class ModelError(Exception):
    pass


def ask_model(system: str, prompt: str) -> str:
    """One Claude call. Returns the model's JSON text, or raises ModelError."""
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
    USAGE["claude_in"] += response.usage.input_tokens
    USAGE["claude_out"] += response.usage.output_tokens
    if response.stop_reason != "end_turn":
        raise ModelError(f"stop_reason={response.stop_reason}")
    return next(b.text for b in response.content if b.type == "text")


def ask_judge(system: str, prompt: str, schema: dict) -> str:
    """One Gemini call for the eval judge, so Claude never grades its own answers.
    Returns JSON text, or raises ModelError."""
    if not os.getenv("GEMINI_API_KEY"):
        raise ModelError("no GEMINI_API_KEY in .env")
    from google import genai
    from google.genai import errors, types
    try:
        response = genai.Client().models.generate_content(
            model=os.getenv("JUDGE_MODEL", "gemini-3.8-flash"),
            contents=prompt,
            config=types.GenerateContentConfig(system_instruction=system, temperature=0,
                                               response_mime_type="application/json",
                                               response_json_schema=schema),
        )
    except (errors.APIError, httpx.HTTPError) as e:
        raise ModelError(f"judge: {type(e).__name__}") from e
    if response.usage_metadata:
        USAGE["gemini_in"] += response.usage_metadata.prompt_token_count or 0
        USAGE["gemini_out"] += response.usage_metadata.candidates_token_count or 0
    if not response.text:
        raise ModelError("judge returned no text")
    return response.text
