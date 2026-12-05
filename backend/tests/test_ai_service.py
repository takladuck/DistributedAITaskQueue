import json
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from app.models.task import TaskType


def make_mock_response(text: str, prompt_tokens: int = 25, completion_tokens: int = 40):
    response = MagicMock()
    response.text = text
    usage = MagicMock()
    usage.prompt_token_count = prompt_tokens
    usage.candidates_token_count = completion_tokens
    usage.total_token_count = prompt_tokens + completion_tokens
    response.usage_metadata = usage
    return response


def _mock_client_with_response(response):
    client = MagicMock()
    client.models.generate_content = MagicMock(return_value=response)
    return client


@pytest.mark.asyncio
async def test_text_summarize_output_structure():
    mock_text = "This is a long article about artificial intelligence and its impact on society."
    payload = {"text": mock_text, "max_length": 20}
    summary = "AI impacts society significantly."
    mock_client = _mock_client_with_response(make_mock_response(summary))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.TEXT_SUMMARIZE, payload)
        assert "summary" in result
        assert "original_length" in result
        assert "summary_length" in result
        assert result["original_length"] == len(mock_text.split())
        assert result["_usage"]["total_tokens"] == 65


@pytest.mark.asyncio
async def test_sentiment_analysis_output_structure():
    sentiment_json = json.dumps({
        "sentiment": "POSITIVE",
        "confidence": 0.92,
        "key_phrases": ["great", "excellent"],
        "brief_explanation": "The text is overwhelmingly positive.",
    })
    payload = {"text": "This is a great and excellent product!"}
    mock_client = _mock_client_with_response(make_mock_response(sentiment_json))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.SENTIMENT_ANALYSIS, payload)
        assert result["sentiment"] == "POSITIVE"
        assert "confidence" in result
        assert isinstance(result["key_phrases"], list)
        assert "_usage" in result


@pytest.mark.asyncio
async def test_code_review_output_structure():
    review_json = json.dumps({
        "issues": [{"line": 5, "severity": "WARNING", "message": "Unused variable"}],
        "suggestions": ["Add type hints"],
        "score": 7,
        "summary": "Generally good code with minor issues.",
    })
    payload = {"code": "x = 1\nprint('hello')", "language": "Python"}
    mock_client = _mock_client_with_response(make_mock_response(review_json))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.CODE_REVIEW, payload)
        assert "issues" in result
        assert "score" in result
        assert isinstance(result["issues"], list)
        assert result["score"] == 7


@pytest.mark.asyncio
async def test_data_extraction_output_structure():
    extracted_json = json.dumps({
        "name": "John Doe",
        "email": "john@example.com",
        "phone": None,
    })
    payload = {"text": "My name is John Doe, email john@example.com", "fields": ["name", "email", "phone"]}
    mock_client = _mock_client_with_response(make_mock_response(extracted_json))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.DATA_EXTRACTION, payload)
        assert result["name"] == "John Doe"
        assert result["phone"] is None


@pytest.mark.asyncio
async def test_task_decompose_output_structure():
    plan_json = json.dumps({
        "objective": "Launch RAG service",
        "milestones": [
            {"step": 1, "title": "Ingest pipeline", "owner_role": "Backend", "est_hours": 12, "dependencies": []}
        ],
        "risks": ["Rate limits"],
        "recommended_stack": ["FastAPI", "Redis"],
    })
    payload = {"objective": "Launch RAG service", "constraints": "2 weeks"}
    mock_client = _mock_client_with_response(make_mock_response(plan_json))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.TASK_DECOMPOSE, payload)
        assert result["objective"] == "Launch RAG service"
        assert len(result["milestones"]) == 1
        assert result["recommended_stack"] == ["FastAPI", "Redis"]


@pytest.mark.asyncio
async def test_custom_task_output():
    payload = {"prompt": "Write a haiku about Python."}
    mock_client = _mock_client_with_response(
        make_mock_response("Snakes slither fast\nCode flows like a quiet stream\nBugs are found at last")
    )

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.CUSTOM, payload)
        assert "response" in result
        assert len(result["response"]) > 0


@pytest.mark.asyncio
async def test_json_fallback_on_malformed_model_output():
    """Ensure regex/fence extraction works when model wraps JSON in prose."""
    wrapped = 'Here is the result: ```json\n{"sentiment": "NEUTRAL", "confidence": 0.5, "key_phrases": [], "brief_explanation": "Neutral text."}\n``` That is all.'
    payload = {"text": "The weather is okay."}
    mock_client = _mock_client_with_response(make_mock_response(wrapped))

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        from app.services.ai_service import execute
        result = await execute(TaskType.SENTIMENT_ANALYSIS, payload)
        assert result["sentiment"] == "NEUTRAL"


@pytest.mark.asyncio
async def test_retry_logic_on_api_failure():
    """Gemini fails twice then succeeds on the third attempt."""
    call_count = 0

    def side_effect(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise RuntimeError("Temporary API error")
        return make_mock_response("Python is fast\nElegant and clean code flows\nBugs hide in plain sight")

    payload = {"prompt": "Write a haiku."}
    mock_client = MagicMock()
    mock_client.models.generate_content = side_effect

    with patch("app.services.ai_service.get_client", return_value=mock_client):
        with patch("asyncio.sleep", new_callable=AsyncMock):
            from app.services.ai_service import execute
            result = await execute(TaskType.CUSTOM, payload)
            assert call_count == 3
            assert "response" in result

@pytest.mark.asyncio
async def test_input_profile_counts_repeated_context_without_provider():
    from app.services.ai_service import execute
    with patch("app.services.ai_service.get_client", side_effect=AssertionError):
        result = await execute(TaskType.INPUT_PROFILE, {"text": "a\na\n\u00e9"})
    assert result == {"characters": 5, "utf8_bytes": 6, "words": 3, "nonempty_lines": 3, "duplicate_lines": 1}
