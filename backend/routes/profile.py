from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from backend.extensions import db
from backend.models.user_profile import UserProfile
from backend.utils.auth_helpers import login_required, validate_password_rules

profile_bp = Blueprint("profile", __name__)

EXPERIENCE_LEVELS = (
    "",
    "Student / Intern",
    "Fresher (0-1 yr)",
    "Junior (1-3 yrs)",
    "Mid-Level (3+ yrs)",
)


@profile_bp.after_request
def add_no_cache_headers(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    return response


def get_or_create_profile(user):
    if user.profile is None:
        profile = UserProfile(user_id=user.id)
        db.session.add(profile)
        db.session.commit()
        return profile
    return user.profile


@profile_bp.route("/profile", methods=["GET", "POST"])
@login_required
def view_profile():
    profile = get_or_create_profile(g.current_user)

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        education = (request.form.get("education") or "").strip()
        college = (request.form.get("college") or "").strip()
        degree = (request.form.get("degree") or "").strip()
        grad_year_raw = (request.form.get("graduation_year") or "").strip()
        target_role = (request.form.get("target_role") or "").strip()
        experience_level = (request.form.get("experience_level") or "").strip()
        bio = (request.form.get("bio") or "").strip()
        source = request.form.get("source") or "profile"

        if len(full_name) < 2 or len(full_name) > 120:
            flash("Full name must be between 2 and 120 characters.", "error")
            return (
                render_template(
                    "profile.html",
                    profile=profile,
                    experience_levels=EXPERIENCE_LEVELS,
                ),
                400,
            )

        if len(phone) > 30:
            flash("Phone number must be 30 characters or fewer.", "error")
            return (
                render_template(
                    "profile.html",
                    profile=profile,
                    experience_levels=EXPERIENCE_LEVELS,
                ),
                400,
            )

        graduation_year = None
        if grad_year_raw:
            try:
                graduation_year = int(grad_year_raw)
            except ValueError:
                flash("Graduation year must be a valid four-digit year.", "error")
                return (
                    render_template(
                        "profile.html",
                        profile=profile,
                        experience_levels=EXPERIENCE_LEVELS,
                    ),
                    400,
                )
            if graduation_year < 1970 or graduation_year > 2040:
                flash("Graduation year must be between 1970 and 2040.", "error")
                return (
                    render_template(
                        "profile.html",
                        profile=profile,
                        experience_levels=EXPERIENCE_LEVELS,
                    ),
                    400,
                )

        if len(education) > 120 or len(college) > 180 or len(degree) > 120 or len(target_role) > 120:
            flash("One or more text fields exceed the allowed length.", "error")
            return (
                render_template(
                    "profile.html",
                    profile=profile,
                    experience_levels=EXPERIENCE_LEVELS,
                ),
                400,
            )

        if experience_level not in EXPERIENCE_LEVELS:
            flash("Please choose a valid experience level.", "error")
            return (
                render_template(
                    "profile.html",
                    profile=profile,
                    experience_levels=EXPERIENCE_LEVELS,
                ),
                400,
            )

        if len(bio) > 1000:
            flash("Bio must be 1000 characters or fewer.", "error")
            return (
                render_template(
                    "profile.html",
                    profile=profile,
                    experience_levels=EXPERIENCE_LEVELS,
                ),
                400,
            )

        g.current_user.full_name = full_name
        profile.phone = phone or None
        profile.education = education or None
        profile.college = college or None
        profile.degree = degree or None
        profile.graduation_year = graduation_year
        profile.target_role = target_role or None
        profile.experience_level = experience_level or None
        profile.bio = bio or None

        db.session.commit()
        flash("Profile updated successfully.", "success")
        if source == "settings":
            return redirect(url_for("workspace.settings"))
        return redirect(url_for("profile.view_profile"))

    return render_template(
        "profile.html",
        profile=profile,
        experience_levels=EXPERIENCE_LEVELS,
    )


@profile_bp.route("/settings/change-password", methods=["POST"])
@login_required
def change_password():
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""
    confirm_password = request.form.get("confirm_password") or ""

    if not current_password or not new_password or not confirm_password:
        flash("Please fill in your current password, new password, and confirmation.", "error")
        return redirect(url_for("workspace.settings"))

    if not g.current_user.check_password(current_password):
        flash("Current password is incorrect.", "error")
        return redirect(url_for("workspace.settings"))

    password_error = validate_password_rules(new_password)
    if password_error:
        flash(password_error, "error")
        return redirect(url_for("workspace.settings"))

    if new_password != confirm_password:
        flash("New password and confirmation do not match.", "error")
        return redirect(url_for("workspace.settings"))

    if new_password == current_password:
        flash("New password must be different from your current password.", "error")
        return redirect(url_for("workspace.settings"))

    g.current_user.set_password(new_password)
    db.session.commit()
    flash("Password updated successfully.", "success")
    return redirect(url_for("workspace.settings"))
