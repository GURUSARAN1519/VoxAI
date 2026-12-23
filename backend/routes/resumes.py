import os
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for
from backend.extensions import db
from backend.models.resume import Resume
from backend.models.resume_analysis import ResumeAnalysis
from backend.services.resume_service import (
    ResumeAnalysisConfigError,
    ResumeAnalysisError,
    analyze_resume_text,
)
from backend.utils.auth_helpers import login_required
from backend.utils.pdf_utils import (
    PDFExtractionError,
    PDFValidationError,
    extract_pdf_text,
    validate_pdf_upload,
)

resumes_bp = Blueprint("resumes", __name__)


@resumes_bp.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    return response


def _build_analysis_record(resume_id, user_id, target_role, analysis_data):
    return ResumeAnalysis(
        resume_id=resume_id,
        user_id=user_id,
        skills={
            "technical": analysis_data.get("technical_skills", []),
            "soft": analysis_data.get("soft_skills", []),
        },
        education_summary={
            "target_role": target_role,
            "candidate_info": analysis_data.get("candidate_info", {}),
            "education": analysis_data.get("education", []),
            "certifications": analysis_data.get("certifications", []),
        },
        experience_summary=analysis_data.get("experience", []),
        project_summary=analysis_data.get("projects", []),
        strengths=analysis_data.get("strengths", []),
        weaknesses=analysis_data.get("weaknesses", []),
        skill_gaps={
            "missing_skills": analysis_data.get("missing_skills", []),
            "job_role_compatibility": analysis_data.get("job_role_compatibility", []),
            "recommended_topics": analysis_data.get("recommended_interview_topics", []),
        },
        improvement_suggestions=analysis_data.get("improvement_suggestions", []),
        overall_score=analysis_data.get("overall_score"),
        analysis_status="completed",
    )


def _run_analysis_for_resume(resume, user_id, target_role):
    try:
        analysis_data = analyze_resume_text(
            resume.extracted_text,
            target_role=target_role,
            api_key=current_app.config.get("GEMINI_API_KEY"),
            model_name=current_app.config.get("GEMINI_MODEL"),
            timeout_seconds=current_app.config.get("GEMINI_TIMEOUT_SECONDS", 45),
        )
        record = _build_analysis_record(resume.id, user_id, target_role, analysis_data)
        db.session.add(record)
        db.session.commit()
        return record, None
    except (ResumeAnalysisConfigError, ResumeAnalysisError) as exc:
        failed_record = ResumeAnalysis(
            resume_id=resume.id,
            user_id=user_id,
            education_summary={"target_role": target_role},
            improvement_suggestions=[str(exc)],
            analysis_status="failed",
        )
        db.session.add(failed_record)
        db.session.commit()
        return failed_record, str(exc)


@resumes_bp.route("/resumes")
@login_required
def list_resumes():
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


@resumes_bp.route("/resumes/upload", methods=["POST"])
@login_required
def upload_resume():
    uploaded_file = request.files.get("resume_file")
    target_role = (request.form.get("target_role") or "").strip()[:120]

    try:
        meta = validate_pdf_upload(
            uploaded_file,
            max_bytes=current_app.config.get("MAX_RESUME_SIZE_BYTES", 5 * 1024 * 1024),
        )
    except PDFValidationError as exc:
        flash(str(exc), "error")
        return redirect(url_for("resumes.list_resumes"))

    project_root = os.path.abspath(os.path.join(current_app.root_path, os.pardir))
    upload_root = current_app.config.get("UPLOAD_FOLDER") or os.path.join(
        project_root, "uploads"
    )
    user_upload_dir = os.path.join(upload_root, str(g.current_user.id))
    os.makedirs(user_upload_dir, exist_ok=True)
    saved_path = os.path.join(user_upload_dir, meta["stored_filename"])
    uploaded_file.save(saved_path)

    try:
        extracted_text = extract_pdf_text(saved_path)
    except PDFExtractionError as exc:
        if os.path.isfile(saved_path):
            try:
                os.remove(saved_path)
            except OSError:
                pass
        flash(str(exc), "error")
        return redirect(url_for("resumes.list_resumes"))

    resume = Resume(
        user_id=g.current_user.id,
        original_filename=meta["original_filename"],
        stored_filename=meta["stored_filename"],
        file_path=saved_path,
        file_type=meta["file_type"],
        file_size=meta["file_size"],
        extracted_text=extracted_text,
    )
    db.session.add(resume)
    db.session.commit()

    _, error_msg = _run_analysis_for_resume(resume, g.current_user.id, target_role)
    if error_msg:
        flash(
            f"Resume uploaded and text extracted, but AI analysis failed: {error_msg}",
            "warning",
        )
    else:
        flash("Resume uploaded, extracted, and analyzed successfully!", "success")

    return redirect(url_for("resumes.resume_detail", resume_id=resume.id))


@resumes_bp.route("/resumes/<int:resume_id>/analyze", methods=["POST"])
@login_required
def analyze_resume(resume_id):
    resume = db.get_or_404(Resume, resume_id)
    if resume.user_id != g.current_user.id:
        abort(403)

    target_role = (request.form.get("target_role") or "").strip()[:120]

    if not resume.extracted_text and resume.file_path and os.path.isfile(resume.file_path):
        try:
            resume.extracted_text = extract_pdf_text(resume.file_path)
            db.session.commit()
        except PDFExtractionError as exc:
            flash(str(exc), "error")
            return redirect(url_for("resumes.resume_detail", resume_id=resume.id))

    if not resume.extracted_text:
        flash("No extracted text is available on this resume record.", "error")
        return redirect(url_for("resumes.resume_detail", resume_id=resume.id))

    _, error_msg = _run_analysis_for_resume(resume, g.current_user.id, target_role)
    if error_msg:
        flash(error_msg, "error")
    else:
        flash("Resume analysis completed successfully!", "success")

    return redirect(url_for("resumes.resume_detail", resume_id=resume.id))


@resumes_bp.route("/resumes/compare")
@login_required
def compare_resumes():
    resumes = (
        Resume.query.filter_by(user_id=g.current_user.id)
        .order_by(Resume.uploaded_at.desc())
        .all()
    )
    left_id = request.args.get("left", type=int)
    right_id = request.args.get("right", type=int)

    if not left_id or not right_id:
        if len(resumes) >= 2:
            left_id = resumes[1].id
            right_id = resumes[0].id
        else:
            flash("Upload at least two resumes to compare analyses over time.", "warning")
            return redirect(url_for("resumes.list_resumes"))

    left_resume = db.get_or_404(Resume, left_id)
    right_resume = db.get_or_404(Resume, right_id)
    if left_resume.user_id != g.current_user.id or right_resume.user_id != g.current_user.id:
        abort(403)

    def latest_completed(resume_obj):
        for item in resume_obj.analyses:
            if item.analysis_status == "completed":
                return item
        return resume_obj.analyses[0] if resume_obj.analyses else None

    left_analysis = latest_completed(left_resume)
    right_analysis = latest_completed(right_resume)

    left_skills = set(left_analysis.technical_skills_list) if left_analysis else set()
    right_skills = set(right_analysis.technical_skills_list) if right_analysis else set()
    added_skills = sorted(right_skills - left_skills)
    removed_skills = sorted(left_skills - right_skills)
    shared_skills = sorted(left_skills & right_skills)

    left_gaps = set(left_analysis.missing_skills_list) if left_analysis else set()
    right_gaps = set(right_analysis.missing_skills_list) if right_analysis else set()
    resolved_gaps = sorted(left_gaps - right_gaps)

    score_delta = None
    if (
        left_analysis
        and right_analysis
        and left_analysis.overall_score is not None
        and right_analysis.overall_score is not None
    ):
        score_delta = round(right_analysis.overall_score - left_analysis.overall_score, 1)

    return render_template(
        "resume_compare.html",
        resumes=resumes,
        left_resume=left_resume,
        right_resume=right_resume,
        left_analysis=left_analysis,
        right_analysis=right_analysis,
        added_skills=added_skills,
        removed_skills=removed_skills,
        shared_skills=shared_skills,
        resolved_gaps=resolved_gaps,
        score_delta=score_delta,
    )


@resumes_bp.route("/resumes/<int:resume_id>")
@login_required
def resume_detail(resume_id):
    resume = db.get_or_404(Resume, resume_id)
    if resume.user_id != g.current_user.id:
        abort(403)

    completed_analyses = [a for a in resume.analyses if a.analysis_status == "completed"]
    latest_analysis = completed_analyses[0] if completed_analyses else (
        resume.analyses[0] if resume.analyses else None
    )
    default_role = (
        latest_analysis.target_role_used
        if latest_analysis and latest_analysis.target_role_used
        else (
            g.current_user.profile.target_role
            if g.current_user.profile and g.current_user.profile.target_role
            else ""
        )
    )
    return render_template(
        "resume_detail.html",
        resume=resume,
        analyses=resume.analyses,
        latest_analysis=latest_analysis,
        default_role=default_role,
    )


@resumes_bp.route("/resumes/<int:resume_id>/delete", methods=["POST"])
@login_required
def delete_resume(resume_id):
    resume = db.get_or_404(Resume, resume_id)
    if resume.user_id != g.current_user.id:
        abort(403)

    file_path = resume.file_path
    db.session.delete(resume)
    db.session.commit()

    if file_path:
        project_root = os.path.abspath(os.path.join(current_app.root_path, os.pardir))
        upload_root = os.path.abspath(
            current_app.config.get("UPLOAD_FOLDER")
            or os.path.join(project_root, "uploads")
        )
        abs_instance = os.path.abspath(current_app.instance_path)
        abs_target = os.path.abspath(file_path)
        if (abs_target.startswith(abs_instance) or abs_target.startswith(upload_root)) and os.path.isfile(abs_target):
            try:
                os.remove(abs_target)
            except OSError:
                pass

    flash("Resume record deleted.", "success")
    return redirect(url_for("resumes.list_resumes"))
