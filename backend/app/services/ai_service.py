import asyncio
import json
import re
from typing import Any, Optional
from google import genai
from google.genai import types
from app.config import settings
from app.models.task import TaskType

_client: Optional[genai.Client] = None


def get_client() -> genai.Client:
    """Lazily initialize the unified Google GenAI client."""
    global _client
    if _client is None:
        if not settings.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        _client = genai.Client(api_key=settings.GEMINI_API_KEY)
    return _client


def _extract_json(text: str) -> dict | list:
    """Try to extract JSON from a string, even if surrounded by extra prose or markdown fences."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", cleaned)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Could not extract valid JSON from model response: {text[:200]}")


def _extract_usage(response: Any) -> dict[str, Any]:
    """Extract token usage telemetry from a GenAI response when available."""
    meta = getattr(response, "usage_metadata", None)
    prompt_tokens = getattr(meta, "prompt_token_count", 0) or 0
    completion_tokens = getattr(meta, "candidates_token_count", 0) or 0
    total_tokens = getattr(meta, "total_token_count", 0) or (prompt_tokens + completion_tokens)
    return {
        "model": settings.GEMINI_MODEL,
        "prompt_tokens": int(prompt_tokens),
        "completion_tokens": int(completion_tokens),
        "total_tokens": int(total_tokens),
    }


async def _call_gemini_with_retry(
    prompt: str,
    json_mode: bool = False,
    max_retries: int = 3,
) -> tuple[str, dict[str, Any]]:
    """Call Gemini with exponential backoff on failure and return (text, usage_metadata)."""
    client = get_client()
    config = (
        types.GenerateContentConfig(response_mime_type="application/json")
        if json_mode
        else None
    )

    last_exc = None
    for attempt in range(max_retries):
        try:
            def _invoke():
                kwargs = {
                    "model": settings.GEMINI_MODEL,
                    "contents": prompt,
                }
                if config is not None:
                    kwargs["config"] = config
                return client.models.generate_content(**kwargs)

            response = await asyncio.to_thread(_invoke)
            return response.text or "", _extract_usage(response)
        except Exception as exc:
            last_exc = exc
            wait = 2 ** attempt
            await asyncio.sleep(wait)
    raise RuntimeError(f"Gemini API failed after {max_retries} retries: {last_exc}")


async def execute(task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch to the correct task handler and return structured result with token telemetry."""
    handlers = {
        TaskType.TEXT_SUMMARIZE: _summarize,
        TaskType.SENTIMENT_ANALYSIS: _sentiment,
        TaskType.CODE_REVIEW: _code_review,
        TaskType.DATA_EXTRACTION: _data_extraction,
        TaskType.TASK_DECOMPOSE: _task_decompose,
        TaskType.INPUT_PROFILE: _input_profile,
        TaskType.CUSTOM: _custom,
    }
    handler = handlers.get(task_type)
    if not handler:
        raise ValueError(f"Unknown task type: {task_type}")
    return await handler(payload)


async def _summarize(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text", "")
    max_length = payload.get("max_length", 150)
    prompt = (
        f"Summarize the following text in {max_length} words or fewer. "
        "Be concise and preserve key information. Return only the summary, no preamble.\n\n"
        f"{text}"
    )
    summary, usage = await _call_gemini_with_retry(prompt, json_mode=False)
    summary = summary.strip()
    return {
        "summary": summary,
        "original_length": len(text.split()),
        "summary_length": len(summary.split()),
        "_usage": usage,
    }


async def _sentiment(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text", "")
    prompt = (
        "Analyze the sentiment of this text. Return a JSON object with: "
        "sentiment (POSITIVE/NEGATIVE/NEUTRAL), confidence (0.0-1.0), "
        "key_phrases (array of strings driving sentiment), "
        "brief_explanation (one sentence). Return ONLY valid JSON.\n\n"
        f"{text}"
    )
    raw, usage = await _call_gemini_with_retry(prompt, json_mode=True)
    parsed = _extract_json(raw)
    if isinstance(parsed, dict):
        parsed["_usage"] = usage
    return parsed


async def _code_review(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload.get("code", "")
    language = payload.get("language", "Python")
    prompt = (
        f"Review this {language} code. Return a JSON object with: "
        "issues (array of {line, severity: INFO/WARNING/ERROR, message}), "
        "suggestions (array of strings), score (0-10), summary (string). "
        "Return ONLY valid JSON.\n\n"
        f"{code}"
    )
    raw, usage = await _call_gemini_with_retry(prompt, json_mode=True)
    parsed = _extract_json(raw)
    if isinstance(parsed, dict):
        parsed["_usage"] = usage
    return parsed


async def _data_extraction(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text", "")
    fields = payload.get("fields", [])
    fields_str = ", ".join(fields)
    prompt = (
        f"Extract the following fields from the text: {fields_str}. "
        "Return a JSON object where each key is a field name and value is the extracted data "
        "or null if not found. Return ONLY valid JSON.\n\n"
        f"{text}"
    )
    raw, usage = await _call_gemini_with_retry(prompt, json_mode=True)
    parsed = _extract_json(raw)
    if isinstance(parsed, dict):
        parsed["_usage"] = usage
    return parsed


async def _task_decompose(payload: dict[str, Any]) -> dict[str, Any]:
    objective = payload.get("objective", "")
    constraints = payload.get("constraints", "")
    prompt = (
        "Decompose this engineering/project objective into an actionable execution plan. "
        "Return a JSON object with: "
        "objective (string), "
        "milestones (array of {step: int, title: string, owner_role: string, est_hours: number, dependencies: array of int}), "
        "risks (array of strings), "
        "recommended_stack (array of strings). "
        "Return ONLY valid JSON.\n\n"
        f"Objective: {objective}\n"
        f"Constraints: {constraints or 'None specified'}"
    )
    raw, usage = await _call_gemini_with_retry(prompt, json_mode=True)
    parsed = _extract_json(raw)
    if isinstance(parsed, dict):
        parsed["_usage"] = usage
    return parsed


async def _input_profile(payload: dict[str, Any]) -> dict[str, Any]:
    """Measure prompt size and repetition locally before sending text to a model."""
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Input profile requires non-empty text")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {
        "characters": len(text),
        "utf8_bytes": len(text.encode("utf-8")),
        "words": len(text.split()),
        "nonempty_lines": len(lines),
        "duplicate_lines": len(lines) - len(set(lines)),
    }


async def _custom(payload: dict[str, Any]) -> dict[str, Any]:
    prompt = payload.get("prompt", "")
    response, usage = await _call_gemini_with_retry(prompt, json_mode=False)
    return {"response": response.strip(), "_usage": usage}
