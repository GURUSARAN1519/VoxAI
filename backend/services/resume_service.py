import json
import os
from typing import List, Optional
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError


class ResumeAnalysisError(RuntimeError):
    pass


class ResumeAnalysisConfigError(ResumeAnalysisError):
    pass


class CandidateInfoSchema(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None


class JobRoleFitSchema(BaseModel):
    role: str
    fit_score: float = Field(ge=0, le=100)
    reason: str


class ResumeAnalysisSchema(BaseModel):
    candidate_info: CandidateInfoSchema = Field(default_factory=CandidateInfoSchema)
    education: List[str] = Field(default_factory=list)
    technical_skills: List[str] = Field(default_factory=list)
    soft_skills: List[str] = Field(default_factory=list)
    projects: List[str] = Field(default_factory=list)
    experience: List[str] = Field(default_factory=list)
    certifications: List[str] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    improvement_suggestions: List[str] = Field(default_factory=list)
    job_role_compatibility: List[JobRoleFitSchema] = Field(default_factory=list)
    recommended_interview_topics: List[str] = Field(default_factory=list)
    overall_score: float = Field(ge=0, le=100)


SYSTEM_INSTRUCTION = """
You are an expert technical career advisor and resume reviewer.
Analyze ONLY the provided extracted resume text and optional target job role.

Strict accuracy rules:
1. Never invent, guess, or fabricate companies, degrees, dates, projects, certifications, or skills not clearly present in the resume text.
2. If information for a section (such as certifications or internships) is not present in the resume, return an empty list or null for that field.
3. Keep strengths, weaknesses, missing skills, improvement suggestions, job-role compatibility, and recommended interview topics specific, practical, and grounded in the resume text.
4. Return valid JSON matching the requested schema.
""".strip()


def _is_configured_key(api_key):
    if not api_key:
        return False
    cleaned = api_key.strip()
    if cleaned in ("", "your-gemini-api-key-here", "REPLACE_ME"):
        return False
    return True


def analyze_resume_text(
    extracted_text,
    target_role="",
    api_key=None,
    model_name=None,
    timeout_seconds=45,
    client=None,
):
    text = (extracted_text or "").strip()
    if not text:
        raise ResumeAnalysisError("Extracted resume text is empty and cannot be analyzed.")

    resolved_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
    resolved_model = (
        model_name
        if model_name
        else os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    )

    if client is None:
        if not _is_configured_key(resolved_key):
            raise ResumeAnalysisConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in the .env file and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    role_line = (
        f"Target Job Role: {target_role.strip()}"
        if target_role and target_role.strip()
        else "Target Job Role: Not specified (evaluate general software/early-career readiness based on the resume)."
    )

    prompt = (
        f"{role_line}\n\n"
        "Extracted Resume Text:\n"
        "----- BEGIN RESUME -----\n"
        f"{text}\n"
        "----- END RESUME -----"
    )

    try:
        response = client.models.generate_content(
            model=resolved_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=ResumeAnalysisSchema,
                temperature=0.2,
            ),
        )
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        if status_code == 429:
            raise ResumeAnalysisError(
                "Gemini API rate limit reached. Please wait a moment and try analyzing again."
            ) from exc
        if status_code in (401, 403) or "API_KEY_INVALID" in str(exc):
            raise ResumeAnalysisConfigError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
            ) from exc
        if status_code == 404:
            raise ResumeAnalysisConfigError(
                f"Configured Gemini model '{resolved_model}' is unavailable (404). Update GEMINI_MODEL in .env."
            ) from exc
        raise ResumeAnalysisError(
            "Gemini API request failed while analyzing the resume. Please try again."
        ) from exc
    except TimeoutError as exc:
        raise ResumeAnalysisError(
            "Gemini API request timed out. Please try again in a moment."
        ) from exc
    except Exception as exc:
        raise ResumeAnalysisError(
            "Unable to reach the Gemini AI service right now. Please try again."
        ) from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise ResumeAnalysisError("Gemini returned an empty response. Please try again.")

    try:
        parsed_json = json.loads(raw_output)
        validated = ResumeAnalysisSchema.model_validate(parsed_json)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ResumeAnalysisError(
            "Gemini returned an unexpected response format. Please retry the analysis."
        ) from exc

    return validated.model_dump()
