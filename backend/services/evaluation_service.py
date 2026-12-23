import json
import logging
import os
from typing import List
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

FALLBACK_GEMINI_MODEL = "gemini-3.1-flash-lite"


class EvaluationError(RuntimeError):
    pass


class EvaluationConfigError(EvaluationError):
    pass


class AnswerEvaluationSchema(BaseModel):
    relevance_score: float = Field(ge=0, le=100)
    technical_score: float = Field(ge=0, le=100)
    conceptual_score: float = Field(ge=0, le=100)
    problem_solving_score: float = Field(ge=0, le=100)
    completeness_score: float = Field(ge=0, le=100)
    overall_content_score: float = Field(ge=0, le=100)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    missing_concepts: List[str] = Field(default_factory=list)
    incorrect_statements: List[str] = Field(default_factory=list)
    improvement_suggestion: str = Field(min_length=5)
    improved_answer: str = Field(min_length=5)


SYSTEM_INSTRUCTION = """
You are an objective technical and behavioral interview evaluator.
Evaluate the candidate's written answer transcript against the interview question, expected concepts, and candidate experience level.

Strict evaluation rules:
1. Score fairly on a 0-100 scale for relevance, technical accuracy, conceptual understanding, problem-solving, completeness, and overall content quality.
2. Do NOT evaluate pronunciation, pauses, speaking speed, or vocal confidence from text.
3. Highlight concrete strengths, weaknesses, missing concepts, and any incorrect statements found in the answer.
4. Provide a practical improvement suggestion and a concise model improved answer.
5. Return valid JSON matching the requested schema.
""".strip()


def _is_configured_key(api_key):
    if not api_key:
        return False
    cleaned = api_key.strip()
    return cleaned not in ("", "your-gemini-api-key-here", "REPLACE_ME")


def evaluate_answer_content(
    question_text,
    answer_text,
    question_type="Technical",
    difficulty="Medium",
    experience_level="Fresher",
    expected_answer_points=None,
    api_key=None,
    model_name=None,
    timeout_seconds=45,
    client=None,
):
    q_text = (question_text or "").strip()
    a_text = (answer_text or "").strip()
    if not q_text or not a_text:
        raise EvaluationError("Both question text and answer transcript are required for evaluation.")

    resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    resolved_model = model_name or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    custom_client_supplied = client is not None
    if client is None:
        if not _is_configured_key(resolved_key):
            raise EvaluationConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in .env and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    expected_lines = (
        "\n".join(f"- {pt}" for pt in expected_answer_points)
        if expected_answer_points
        else "- Evaluate based on standard expectations for the role and difficulty."
    )

    prompt = (
        f"Question Category: {question_type}\n"
        f"Difficulty: {difficulty}\n"
        f"Candidate Experience Level: {experience_level}\n\n"
        f"Interview Question:\n{q_text}\n\n"
        f"Expected Concepts:\n{expected_lines}\n\n"
        f"Candidate Answer Transcript:\n{a_text}"
    )

    def _call_model(target_model):
        return client.models.generate_content(
            model=target_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=AnswerEvaluationSchema,
                temperature=0.2,
            ),
        )

    try:
        response = _call_model(resolved_model)
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        err_text = str(exc)
        logger.warning(
            "Gemini evaluation APIError: status=%s model=%s message=%s",
            status_code,
            resolved_model,
            err_text[:240],
        )

        if (
            not custom_client_supplied
            and status_code in (500, 502, 503, 504)
            and resolved_model != FALLBACK_GEMINI_MODEL
        ):
            try:
                logger.info(
                    "Retrying Gemini evaluation with fallback model=%s",
                    FALLBACK_GEMINI_MODEL,
                )
                response = _call_model(FALLBACK_GEMINI_MODEL)
            except genai_errors.APIError as retry_exc:
                status_code = getattr(retry_exc, "code", None)
                err_text = str(retry_exc)
                logger.warning(
                    "Gemini fallback evaluation APIError: status=%s model=%s message=%s",
                    status_code,
                    FALLBACK_GEMINI_MODEL,
                    err_text[:240],
                )
                exc = retry_exc
            except TimeoutError as retry_exc:
                raise EvaluationError(
                    "Gemini API request timed out while evaluating the answer. Please try again."
                ) from retry_exc
            except Exception as retry_exc:
                logger.exception("Unexpected error during Gemini fallback evaluation")
                raise EvaluationError(
                    "Unable to reach Gemini AI right now for answer evaluation. Please try again."
                ) from retry_exc
            else:
                exc = None

        if exc is not None:
            if status_code in (401, 403) or "API_KEY_INVALID" in err_text:
                raise EvaluationConfigError(
                    "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
                ) from exc
            if status_code == 400 or "INVALID_ARGUMENT" in err_text:
                raise EvaluationError(
                    "Invalid Gemini evaluation request (400). Please check your answer text or model settings."
                ) from exc
            if status_code == 404 or "NOT_FOUND" in err_text:
                raise EvaluationConfigError(
                    f"Configured Gemini model '{resolved_model}' is unavailable (404)."
                ) from exc
            if status_code == 429 or "RESOURCE_EXHAUSTED" in err_text:
                raise EvaluationError(
                    "Gemini API quota or rate limit reached (429). Please wait a moment and retry evaluation."
                ) from exc
            if status_code in (500, 502, 503, 504) or "UNAVAILABLE" in err_text:
                raise EvaluationError(
                    f"Gemini AI service is temporarily unavailable ({status_code or 503}). Please try again in a few moments."
                ) from exc
            raise EvaluationError(
                f"Gemini API request failed while evaluating the answer (HTTP {status_code or 'unknown'}). Please try again."
            ) from exc
    except TimeoutError as exc:
        logger.warning("Gemini evaluation request timed out: model=%s", resolved_model)
        raise EvaluationError(
            "Gemini API request timed out while evaluating the answer. Please try again."
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error calling Gemini evaluation API: model=%s", resolved_model)
        raise EvaluationError(
            "Unable to reach Gemini AI right now for answer evaluation."
        ) from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise EvaluationError("Gemini returned an empty evaluation response.")

    try:
        parsed = json.loads(raw_output)
        validated = AnswerEvaluationSchema.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise EvaluationError("Gemini returned an invalid evaluation format. Please retry.") from exc

    return validated.model_dump()
