from datetime import datetime, timezone
import os
import tempfile
from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from backend.extensions import db
from backend.models.interview import (
    AnswerEvaluation,
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
)
from backend.models.resume import Resume
from backend.models.resume_analysis import ResumeAnalysis
from backend.services.audio_analysis_service import analyze_audio_metrics
from backend.services.evaluation_service import (
    EvaluationConfigError,
    EvaluationError,
    evaluate_answer_content,
)
from backend.services.fluency_service import (
    FluencyEvaluationConfigError,
    FluencyEvaluationError,
    evaluate_transcript_fluency,
)
from backend.services.question_service import (
    QuestionGenerationConfigError,
    QuestionGenerationError,
    generate_interview_questions,
    generate_next_interview_question,
)
from backend.utils.auth_helpers import login_required

interviews_bp = Blueprint("interviews", __name__)

ROLE_PRESETS = (
    "Software Engineer",
    "Python Developer",
    "Full Stack Developer",
    "Data Analyst",
    "DevOps Engineer",
    "Java Developer",
)
VALID_EXPERIENCE_LEVELS = (
    "Student / Intern",
    "Fresher",
    "0–1 Years",
    "1–3 Years",
    "3–5 Years",
    "5+ Years",
)
VALID_INTERVIEW_TYPES = ("Technical", "HR", "Behavioral", "Mixed")
VALID_DIFFICULTIES = ("Easy", "Medium", "Hard")
VALID_DURATIONS = (10, 15, 20, 30, 45)
VALID_QUESTION_COUNTS = (5, 10, 15, 20)


@interviews_bp.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    return response


def _user_resumes(user_id):
    return (
        Resume.query.filter_by(user_id=user_id)
        .order_by(Resume.uploaded_at.desc())
        .all()
    )


def _validate_interview_form(form, user_id):
    job_role = (form.get("job_role") or "").strip()
    experience_level = (form.get("experience_level") or "").strip()
    interview_type = (form.get("interview_type") or "").strip()
    difficulty = (form.get("difficulty") or "").strip()
    duration_raw = (form.get("duration") or "").strip()
    total_questions_raw = (form.get("total_questions") or "").strip()
    job_description = (form.get("job_description") or "").strip()
    resume_id_raw = (form.get("resume_id") or "").strip()

    form_values = {
        "job_role": job_role,
        "experience_level": experience_level,
        "interview_type": interview_type,
        "difficulty": difficulty,
        "duration": duration_raw,
        "total_questions": total_questions_raw,
        "job_description": job_description,
        "resume_id": resume_id_raw,
    }

    if len(job_role) < 2 or len(job_role) > 150:
        return None, form_values, "Target job role must be between 2 and 150 characters.", 400

    if experience_level not in VALID_EXPERIENCE_LEVELS:
        return None, form_values, "Please select a valid experience level.", 400

    if interview_type not in VALID_INTERVIEW_TYPES:
        return None, form_values, "Please select a valid interview type.", 400

    if difficulty not in VALID_DIFFICULTIES:
        return None, form_values, "Please select a valid difficulty level.", 400

    try:
        duration = int(duration_raw)
        total_questions = int(total_questions_raw)
    except ValueError:
        return None, form_values, "Duration and number of questions must be valid selections.", 400

    if duration not in VALID_DURATIONS:
        return None, form_values, "Please choose one of the supported interview durations.", 400

    if total_questions not in VALID_QUESTION_COUNTS:
        return None, form_values, "Please choose one of the supported question counts.", 400

    if len(job_description) > 5000:
        return None, form_values, "Job description must be 5000 characters or fewer.", 400

    linked_resume_id = None
    if resume_id_raw:
        try:
            candidate_resume_id = int(resume_id_raw)
        except ValueError:
            return None, form_values, "Invalid resume selection.", 400
        resume = db.session.get(Resume, candidate_resume_id)
        if resume is None:
            return None, form_values, "Selected resume could not be found.", 400
        if resume.user_id != user_id:
            abort(403)
        linked_resume_id = resume.id

    cleaned = {
        "job_role": job_role,
        "experience_level": experience_level,
        "interview_type": interview_type,
        "difficulty": difficulty,
        "duration": duration,
        "total_questions": total_questions,
        "job_description": job_description or None,
        "resume_id": linked_resume_id,
    }
    return cleaned, form_values, None, 200


@interviews_bp.route("/interviews")
@login_required
def list_interviews():
    search_query = (request.args.get("q") or "").strip()
    type_filter = (request.args.get("type") or "all").strip()

    query = InterviewSession.query.filter_by(user_id=g.current_user.id)
    if type_filter in VALID_INTERVIEW_TYPES:
        query = query.filter_by(interview_type=type_filter)
    if search_query:
        query = query.filter(InterviewSession.job_role.ilike(f"%{search_query}%"))

    sessions = query.order_by(InterviewSession.created_at.desc()).all()
    return render_template(
        "history.html",
        sessions=sessions,
        search_query=search_query,
        type_filter=type_filter,
    )


@interviews_bp.route("/interviews", methods=["POST"])
@login_required
def create_interview():
    cleaned, form_values, error_msg, status_code = _validate_interview_form(
        request.form, g.current_user.id
    )
    if error_msg:
        flash(error_msg, "error")
        return (
            render_template(
                "configure.html",
                resumes=_user_resumes(g.current_user.id),
                profile=g.current_user.profile,
                role_presets=ROLE_PRESETS,
                experience_options=VALID_EXPERIENCE_LEVELS,
                interview_types=VALID_INTERVIEW_TYPES,
                difficulties=VALID_DIFFICULTIES,
                durations=VALID_DURATIONS,
                question_counts=VALID_QUESTION_COUNTS,
                form_values=form_values,
                edit_mode=False,
                session_obj=None,
            ),
            status_code,
        )

    now_utc = datetime.now(timezone.utc)
    new_session = InterviewSession(
        user_id=g.current_user.id,
        status="in_progress",
        started_at=now_utc,
        **cleaned,
    )
    db.session.add(new_session)
    db.session.commit()

    return redirect(url_for("workspace.interview_live", session_id=new_session.id))


@interviews_bp.route("/interviews/<int:session_id>/prepare")
@login_required
def prepare_interview(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)
    return render_template("interview_prepare.html", session_obj=session_obj)


@interviews_bp.route("/interviews/<int:session_id>/edit", methods=["GET", "POST"])
@login_required
def edit_interview(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    if session_obj.status == "completed":
        flash("Completed interviews cannot be modified.", "error")
        if request.method == "POST":
            return render_template("interview_detail.html", session_obj=session_obj), 400
        return redirect(url_for("interviews.interview_detail", session_id=session_obj.id))

    if request.method == "POST":
        cleaned, form_values, error_msg, status_code = _validate_interview_form(
            request.form, g.current_user.id
        )
        if error_msg:
            flash(error_msg, "error")
            return (
                render_template(
                    "configure.html",
                    resumes=_user_resumes(g.current_user.id),
                    profile=g.current_user.profile,
                    role_presets=ROLE_PRESETS,
                    experience_options=VALID_EXPERIENCE_LEVELS,
                    interview_types=VALID_INTERVIEW_TYPES,
                    difficulties=VALID_DIFFICULTIES,
                    durations=VALID_DURATIONS,
                    question_counts=VALID_QUESTION_COUNTS,
                    form_values=form_values,
                    edit_mode=True,
                    session_obj=session_obj,
                ),
                status_code,
            )

        session_obj.job_role = cleaned["job_role"]
        session_obj.experience_level = cleaned["experience_level"]
        session_obj.interview_type = cleaned["interview_type"]
        session_obj.difficulty = cleaned["difficulty"]
        session_obj.duration = cleaned["duration"]
        session_obj.total_questions = cleaned["total_questions"]
        session_obj.job_description = cleaned["job_description"]
        session_obj.resume_id = cleaned["resume_id"]
        if session_obj.questions:
            InterviewQuestion.query.filter_by(interview_session_id=session_obj.id).delete()
        session_obj.status = "in_progress"
        if session_obj.started_at is None:
            session_obj.started_at = datetime.now(timezone.utc)
        db.session.commit()

        flash("Interview configuration updated.", "success")
        return redirect(url_for("workspace.interview_live", session_id=session_obj.id))

    form_values = {
        "job_role": session_obj.job_role,
        "experience_level": session_obj.experience_level,
        "interview_type": session_obj.interview_type,
        "difficulty": session_obj.difficulty,
        "duration": str(session_obj.duration),
        "total_questions": str(session_obj.total_questions),
        "job_description": session_obj.job_description or "",
        "resume_id": str(session_obj.resume_id) if session_obj.resume_id else "",
    }
    return render_template(
        "configure.html",
        resumes=_user_resumes(g.current_user.id),
        profile=g.current_user.profile,
        role_presets=ROLE_PRESETS,
        experience_options=VALID_EXPERIENCE_LEVELS,
        interview_types=VALID_INTERVIEW_TYPES,
        difficulties=VALID_DIFFICULTIES,
        durations=VALID_DURATIONS,
        question_counts=VALID_QUESTION_COUNTS,
        form_values=form_values,
        edit_mode=True,
        session_obj=session_obj,
    )


@interviews_bp.route("/interviews/<int:session_id>/start", methods=["POST"])
@login_required
def start_interview(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    if session_obj.status == "completed":
        complete_url = url_for("interviews.interview_complete", session_id=session_obj.id)
        if request.is_json:
            return (
                jsonify(
                    {
                        "error": "This interview session has already been completed.",
                        "redirect_url": complete_url,
                    }
                ),
                400,
            )
        return redirect(complete_url)

    now_utc = datetime.now(timezone.utc)
    if session_obj.started_at is None:
        session_obj.started_at = now_utc
    session_obj.status = "in_progress"

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        if request.is_json:
            return jsonify({"error": "Could not update interview start status."}), 500
        flash("Could not start interview session.", "error")
        return redirect(url_for("interviews.prepare_interview", session_id=session_obj.id))

    live_url = url_for("workspace.interview_live", session_id=session_obj.id)
    if request.is_json:
        return (
            jsonify(
                {
                    "status": session_obj.status,
                    "started_at": session_obj.started_at.isoformat(),
                    "redirect_url": live_url,
                }
            ),
            200,
        )
    return redirect(live_url)


@interviews_bp.route("/interviews/<int:session_id>/next-question", methods=["POST"])
@login_required
def next_question(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    completion_url = url_for("interviews.interview_complete", session_id=session_obj.id)
    if session_obj.status == "completed":
        return jsonify({"completed": True, "completion_url": completion_url}), 200

    existing_questions = (
        InterviewQuestion.query.filter_by(interview_session_id=session_obj.id)
        .order_by(InterviewQuestion.question_order.asc())
        .all()
    )

    answered_ids = {
        row[0]
        for row in db.session.query(InterviewAnswer.interview_question_id)
        .join(
            InterviewQuestion,
            InterviewAnswer.interview_question_id == InterviewQuestion.id,
        )
        .filter(
            InterviewQuestion.interview_session_id == session_obj.id,
            InterviewAnswer.user_id == g.current_user.id,
        )
        .all()
    }

    for q in existing_questions:
        if q.id not in answered_ids:
            return (
                jsonify(
                    {
                        "already_exists": True,
                        "question": {
                            "id": q.id,
                            "order": q.question_order,
                            "text": q.question_text,
                            "type": q.question_type,
                            "difficulty": q.difficulty or session_obj.difficulty,
                            "topic": q.topic or "",
                            "answered": False,
                        },
                        "current_number": q.question_order,
                        "total_questions": session_obj.total_questions,
                        "answered_count": len(answered_ids),
                    }
                ),
                200,
            )

    if len(existing_questions) >= session_obj.total_questions:
        now_utc = datetime.now(timezone.utc)
        session_obj.status = "completed"
        if session_obj.completed_at is None:
            session_obj.completed_at = now_utc
        db.session.commit()
        return jsonify({"completed": True, "completion_url": completion_url}), 200

    resume_text = None
    resume_analysis_dict = None
    if session_obj.resume_id is not None:
        resume = db.session.get(Resume, session_obj.resume_id)
        if resume is not None:
            if resume.user_id != g.current_user.id:
                abort(403)
            resume_text = resume.extracted_text
            latest_analysis = (
                ResumeAnalysis.query.filter_by(
                    resume_id=resume.id,
                    user_id=g.current_user.id,
                    analysis_status="completed",
                )
                .order_by(ResumeAnalysis.created_at.desc())
                .first()
            )
            if latest_analysis is not None:
                resume_analysis_dict = {
                    "technical_skills": latest_analysis.technical_skills_list,
                    "projects": latest_analysis.project_summary if isinstance(latest_analysis.project_summary, list) else [],
                    "experience": latest_analysis.experience_summary if isinstance(latest_analysis.experience_summary, list) else [],
                    "certifications": latest_analysis.certifications_list,
                }

    previous_qa = []
    for q in existing_questions:
        ans_obj = next((a for a in q.answers if a.user_id == g.current_user.id), None)
        previous_qa.append(
            {
                "order": q.question_order,
                "question_text": q.question_text,
                "topic": q.topic or "",
                "answer_text": ans_obj.answer_text if ans_obj else "",
            }
        )

    next_order = len(existing_questions) + 1
    try:
        q_data = generate_next_interview_question(
            job_role=session_obj.job_role,
            experience_level=session_obj.experience_level,
            interview_type=session_obj.interview_type,
            difficulty=session_obj.difficulty,
            question_number=next_order,
            total_questions=session_obj.total_questions,
            resume_text=resume_text,
            resume_analysis=resume_analysis_dict,
            job_description=session_obj.job_description,
            previous_qa=previous_qa,
            api_key=current_app.config.get("GEMINI_API_KEY"),
            model_name=current_app.config.get("GEMINI_MODEL"),
            timeout_seconds=current_app.config.get("GEMINI_TIMEOUT_SECONDS", 45),
        )
    except QuestionGenerationConfigError as exc:
        return jsonify({"error": str(exc), "retryable": False}), 500
    except QuestionGenerationError as exc:
        return jsonify({"error": str(exc), "retryable": True}), 503

    new_q = InterviewQuestion(
        interview_session_id=session_obj.id,
        question_text=q_data["question_text"],
        question_type=q_data["question_type"],
        difficulty=q_data["difficulty"],
        question_order=next_order,
        topic=q_data["topic"],
        expected_answer_points=q_data["expected_answer_points"],
        follow_up_questions=q_data["follow_up_questions"],
    )
    now_utc = datetime.now(timezone.utc)
    if session_obj.started_at is None:
        session_obj.started_at = now_utc
    session_obj.status = "in_progress"

    try:
        db.session.add(new_q)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing_q = InterviewQuestion.query.filter_by(
            interview_session_id=session_obj.id,
            question_order=next_order,
        ).first()
        if existing_q is None:
            return jsonify({"error": "Could not save generated question."}), 500
        new_q = existing_q
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to save generated question."}), 500

    return (
        jsonify(
            {
                "already_exists": False,
                "question": {
                    "id": new_q.id,
                    "order": new_q.question_order,
                    "text": new_q.question_text,
                    "type": new_q.question_type,
                    "difficulty": new_q.difficulty or session_obj.difficulty,
                    "topic": new_q.topic or "",
                    "answered": False,
                },
                "current_number": new_q.question_order,
                "total_questions": session_obj.total_questions,
                "answered_count": len(answered_ids),
            }
        ),
        201,
    )


@interviews_bp.route("/interviews/<int:session_id>/answers", methods=["POST"])
@login_required
def submit_answer(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    if session_obj.status == "completed":
        return jsonify({"error": "This interview session is already completed."}), 400

    if request.is_json:
        payload = request.get_json(silent=True) or {}
        question_id_raw = payload.get("question_id")
        answer_text = (payload.get("answer_text") or "").strip()
        duration_raw = payload.get("answer_duration")
        is_unanswered = bool(payload.get("is_unanswered"))
        audio_file = None
    else:
        question_id_raw = request.form.get("question_id")
        answer_text = (request.form.get("answer_text") or "").strip()
        duration_raw = request.form.get("answer_duration")
        is_unanswered = request.form.get("is_unanswered") == "1"
        audio_file = request.files.get("audio_file")

    try:
        question_id = int(question_id_raw)
    except (TypeError, ValueError):
        return jsonify({"error": "Valid question_id is required."}), 400

    question = db.session.get(InterviewQuestion, question_id)
    if question is None or question.interview_session_id != session_obj.id:
        return jsonify({"error": "Question does not belong to this interview session."}), 404

    if not answer_text:
        if is_unanswered:
            answer_text = "[Unanswered]"
        else:
            return jsonify({"error": "Please speak or type your answer before submitting."}), 400

    if len(answer_text) > 15000:
        return jsonify({"error": "Answer text exceeds maximum allowed length."}), 400

    answer_duration = None
    if duration_raw is not None and duration_raw != "":
        try:
            answer_duration = max(0, int(duration_raw))
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid answer_duration value."}), 400

    existing_answer = InterviewAnswer.query.filter_by(
        interview_question_id=question.id,
        user_id=g.current_user.id,
    ).first()
    if existing_answer is not None:
        return (
            jsonify({"error": "An answer for this question has already been submitted."}),
            409,
        )

    now_utc = datetime.now(timezone.utc)
    if session_obj.started_at is None:
        session_obj.started_at = now_utc
    if session_obj.status in ("configured", "questions_ready"):
        session_obj.status = "in_progress"

    measured_audio = None
    if audio_file is not None and getattr(audio_file, "filename", ""):
        max_audio = current_app.config.get("MAX_AUDIO_SIZE_BYTES", 8 * 1024 * 1024)
        audio_stream = audio_file.stream
        audio_stream.seek(0)
        audio_bytes = audio_stream.read(max_audio + 1)
        audio_stream.seek(0)
        if 12 < len(audio_bytes) <= max_audio and audio_bytes.startswith(b"RIFF"):
            tmp_fd, tmp_path = tempfile.mkstemp(suffix=".wav")
            try:
                with os.fdopen(tmp_fd, "wb") as tmp_f:
                    tmp_f.write(audio_bytes)
                measured_audio = analyze_audio_metrics(tmp_path, transcript_text=answer_text)
            finally:
                if os.path.isfile(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

    new_answer = InterviewAnswer(
        interview_question_id=question.id,
        user_id=g.current_user.id,
        answer_text=answer_text,
        answer_duration=answer_duration,
        audio_metrics=measured_audio,
    )
    db.session.add(new_answer)

    try:
        db.session.flush()
        total_qs = session_obj.total_questions or len(session_obj.questions)
        answered_count = (
            db.session.query(InterviewAnswer.interview_question_id)
            .join(
                InterviewQuestion,
                InterviewAnswer.interview_question_id == InterviewQuestion.id,
            )
            .filter(
                InterviewQuestion.interview_session_id == session_obj.id,
                InterviewAnswer.user_id == g.current_user.id,
            )
            .distinct()
            .count()
        )
        all_answered = total_qs > 0 and answered_count >= total_qs
        if all_answered:
            session_obj.status = "completed"
            if session_obj.completed_at is None:
                session_obj.completed_at = now_utc
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify({"error": "Failed to save your answer to the database."}), 500

    return (
        jsonify(
            {
                "answer_id": new_answer.id,
                "question_id": question.id,
                "answered_count": answered_count,
                "total_questions": total_qs,
                "all_answered": all_answered,
                "completion_url": url_for("interviews.interview_complete", session_id=session_obj.id),
            }
        ),
        201,
    )


def _compute_session_eval_summary(session_obj):
    evaluations = []
    for q in session_obj.questions:
        for ans in q.answers:
            if ans.evaluation is not None:
                evaluations.append(ans.evaluation)
    if not evaluations:
        return None

    def avg(attr):
        vals = [getattr(e, attr) for e in evaluations if getattr(e, attr) is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    return {
        "evaluated_count": len(evaluations),
        "overall_score": avg("overall_score"),
        "technical_score": avg("technical_score"),
        "relevance_score": avg("relevance_score"),
        "completeness_score": avg("completeness_score"),
        "communication_score": avg("communication_score"),
        "grammar_score": avg("grammar_score"),
    }


@interviews_bp.route("/interviews/<int:session_id>/evaluate", methods=["POST"])
@login_required
def evaluate_session(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    wants_json = (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )
    detail_url = url_for("interviews.interview_detail", session_id=session_obj.id)

    answers_to_eval = []
    total_answers = 0
    for q in session_obj.questions:
        for ans in q.answers:
            if ans.user_id == g.current_user.id:
                total_answers += 1
                if ans.evaluation is None:
                    answers_to_eval.append((q, ans))

    if total_answers == 0:
        if wants_json:
            return jsonify({"error": "No candidate answers were recorded for this session yet.", "retryable": False}), 400
        flash("No candidate answers were recorded for this session yet.", "warning")
        return redirect(url_for("interviews.interview_complete", session_id=session_obj.id))

    if not answers_to_eval:
        if wants_json:
            return jsonify({"status": "evaluated", "evaluated_count": 0, "redirect_url": detail_url}), 200
        flash("All recorded answers in this session have already been evaluated.", "success")
        return redirect(detail_url)

    api_key = current_app.config.get("GEMINI_API_KEY")
    model_name = current_app.config.get("GEMINI_MODEL")
    timeout = current_app.config.get("GEMINI_TIMEOUT_SECONDS", 45)

    evaluated_now = 0
    for q, ans in answers_to_eval:
        if (ans.answer_text or "").strip().startswith("[Unanswered"):
            eval_record = AnswerEvaluation(
                interview_answer_id=ans.id,
                relevance_score=0.0,
                technical_score=0.0,
                conceptual_score=0.0,
                problem_solving_score=0.0,
                completeness_score=0.0,
                communication_score=0.0,
                grammar_score=0.0,
                overall_score=0.0,
                strengths=[],
                weaknesses=["No response was recorded within the 30-second answering window."],
                missing_concepts=list(q.expected_answer_points or []),
                improvement_suggestion="Use the 30-second window to provide at least a structured summary of the core concept.",
                improved_answer="Provide a concise definition, key steps, and one concrete example.",
            )
            db.session.add(eval_record)
            db.session.commit()
            evaluated_now += 1
            continue

        try:
            content = evaluate_answer_content(
                question_text=q.question_text,
                answer_text=ans.answer_text,
                question_type=q.question_type,
                difficulty=q.difficulty or session_obj.difficulty,
                experience_level=session_obj.experience_level,
                expected_answer_points=q.expected_answer_points,
                api_key=api_key,
                model_name=model_name,
                timeout_seconds=timeout,
            )
            fluency = evaluate_transcript_fluency(
                answer_text=ans.answer_text,
                api_key=api_key,
                model_name=model_name,
                timeout_seconds=timeout,
            )
        except (
            EvaluationConfigError,
            EvaluationError,
            FluencyEvaluationConfigError,
            FluencyEvaluationError,
        ) as exc:
            db.session.rollback()
            if wants_json:
                return jsonify({"error": str(exc), "retryable": True}), 503
            flash(str(exc), "error")
            return redirect(url_for("interviews.interview_complete", session_id=session_obj.id))

        combined_overall = round(
            (content["overall_content_score"] * 0.75) + (fluency["communication_score"] * 0.25),
            1,
        )
        weaknesses = list(content.get("weaknesses") or [])
        for stmt in content.get("incorrect_statements") or []:
            weaknesses.append(f"Incorrect statement: {stmt}")

        eval_record = AnswerEvaluation(
            interview_answer_id=ans.id,
            relevance_score=content["relevance_score"],
            technical_score=content["technical_score"],
            conceptual_score=content["conceptual_score"],
            problem_solving_score=content["problem_solving_score"],
            completeness_score=content["completeness_score"],
            communication_score=fluency["communication_score"],
            grammar_score=fluency["grammar_score"],
            overall_score=combined_overall,
            strengths=content.get("strengths") or [],
            weaknesses=weaknesses,
            missing_concepts=content.get("missing_concepts") or [],
            improvement_suggestion=(
                f"{content['improvement_suggestion']} (Transcript fluency note: {fluency['fluency_note']})"
            ),
            improved_answer=content["improved_answer"],
        )
        db.session.add(eval_record)
        db.session.commit()
        evaluated_now += 1

    if wants_json:
        return jsonify({"status": "evaluated", "evaluated_count": evaluated_now, "redirect_url": detail_url}), 200
    flash(f"Successfully evaluated {evaluated_now} answer(s) with Gemini AI!", "success")
    return redirect(detail_url)


@interviews_bp.route("/interviews/<int:session_id>/complete", methods=["GET", "POST"])
@login_required
def interview_complete(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    if request.method == "POST":
        now_utc = datetime.now(timezone.utc)
        if session_obj.started_at is None:
            session_obj.started_at = now_utc
        if session_obj.completed_at is None:
            session_obj.completed_at = now_utc
        session_obj.status = "completed"
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            return jsonify({"error": "Could not finalize interview session."}), 500

        return (
            jsonify(
                {
                    "status": "completed",
                    "redirect_url": url_for(
                        "interviews.interview_complete", session_id=session_obj.id
                    ),
                }
            ),
            200,
        )

    total_questions = len(session_obj.questions) or session_obj.total_questions
    answered_count = (
        db.session.query(InterviewAnswer.interview_question_id)
        .join(
            InterviewQuestion,
            InterviewAnswer.interview_question_id == InterviewQuestion.id,
        )
        .filter(
            InterviewQuestion.interview_session_id == session_obj.id,
            InterviewAnswer.user_id == g.current_user.id,
        )
        .distinct()
        .count()
    )

    elapsed_display = f"{session_obj.duration} mins (configured)"
    if session_obj.started_at and session_obj.completed_at:
        start_dt = session_obj.started_at
        end_dt = session_obj.completed_at
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)
        elapsed_seconds = max(0, int((end_dt - start_dt).total_seconds()))
        mins, secs = divmod(elapsed_seconds, 60)
        elapsed_display = f"{mins}m {secs:02d}s"

    eval_summary = _compute_session_eval_summary(session_obj)
    return render_template(
        "interview_complete.html",
        session_obj=session_obj,
        total_questions=total_questions,
        answered_count=answered_count,
        elapsed_display=elapsed_display,
        eval_summary=eval_summary,
        audio_status=analyze_audio_metrics(),
    )


@interviews_bp.route("/interviews/<int:session_id>")
@login_required
def interview_detail(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)
    eval_summary = _compute_session_eval_summary(session_obj)
    return render_template(
        "interview_detail.html",
        session_obj=session_obj,
        eval_summary=eval_summary,
        audio_status=analyze_audio_metrics(),
    )


@interviews_bp.route("/interviews/<int:session_id>/delete", methods=["POST"])
@login_required
def delete_interview(session_id):
    session_obj = db.get_or_404(InterviewSession, session_id)
    if session_obj.user_id != g.current_user.id:
        abort(403)

    db.session.delete(session_obj)
    db.session.commit()

    flash("Interview session deleted.", "success")
    return redirect(url_for("interviews.list_interviews"))
