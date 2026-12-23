import json
import logging
import os
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

FALLBACK_GEMINI_MODEL = "gemini-3.1-flash-lite"


class FluencyEvaluationError(RuntimeError):
    pass


class FluencyEvaluationConfigError(FluencyEvaluationError):
    pass


class FluencyEvaluationSchema(BaseModel):
    communication_score: float = Field(ge=0, le=100)
    grammar_score: float = Field(ge=0, le=100)
    vocabulary_score: float = Field(ge=0, le=100)
    coherence_score: float = Field(ge=0, le=100)
    fluency_note: str = Field(min_length=5)


SYSTEM_INSTRUCTION = """
You are a communication and language clarity reviewer.
Evaluate ONLY the written transcript text for grammar, vocabulary, sentence coherence, clarity, and logical flow.
These are transcript-based language estimates only—do NOT claim anything about vocal pronunciation, speed, or audio pauses.
Return valid JSON matching the requested schema.
""".strip()


def _is_configured_key(api_key):
    if not api_key:
        return False
    cleaned = api_key.strip()
    return cleaned not in ("", "your-gemini-api-key-here", "REPLACE_ME")


def evaluate_transcript_fluency(
    answer_text,
    api_key=None,
    model_name=None,
    timeout_seconds=45,
    client=None,
):
    a_text = (answer_text or "").strip()
    if not a_text:
        raise FluencyEvaluationError("Answer transcript is empty.")

    resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    resolved_model = model_name or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    custom_client_supplied = client is not None
    if client is None:
        if not _is_configured_key(resolved_key):
            raise FluencyEvaluationConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in .env and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    prompt = (
        "Evaluate the following candidate answer transcript for grammar, vocabulary, "
        "sentence coherence, and written communication clarity:\n\n"
        f"{a_text}"
    )

    def _call_model(target_model):
        return client.models.generate_content(
            model=target_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=FluencyEvaluationSchema,
                temperature=0.2,
            ),
        )

    try:
        response = _call_model(resolved_model)
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        err_text = str(exc)
        logger.warning(
            "Gemini fluency APIError: status=%s model=%s message=%s",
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
                    "Retrying Gemini fluency check with fallback model=%s",
                    FALLBACK_GEMINI_MODEL,
                )
                response = _call_model(FALLBACK_GEMINI_MODEL)
            except genai_errors.APIError as retry_exc:
                status_code = getattr(retry_exc, "code", None)
                err_text = str(retry_exc)
                logger.warning(
                    "Gemini fallback fluency APIError: status=%s model=%s message=%s",
                    status_code,
                    FALLBACK_GEMINI_MODEL,
                    err_text[:240],
                )
                exc = retry_exc
            except TimeoutError as retry_exc:
                raise FluencyEvaluationError(
                    "Gemini API request timed out during fluency evaluation."
                ) from retry_exc
            except Exception as retry_exc:
                logger.exception("Unexpected error during Gemini fallback fluency evaluation")
                raise FluencyEvaluationError(
                    "Unable to reach Gemini AI for fluency evaluation."
                ) from retry_exc
            else:
                exc = None

        if exc is not None:
            if status_code in (401, 403) or "API_KEY_INVALID" in err_text:
                raise FluencyEvaluationConfigError(
                    "Gemini API authentication failed. Please verify GEMINI_API_KEY in .env."
                ) from exc
            if status_code == 400 or "INVALID_ARGUMENT" in err_text:
                raise FluencyEvaluationError(
                    "Invalid Gemini fluency request (400). Please check your answer text or model settings."
                ) from exc
            if status_code == 404 or "NOT_FOUND" in err_text:
                raise FluencyEvaluationConfigError(
                    f"Configured Gemini model '{resolved_model}' is unavailable (404)."
                ) from exc
            if status_code == 429 or "RESOURCE_EXHAUSTED" in err_text:
                raise FluencyEvaluationError(
                    "Gemini API quota or rate limit reached (429) during fluency check."
                ) from exc
            if status_code in (500, 502, 503, 504) or "UNAVAILABLE" in err_text:
                raise FluencyEvaluationError(
                    f"Gemini AI service is temporarily unavailable ({status_code or 503}) during fluency evaluation. Please try again."
                ) from exc
            raise FluencyEvaluationError(
                f"Gemini API request failed during fluency evaluation (HTTP {status_code or 'unknown'})."
            ) from exc
    except TimeoutError as exc:
        logger.warning("Gemini fluency request timed out: model=%s", resolved_model)
        raise FluencyEvaluationError(
            "Gemini API request timed out during fluency evaluation."
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error calling Gemini fluency API: model=%s", resolved_model)
        raise FluencyEvaluationError(
            "Unable to reach Gemini AI for fluency evaluation."
        ) from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise FluencyEvaluationError("Gemini returned an empty fluency response.")

    try:
        parsed = json.loads(raw_output)
        validated = FluencyEvaluationSchema.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise FluencyEvaluationError("Gemini returned an invalid fluency format.") from exc

    return validated.model_dump()
