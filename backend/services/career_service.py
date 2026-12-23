import json
import os
from typing import List
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError


class CareerGuidanceError(RuntimeError):
    pass


class CareerGuidanceConfigError(CareerGuidanceError):
    pass


class RoleRecommendationSchema(BaseModel):
    role: str
    fit_score: float = Field(ge=0, le=100)
    reason: str


class RoadmapStepSchema(BaseModel):
    week: str
    title: str
    focus: str


class CareerGuidanceSchema(BaseModel):
    mentor_reply: str = Field(min_length=10)
    recommended_roles: List[RoleRecommendationSchema] = Field(default_factory=list)
    skill_gaps: List[str] = Field(default_factory=list)
    learning_roadmap: List[RoadmapStepSchema] = Field(default_factory=list)
    interview_prep_topics: List[str] = Field(default_factory=list)


SYSTEM_INSTRUCTION = """
You are VoxAI's AI Career Mentor for college students, fresh graduates, and job seekers.
Provide practical, honest career guidance grounded in the candidate's actual resume summary, interview evaluation scores, target goal, and question.
Do NOT invent resume skills or past interview scores that were not provided.
Return valid JSON matching the requested schema.
""".strip()


def _is_configured_key(api_key):
    if not api_key:
        return False
    cleaned = api_key.strip()
    return cleaned not in ("", "your-gemini-api-key-here", "REPLACE_ME")


def generate_career_guidance(
    user_question,
    target_role="",
    resume_context=None,
    interview_context=None,
    api_key=None,
    model_name=None,
    timeout_seconds=45,
    client=None,
):
    question = (user_question or "").strip()
    if not question:
        raise CareerGuidanceError("Please enter a career question or goal to ask the mentor.")

    resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
    resolved_model = model_name or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    if client is None:
        if not _is_configured_key(resolved_key):
            raise CareerGuidanceConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in .env and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    prompt = (
        f"Candidate Target Role: {target_role or 'Not specified'}\n\n"
        f"Resume Summary:\n{json.dumps(resume_context or {}, indent=2)}\n\n"
        f"Interview Performance Summary:\n{json.dumps(interview_context or {}, indent=2)}\n\n"
        f"Candidate Question / Request:\n{question}"
    )

    try:
        response = client.models.generate_content(
            model=resolved_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=CareerGuidanceSchema,
                temperature=0.35,
            ),
        )
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        if status_code == 429:
            raise CareerGuidanceError("Gemini API rate limit reached. Please try again shortly.") from exc
        if status_code in (401, 403) or "API_KEY_INVALID" in str(exc):
            raise CareerGuidanceConfigError("Gemini API authentication failed. Please verify GEMINI_API_KEY in .env.") from exc
        if status_code == 404:
            raise CareerGuidanceConfigError(f"Configured Gemini model '{resolved_model}' is unavailable (404).") from exc
        raise CareerGuidanceError("Gemini API request failed while generating career guidance.") from exc
    except TimeoutError as exc:
        raise CareerGuidanceError("Gemini API request timed out.") from exc
    except Exception as exc:
        raise CareerGuidanceError("Unable to reach Gemini AI right now for career guidance.") from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise CareerGuidanceError("Gemini returned an empty career mentor response.")

    try:
        parsed = json.loads(raw_output)
        validated = CareerGuidanceSchema.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise CareerGuidanceError("Gemini returned an invalid career guidance format.") from exc

    return validated.model_dump()
