import json
import logging
import os
from typing import List, Literal
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)
FALLBACK_GEMINI_MODEL = "gemini-3.1-flash-lite"


class QuestionGenerationError(RuntimeError):
    pass


class QuestionGenerationConfigError(QuestionGenerationError):
    pass


class GeneratedQuestionSchema(BaseModel):
    question_text: str = Field(min_length=8)
    question_type: Literal["Technical", "HR", "Behavioral"]
    difficulty: Literal["Easy", "Medium", "Hard"]
    question_order: int = Field(ge=1)
    topic: str = Field(min_length=2)
    expected_answer_points: List[str] = Field(min_length=1)
    follow_up_questions: List[str] = Field(default_factory=list)


class QuestionSetSchema(BaseModel):
    questions: List[GeneratedQuestionSchema] = Field(min_length=1)


INTERVIEW_TYPE_INSTRUCTIONS = {
    "Technical": (
        "Generate role-specific Technical questions assessing engineering concepts, tools, debugging, "
        "design, and problem-solving relevant to the target role. Every question's question_type MUST be 'Technical'."
    ),
    "HR": (
        "Generate professional HR interview questions assessing career motivation, communication, "
        "adaptability, teamwork, strengths/growth areas, and role alignment. Every question's question_type MUST be 'HR'."
    ),
    "Behavioral": (
        "Generate situational Behavioral interview questions (STAR-style) asking about past teamwork, "
        "ownership, conflict resolution, deadlines, or learning from mistakes. Every question's question_type MUST be 'Behavioral'."
    ),
    "Mixed": (
        "Generate a balanced combination of 'Technical', 'HR', and 'Behavioral' questions. "
        "Label each question accurately with its category ('Technical', 'HR', or 'Behavioral')."
    ),
}

DIFFICULTY_INSTRUCTIONS = {
    "Easy": "Focus on fundamentals, core definitions, and straightforward entry-level concepts.",
    "Medium": "Focus on practical application, real-world implementation, and structured problem-solving.",
    "Hard": "Focus on advanced concepts, edge cases, complex trade-offs, scalability, and deep reasoning.",
}

SYSTEM_INSTRUCTION = """
You are an expert AI technical and behavioral interviewer.
Generate structured, realistic, spoken-interview questions tailored to the candidate's configuration.

Strict accuracy and personalization rules:
1. Respect the requested interview_type, difficulty, experience_level, job_role, and exact question count.
2. When resume text is provided, reference ONLY real skills, projects, internships, or coursework actually present in the resume text. NEVER invent or assume projects, companies, or skills not in the resume.
3. When a job description is provided, align relevant questions with its requirements and responsibilities.
4. Keep each question clear, natural to speak aloud, and distinct from the other questions.
5. For each question, include concise expected_answer_points (for later evaluation) and 1 to 2 relevant follow_up_questions.
6. Return valid JSON matching the requested schema.
""".strip()


def _is_configured_key(api_key):
    if not api_key:
        return False
    cleaned = api_key.strip()
    if cleaned in ("", "your-gemini-api-key-here", "REPLACE_ME"):
        return False
    return True


def generate_interview_questions(
    job_role,
    experience_level,
    interview_type,
    difficulty,
    total_questions,
    resume_text=None,
    job_description=None,
    api_key=None,
    model_name=None,
    timeout_seconds=60,
    client=None,
):
    if interview_type not in INTERVIEW_TYPE_INSTRUCTIONS:
        raise QuestionGenerationError(f"Unsupported interview type: {interview_type}")
    if difficulty not in DIFFICULTY_INSTRUCTIONS:
        raise QuestionGenerationError(f"Unsupported difficulty level: {difficulty}")
    if not isinstance(total_questions, int) or total_questions < 1 or total_questions > 20:
        raise QuestionGenerationError("Question count must be between 1 and 20.")

    resolved_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
    resolved_model = (
        model_name
        if model_name
        else os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    )

    if client is None:
        if not _is_configured_key(resolved_key):
            raise QuestionGenerationConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in the .env file and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    resume_section = (
        "Candidate Resume Text (personalize questions strictly around actual items below):\n"
        "----- BEGIN RESUME -----\n"
        f"{resume_text.strip()[:15000]}\n"
        "----- END RESUME -----"
        if resume_text and resume_text.strip()
        else "Candidate Resume Text: None provided. Tailor questions to the target job role and configuration."
    )

    jd_section = (
        "Target Job Description:\n"
        "----- BEGIN JOB DESCRIPTION -----\n"
        f"{job_description.strip()[:5000]}\n"
        "----- END JOB DESCRIPTION -----"
        if job_description and job_description.strip()
        else "Target Job Description: None provided."
    )

    prompt = (
        f"Target Job Role: {job_role.strip()}\n"
        f"Experience Level: {experience_level}\n"
        f"Interview Type: {interview_type}\n"
        f"Difficulty Level: {difficulty}\n"
        f"Exact Number of Questions Required: {total_questions}\n\n"
        f"Interview Type Guidance: {INTERVIEW_TYPE_INSTRUCTIONS[interview_type]}\n"
        f"Difficulty Guidance: {DIFFICULTY_INSTRUCTIONS[difficulty]}\n\n"
        f"{resume_section}\n\n"
        f"{jd_section}\n\n"
        f"Generate exactly {total_questions} questions numbered sequentially from 1 to {total_questions}."
    )

    try:
        response = client.models.generate_content(
            model=resolved_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=QuestionSetSchema,
                temperature=0.35,
            ),
        )
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        if status_code == 429:
            raise QuestionGenerationError(
                "Gemini API rate limit reached. Please wait a moment and retry."
            ) from exc
        if status_code in (401, 403) or "API_KEY_INVALID" in str(exc):
            raise QuestionGenerationConfigError(
                "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
            ) from exc
        if status_code == 404:
            raise QuestionGenerationConfigError(
                f"Configured Gemini model '{resolved_model}' is unavailable (404). Update GEMINI_MODEL in .env."
            ) from exc
        raise QuestionGenerationError(
            "Gemini API request failed while generating interview questions. Please try again."
        ) from exc
    except TimeoutError as exc:
        raise QuestionGenerationError(
            "Gemini API request timed out while generating questions. Please try again."
        ) from exc
    except Exception as exc:
        raise QuestionGenerationError(
            "Unable to reach the Gemini AI service right now. Please try again."
        ) from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise QuestionGenerationError("Gemini returned an empty response. Please try again.")

    try:
        parsed_json = json.loads(raw_output)
        validated = QuestionSetSchema.model_validate(parsed_json)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise QuestionGenerationError(
            "Gemini returned an invalid question format. Please retry generating questions."
        ) from exc

    if len(validated.questions) != total_questions:
        raise QuestionGenerationError(
            f"Expected {total_questions} generated questions, but received {len(validated.questions)}. Please retry."
        )

    normalized = []
    for idx, item in enumerate(validated.questions, start=1):
        data = item.model_dump()
        data["question_order"] = idx
        data["question_text"] = data["question_text"].strip()
        data["topic"] = data["topic"].strip()
        if interview_type in ("Technical", "HR", "Behavioral"):
            data["question_type"] = interview_type
        normalized.append(data)

    return normalized


SINGLE_QUESTION_SYSTEM_INSTRUCTION = """
You are an expert AI technical and behavioral interviewer conducting a live, sequential voice interview.
Generate EXACTLY ONE next interview question tailored to the candidate's profile and the conversation so far.

Strict personalization and quality rules:
1. Respect the requested interview_type, difficulty, experience_level, and job_role.
2. When resume text or resume analysis is provided, reference ONLY real skills, technical tools, projects, internships, or certifications actually present in the resume. NEVER invent skills, projects, or companies.
3. Review all previously asked questions and candidate answers carefully:
   - NEVER repeat or ask an overly similar question to one already asked.
   - Ask a natural follow-up question if the previous answer introduced an interesting project, technical trade-off, or incomplete concept; otherwise transition smoothly to a fresh topic from the resume/role.
4. Keep the question concise, clear, and natural to be spoken aloud in a 30-second answer window.
5. Include concise expected_answer_points (for later evaluation) and 1 to 2 optional follow_up_questions.
6. Return valid JSON matching the requested schema.
""".strip()


def generate_next_interview_question(
    job_role,
    experience_level,
    interview_type,
    difficulty,
    question_number,
    total_questions,
    resume_text=None,
    resume_analysis=None,
    job_description=None,
    previous_qa=None,
    api_key=None,
    model_name=None,
    timeout_seconds=45,
    client=None,
):
    if interview_type not in INTERVIEW_TYPE_INSTRUCTIONS:
        raise QuestionGenerationError(f"Unsupported interview type: {interview_type}")
    if difficulty not in DIFFICULTY_INSTRUCTIONS:
        raise QuestionGenerationError(f"Unsupported difficulty level: {difficulty}")
    if not isinstance(question_number, int) or question_number < 1:
        raise QuestionGenerationError("Question number must be at least 1.")
    if not isinstance(total_questions, int) or total_questions < 1 or total_questions > 20:
        raise QuestionGenerationError("Question count must be between 1 and 20.")

    resolved_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
    resolved_model = (
        model_name
        if model_name
        else os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    )

    custom_client_supplied = client is not None
    if client is None:
        if not _is_configured_key(resolved_key):
            raise QuestionGenerationConfigError(
                "Gemini API key is not configured. Add your GEMINI_API_KEY in the .env file and restart the server."
            )
        client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
        )

    analysis_lines = []
    if isinstance(resume_analysis, dict):
        tech = resume_analysis.get("technical_skills") or []
        projects = resume_analysis.get("projects") or []
        exp = resume_analysis.get("experience") or []
        certs = resume_analysis.get("certifications") or []
        if tech:
            analysis_lines.append("Technical Skills: " + ", ".join(str(x) for x in tech[:20]))
        if projects:
            analysis_lines.append("Projects: " + "; ".join(str(x) for x in projects[:6]))
        if exp:
            analysis_lines.append("Experience: " + "; ".join(str(x) for x in exp[:6]))
        if certs:
            analysis_lines.append("Certifications: " + ", ".join(str(x) for x in certs[:8]))

    analysis_section = (
        "Structured Resume Highlights:\n" + "\n".join(analysis_lines)
        if analysis_lines
        else "Structured Resume Highlights: Not available."
    )

    resume_section = (
        "Candidate Resume Text (personalize strictly around actual items below):\n"
        "----- BEGIN RESUME -----\n"
        f"{resume_text.strip()[:12000]}\n"
        "----- END RESUME -----"
        if resume_text and resume_text.strip()
        else "Candidate Resume Text: None provided."
    )

    jd_section = (
        "Target Job Description:\n"
        "----- BEGIN JOB DESCRIPTION -----\n"
        f"{job_description.strip()[:4000]}\n"
        "----- END JOB DESCRIPTION -----"
        if job_description and job_description.strip()
        else "Target Job Description: None provided."
    )

    history_items = []
    for item in previous_qa or []:
        q_num = item.get("order", "?")
        q_txt = (item.get("question_text") or "").strip()
        q_topic = (item.get("topic") or "").strip()
        a_txt = (item.get("answer_text") or "").strip()
        history_items.append(
            f"Q{q_num} [{q_topic}]: {q_txt}\nCandidate Answer: {a_txt[:1200] if a_txt else '(No answer recorded yet)'}"
        )
    history_section = (
        "Previously Asked Questions & Candidate Answers (DO NOT repeat or ask overly similar questions):\n"
        + "\n\n".join(history_items)
        if history_items
        else "Previously Asked Questions: None yet (this is the opening question)."
    )

    prompt = (
        f"Target Job Role: {job_role.strip()}\n"
        f"Experience Level: {experience_level}\n"
        f"Interview Type: {interview_type}\n"
        f"Difficulty Level: {difficulty}\n"
        f"Current Question Number: {question_number} of {total_questions}\n\n"
        f"Interview Type Guidance: {INTERVIEW_TYPE_INSTRUCTIONS[interview_type]}\n"
        f"Difficulty Guidance: {DIFFICULTY_INSTRUCTIONS[difficulty]}\n\n"
        f"{analysis_section}\n\n"
        f"{resume_section}\n\n"
        f"{jd_section}\n\n"
        f"{history_section}\n\n"
        f"Generate ONLY question #{question_number} with question_order={question_number}."
    )

    def _call_model(target_model):
        return client.models.generate_content(
            model=target_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SINGLE_QUESTION_SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                response_schema=GeneratedQuestionSchema,
                temperature=0.4,
            ),
        )

    try:
        response = _call_model(resolved_model)
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None)
        err_text = str(exc)
        logger.warning(
            "Gemini next-question APIError: status=%s model=%s message=%s",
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
                response = _call_model(FALLBACK_GEMINI_MODEL)
            except genai_errors.APIError as retry_exc:
                status_code = getattr(retry_exc, "code", None)
                err_text = str(retry_exc)
                exc = retry_exc
            except TimeoutError as retry_exc:
                raise QuestionGenerationError(
                    "Gemini API request timed out while generating the next question. Please retry."
                ) from retry_exc
            except Exception as retry_exc:
                raise QuestionGenerationError(
                    "Unable to reach the Gemini AI service right now. Please retry."
                ) from retry_exc
            else:
                exc = None

        if exc is not None:
            if status_code in (401, 403) or "API_KEY_INVALID" in err_text:
                raise QuestionGenerationConfigError(
                    "Gemini API authentication failed. Please verify your GEMINI_API_KEY in .env."
                ) from exc
            if status_code == 400 or "INVALID_ARGUMENT" in err_text:
                raise QuestionGenerationError(
                    "Invalid Gemini question request (400). Please retry."
                ) from exc
            if status_code == 404 or "NOT_FOUND" in err_text:
                raise QuestionGenerationConfigError(
                    f"Configured Gemini model '{resolved_model}' is unavailable (404)."
                ) from exc
            if status_code == 429 or "RESOURCE_EXHAUSTED" in err_text:
                raise QuestionGenerationError(
                    "Gemini API rate limit reached (429). Please wait a moment and retry."
                ) from exc
            if status_code in (500, 502, 503, 504) or "UNAVAILABLE" in err_text:
                raise QuestionGenerationError(
                    f"Gemini AI service is temporarily unavailable ({status_code or 503}). Please retry."
                ) from exc
            raise QuestionGenerationError(
                f"Gemini API request failed while generating the next question (HTTP {status_code or 'unknown'}). Please retry."
            ) from exc
    except TimeoutError as exc:
        raise QuestionGenerationError(
            "Gemini API request timed out while generating the next question. Please retry."
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error generating next interview question")
        raise QuestionGenerationError(
            "Unable to reach the Gemini AI service right now. Please retry."
        ) from exc

    raw_output = getattr(response, "text", None)
    if not raw_output:
        raise QuestionGenerationError("Gemini returned an empty response. Please retry.")

    try:
        parsed_json = json.loads(raw_output)
        validated = GeneratedQuestionSchema.model_validate(parsed_json)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise QuestionGenerationError(
            "Gemini returned an invalid question format. Please retry."
        ) from exc

    data = validated.model_dump()
    data["question_order"] = question_number
    data["question_text"] = data["question_text"].strip()
    data["topic"] = data["topic"].strip()
    if interview_type in ("Technical", "HR", "Behavioral"):
        data["question_type"] = interview_type
    return data
