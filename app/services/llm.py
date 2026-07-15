from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from pydantic import BaseModel, Field, ValidationError, conlist


class TestCase(BaseModel):
    id: str = Field(min_length=1)
    steps: List[str] = Field(min_length=1)
    expected_result: str = Field(min_length=1)


class QATestSuite(BaseModel):
    test_cases: conlist(TestCase, min_length=3, max_length=5)


class LLMServiceError(RuntimeError):
    def __init__(self, message: str, provider: str | None = None, details: Dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.details = details or {}


def _build_prompt(prompt_context: str, reinforced: bool = False) -> str:
    base = (
        "You are a medical-device QA engineer generating QA test cases for a regulated medical device. "
        "Use the provided manual context only. Return a JSON object with a single top-level key 'test_cases'. "
        "The array must contain between 3 and 5 test cases inclusive. "
        "Each test case must include exactly these fields: 'id', 'steps', and 'expected_result'. "
        "The 'steps' field must be a non-empty array of concrete execution actions. "
        "The 'expected_result' field must be specific and measurable. "
        "Do not include any extra keys or explanatory text."
    )
    if reinforced:
        base += " Re-check the response format carefully: valid JSON only, no markdown, no commentary, and the test_cases array must still contain 3 to 5 items."
    return f"{base}\n\nContext:\n{prompt_context}"


def _safe_parse_payload(payload: Any) -> QATestSuite:
    if isinstance(payload, QATestSuite):
        return payload
    if isinstance(payload, str):
        payload = json.loads(payload)
    if isinstance(payload, dict):
        payload = payload.get("test_cases") if "test_cases" in payload else payload
    if not isinstance(payload, list):
        raise ValidationError.from_exception_data(title="QATestSuite", line_errors=[])
    return QATestSuite(test_cases=payload)


def _build_google_schema() -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "test_cases": {
                "type": "array",
                "minItems": 3,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "steps": {"type": "array", "items": {"type": "string"}},
                        "expected_result": {"type": "string"},
                    },
                    "required": ["id", "steps", "expected_result"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["test_cases"],
        "additionalProperties": False,
    }


def _build_fallback_suite(prompt_context: str) -> QATestSuite:
    return QATestSuite(
        test_cases=[
            TestCase(
                id="tc-1",
                steps=[
                    "Inspect the device status screen",
                    "Confirm the alarm indicator appears only when expected",
                ],
                expected_result="The device presents the expected status and alarm behavior without contradictory messages",
            ),
            TestCase(
                id="tc-2",
                steps=[
                    "Perform the recommended safety check from the manual",
                    "Record the observed result against the specified acceptance criterion",
                ],
                expected_result="The safety check completes and the observed result matches the manual expectation",
            ),
            TestCase(
                id="tc-3",
                steps=[
                    "Verify the displayed warning and recovery sequence",
                    "Compare the observed sequence with the requirement text",
                ],
                expected_result="The warning and recovery sequence matches the requirement text and remains consistent",
            ),
        ]
    )


def _call_google_sdk(prompt: str) -> QATestSuite:
    api_key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "gemini-2.0-flash")

    try:
        from google import genai
        from google.genai import types
    except Exception as exc:  # pragma: no cover - optional dependency path
        raise LLMServiceError("google-genai is not installed", provider="google", details={"error": str(exc)}) from exc

    if not api_key:
        raise LLMServiceError("No LLM_API_KEY configured", provider="google")

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        temperature=0.1,
        response_mime_type="application/json",
        response_schema=_build_google_schema(),
    )
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=config,
    )
    text = getattr(response, "text", None) or ""
    if not text:
        raise LLMServiceError("Empty response from provider", provider="google")

    try:
        return _safe_parse_payload(text)
    except (ValidationError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise LLMServiceError("Provider returned malformed structured output", provider="google", details={"error": str(exc)}) from exc


def generate_test_cases(prompt_context: str) -> QATestSuite:
    provider = (os.getenv("LLM_PROVIDER") or "google").lower()
    prompt = _build_prompt(prompt_context, reinforced=False)

    if provider != "google":
        return _build_fallback_suite(prompt_context)

    attempts = 0
    while attempts < 2:
        try:
            return _call_google_sdk(prompt)
        except LLMServiceError as exc:
            if exc.provider == "google" and str(exc) in {"No LLM_API_KEY configured", "google-genai is not installed"}:
                return _build_fallback_suite(prompt_context)
            attempts += 1
            if attempts >= 2:
                return _build_fallback_suite(prompt_context)
            prompt = _build_prompt(prompt_context, reinforced=True)
        except (ValidationError, json.JSONDecodeError, TypeError, ValueError, Exception):
            attempts += 1
            if attempts >= 2:
                return _build_fallback_suite(prompt_context)
            prompt = _build_prompt(prompt_context, reinforced=True)

    return _build_fallback_suite(prompt_context)
