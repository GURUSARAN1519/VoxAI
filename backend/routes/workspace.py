from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from backend.extensions import db
from backend.models.interview import (
    AnswerEvaluation,
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
)
from backend.models.resume import Resume
from backend.models.resume_analysis import ResumeAnalysis
from backend.services.career_service import (
    CareerGuidanceConfigError,
    CareerGuidanceError,
    generate_career_guidance,
)
from backend.routes.interviews import (
    ROLE_PRESETS,
    VALID_DIFFICULTIES,
    VALID_DURATIONS,
    VALID_EXPERIENCE_LEVELS,
    VALID_INTERVIEW_TYPES,
    VALID_QUESTION_COUNTS,
    _compute_session_eval_summary,
)
from backend.routes.profile import EXPERIENCE_LEVELS, get_or_create_profile
from backend.utils.auth_helpers import login_required

workspace_bp = Blueprint("workspace", __name__)


@workspace_bp.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    return response


@workspace_bp.route("/dashboard")
@login_required
def dashboard():
    user_id = g.current_user.id
    profile = g.current_user.profile
    profile_completion = profile.completion_percentage if profile else 0

    total_resumes = Resume.query.filter_by(user_id=user_id).count()
    total_interviews = InterviewSession.query.filter_by(user_id=user_id).count()
    configured_interviews = InterviewSession.query.filter(
        InterviewSession.user_id == user_id,
        InterviewSession.status.in_(["configured", "questions_ready"]),
    ).count()
    completed_interviews = InterviewSession.query.filter_by(
        user_id=user_id, status="completed"
    ).count()

    eval_scores = [
        row[0]
        for row in db.session.query(AnswerEvaluation.overall_score)
        .join(InterviewAnswer, AnswerEvaluation.interview_answer_id == InterviewAnswer.id)
        .filter(InterviewAnswer.user_id == user_id, AnswerEvaluation.overall_score.isnot(None))
        .all()
    ]
    average_score = round(sum(eval_scores) / len(eval_scores), 1) if eval_scores else None
    best_score = round(max(eval_scores), 1) if eval_scores else None

    recent_interviews = (
        InterviewSession.query.filter_by(user_id=user_id)
        .order_by(InterviewSession.created_at.desc())
        .limit(5)
        .all()
    )
    latest_resume = (
        Resume.query.filter_by(user_id=user_id)
        .order_by(Resume.uploaded_at.desc())
        .first()
    )

    return render_template(
        "dashboard.html",
        profile=profile,
        profile_completion=profile_completion,
        total_resumes=total_resumes,
        total_interviews=total_interviews,
        configured_interviews=configured_interviews,
        completed_interviews=completed_interviews,
        average_score=average_score,
        best_score=best_score,
        recent_interviews=recent_interviews,
        latest_resume=latest_resume,
    )


@workspace_bp.route("/resume")
@login_required
def resume_analysis():
    resumes = (
        Resume.query.filter_by(user_id=g.current_user.id)
        .order_by(Resume.uploaded_at.desc())
        .all()
    )
    default_role = (
        g.current_user.profile.target_role
        if g.current_user.profile and g.current_user.profile.target_role
        else ""
    )
    return render_template(
        "resume.html",
        resumes=resumes,
        default_role=default_role,
    )


@workspace_bp.route("/interview/configure")
@login_required
def interview_configure():
    resumes = (
        Resume.query.filter_by(user_id=g.current_user.id)
        .order_by(Resume.uploaded_at.desc())
        .all()
    )
    profile = g.current_user.profile
    default_role = profile.target_role if profile and profile.target_role else "Software Engineer"
    default_exp = (
        profile.experience_level
        if profile and profile.experience_level in VALID_EXPERIENCE_LEVELS
        else "Fresher"
    )
    form_values = {
        "job_role": default_role,
        "experience_level": default_exp,
        "interview_type": "Technical",
        "difficulty": "Medium",
        "duration": "20",
        "total_questions": "5",
        "job_description": "",
        "resume_id": str(resumes[0].id) if resumes else "",
    }
    return render_template(
        "configure.html",
        resumes=resumes,
        profile=profile,
        role_presets=ROLE_PRESETS,
        experience_options=VALID_EXPERIENCE_LEVELS,
        interview_types=VALID_INTERVIEW_TYPES,
        difficulties=VALID_DIFFICULTIES,
        durations=VALID_DURATIONS,
        question_counts=VALID_QUESTION_COUNTS,
        form_values=form_values,
        edit_mode=False,
        session_obj=None,
    )


@workspace_bp.route("/interview/live")
@login_required
def interview_live():
    from flask import flash, redirect, url_for

    session_id = request.args.get("session_id", type=int)
    session_obj = None
    session_questions = []
    initial_index = 0
    answered_count = 0

    if session_id is not None:
        session_obj = db.get_or_404(InterviewSession, session_id)
        if session_obj.user_id != g.current_user.id:
            abort(403)
        if session_obj.status == "completed":
            return redirect(
                url_for("interviews.interview_complete", session_id=session_obj.id)
            )
        if not session_obj.questions:
            flash("Please generate interview questions before starting the interview.", "warning")
            return redirect(url_for("interviews.prepare_interview", session_id=session_obj.id))

        for idx, q in enumerate(session_obj.questions):
            is_answered = any(a.user_id == g.current_user.id for a in q.answers)
            if is_answered:
                answered_count += 1
            session_questions.append(
                {
                    "id": q.id,
                    "order": q.question_order,
                    "text": q.question_text,
                    "type": q.question_type,
                    "difficulty": q.difficulty or session_obj.difficulty,
                    "topic": q.topic or "",
                    "answered": is_answered,
                }
            )

        for idx, q_item in enumerate(session_questions):
            if not q_item["answered"]:
                initial_index = idx
                break

    return render_template(
        "live_interview.html",
        session_obj=session_obj,
        session_questions=session_questions,
        initial_index=initial_index,
        answered_count=answered_count,
    )


@workspace_bp.route("/analytics")
@login_required
def analytics():
    user_id = g.current_user.id
    sessions = (
        InterviewSession.query.filter_by(user_id=user_id)
        .order_by(InterviewSession.created_at.asc())
        .all()
    )

    completed_count = sum(1 for s in sessions if s.status == "completed")
    pending_count = len(sessions) - completed_count

    all_evals = (
        db.session.query(AnswerEvaluation)
        .join(InterviewAnswer, AnswerEvaluation.interview_answer_id == InterviewAnswer.id)
        .filter(InterviewAnswer.user_id == user_id)
        .all()
    )

    def avg_attr(eval_list, attr):
        vals = [getattr(e, attr) for e in eval_list if getattr(e, attr) is not None]
        return round(sum(vals) / len(vals), 1) if vals else 0

    trend_labels = []
    trend_scores = []
    for s in sessions:
        summary = _compute_session_eval_summary(s)
        if summary and summary["overall_score"] is not None:
            trend_labels.append(f"{s.job_role[:16]} ({s.created_at.strftime('%b %d')})")
            trend_scores.append(summary["overall_score"])

    strengths_list = []
    weaknesses_list = []
    for ev in all_evals:
        for item in (ev.strengths or []):
            if item not in strengths_list:
                strengths_list.append(item)
        for item in (ev.weaknesses or []):
            if item not in weaknesses_list:
                weaknesses_list.append(item)

    metrics = {
        "has_data": len(all_evals) > 0,
        "total_sessions": len(sessions),
        "completed_sessions": completed_count,
        "pending_sessions": pending_count,
        "evaluated_answers": len(all_evals),
        "overall": avg_attr(all_evals, "overall_score"),
        "technical": avg_attr(all_evals, "technical_score"),
        "relevance": avg_attr(all_evals, "relevance_score"),
        "conceptual": avg_attr(all_evals, "conceptual_score"),
        "problem_solving": avg_attr(all_evals, "problem_solving_score"),
        "completeness": avg_attr(all_evals, "completeness_score"),
        "communication": avg_attr(all_evals, "communication_score"),
        "grammar": avg_attr(all_evals, "grammar_score"),
        "trend_labels": trend_labels,
        "trend_scores": trend_scores,
        "strengths": strengths_list[:6],
        "weaknesses": weaknesses_list[:6],
    }

    return render_template("analytics.html", metrics=metrics)


@workspace_bp.route("/mentor", methods=["GET", "POST"])
@login_required
def mentor():
    user_id = g.current_user.id
    latest_analysis = (
        ResumeAnalysis.query.filter_by(user_id=user_id, analysis_status="completed")
        .order_by(ResumeAnalysis.created_at.desc())
        .first()
    )
    evals = (
        db.session.query(AnswerEvaluation)
        .join(InterviewAnswer, AnswerEvaluation.interview_answer_id == InterviewAnswer.id)
        .filter(InterviewAnswer.user_id == user_id)
        .all()
    )
    profile = g.current_user.profile
    default_goal = profile.target_role if profile and profile.target_role else "Software Engineer"

    guidance = None
    mentor_question = ""
    target_role = default_goal

    if request.method == "POST":
        mentor_question = (request.form.get("question") or "").strip()
        target_role = (request.form.get("target_role") or default_goal).strip()[:120]

        resume_context = {}
        if latest_analysis:
            resume_context = {
                "technical_skills": latest_analysis.technical_skills_list,
                "soft_skills": latest_analysis.soft_skills_list,
                "missing_skills": latest_analysis.missing_skills_list,
                "strengths": latest_analysis.strengths or [],
                "weaknesses": latest_analysis.weaknesses or [],
                "overall_score": latest_analysis.overall_score,
            }

        interview_context = {"evaluated_answers": len(evals)}
        if evals:
            interview_context["avg_overall"] = round(
                sum(e.overall_score for e in evals if e.overall_score is not None) / len(evals), 1
            )
            interview_context["avg_technical"] = round(
                sum(e.technical_score for e in evals if e.technical_score is not None) / len(evals), 1
            )
            interview_context["avg_communication"] = round(
                sum(e.communication_score for e in evals if e.communication_score is not None) / len(evals), 1
            )

        try:
            guidance = generate_career_guidance(
                user_question=mentor_question,
                target_role=target_role,
                resume_context=resume_context,
                interview_context=interview_context,
                api_key=current_app.config.get("GEMINI_API_KEY"),
                model_name=current_app.config.get("GEMINI_MODEL"),
                timeout_seconds=current_app.config.get("GEMINI_TIMEOUT_SECONDS", 45),
            )
        except (CareerGuidanceConfigError, CareerGuidanceError) as exc:
            flash(str(exc), "error")

    return render_template(
        "mentor.html",
        latest_analysis=latest_analysis,
        eval_count=len(evals),
        default_goal=target_role,
        mentor_question=mentor_question,
        guidance=guidance,
    )


@workspace_bp.route("/history")
@login_required
def history():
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


@workspace_bp.route("/reports")
@login_required
def reports():
    user_id = g.current_user.id
    sessions = (
        InterviewSession.query.filter_by(user_id=user_id)
        .order_by(InterviewSession.created_at.desc())
        .all()
    )

    session_id = request.args.get("session_id", type=int)
    selected_session = None
    if session_id is not None:
        selected_session = db.get_or_404(InterviewSession, session_id)
        if selected_session.user_id != user_id:
            abort(403)
    elif sessions:
        completed = [s for s in sessions if s.status == "completed"]
        selected_session = completed[0] if completed else sessions[0]

    eval_summary = _compute_session_eval_summary(selected_session) if selected_session else None

    report_payload = None
    if selected_session:
        qa_items = []
        strengths = []
        weaknesses = []
        suggestions = []
        for q in selected_session.questions:
            ans = q.answers[0] if q.answers else None
            ev = ans.evaluation if ans else None
            if ev:
                strengths.extend(ev.strengths or [])
                weaknesses.extend(ev.weaknesses or [])
                if ev.improvement_suggestion:
                    suggestions.append(ev.improvement_suggestion)
            qa_items.append(
                {
                    "order": q.question_order,
                    "type": q.question_type,
                    "question": q.question_text,
                    "answer": ans.answer_text if ans else "No answer recorded.",
                    "score": ev.overall_score if ev else None,
                    "feedback": ev.improvement_suggestion if ev else "",
                    "improved_answer": ev.improved_answer if ev else "",
                }
            )

        report_payload = {
            "candidate_name": g.current_user.full_name,
            "candidate_email": g.current_user.email,
            "job_role": selected_session.job_role,
            "interview_type": selected_session.interview_type,
            "difficulty": selected_session.difficulty,
            "experience_level": selected_session.experience_level,
            "duration": selected_session.duration,
            "date": selected_session.created_at.strftime("%b %d, %Y"),
            "status": selected_session.status,
            "eval_summary": eval_summary,
            "qa_items": qa_items,
            "strengths": list(dict.fromkeys(strengths))[:8],
            "weaknesses": list(dict.fromkeys(weaknesses))[:8],
            "suggestions": list(dict.fromkeys(suggestions))[:6],
        }

    return render_template(
        "reports.html",
        sessions=sessions,
        session_obj=selected_session,
        eval_summary=eval_summary,
        report_payload=report_payload,
    )


@workspace_bp.route("/settings")
@login_required
def settings():
    profile = get_or_create_profile(g.current_user)
    resumes = (
        Resume.query.filter_by(user_id=g.current_user.id)
        .order_by(Resume.uploaded_at.desc())
        .all()
    )
    return render_template(
        "settings.html",
        profile=profile,
        resumes=resumes,
        experience_levels=EXPERIENCE_LEVELS,
    )
