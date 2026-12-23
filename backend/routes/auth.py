from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from backend.extensions import db
from backend.models.user import PasswordResetToken, User
from backend.models.user_profile import UserProfile
from backend.utils.auth_helpers import (
    is_safe_next_url,
    is_valid_email,
    normalize_email,
    validate_password_rules,
)
from backend.utils.email_utils import (
    EmailConfigError,
    EmailDeliveryError,
    is_smtp_configured,
    send_password_reset_email,
)

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.current_user is not None:
        return redirect(url_for("workspace.dashboard"))

    next_url = request.args.get("next") or request.form.get("next") or ""
    email_value = ""

    if request.method == "POST":
        email_value = normalize_email(request.form.get("email"))
        password = request.form.get("password") or ""
        remember_me = bool(request.form.get("remember_me"))

        if not email_value or not password:
            flash("Please enter both your email address and password.", "error")
            return render_template("login.html", email=email_value, next_url=next_url), 400

        if not is_valid_email(email_value):
            flash("Please enter a valid email address.", "error")
            return render_template("login.html", email=email_value, next_url=next_url), 400

        user = User.query.filter_by(email=email_value).first()
        if user is None or not user.check_password(password):
            flash("Invalid email or password.", "error")
            return render_template("login.html", email=email_value, next_url=next_url), 401

        session.clear()
        session["user_id"] = user.id
        session.permanent = remember_me

        if is_safe_next_url(next_url):
            return redirect(next_url)
        return redirect(url_for("workspace.dashboard"))

    return render_template("login.html", email=email_value, next_url=next_url)


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    if g.current_user is not None:
        return redirect(url_for("workspace.dashboard"))

    form_data = {"full_name": "", "email": ""}

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email_value = normalize_email(request.form.get("email"))
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""
        accept_terms = bool(request.form.get("accept_terms"))

        form_data = {"full_name": full_name, "email": email_value}

        if len(full_name) < 2 or len(full_name) > 120:
            flash("Full name must be between 2 and 120 characters.", "error")
            return render_template("signup.html", form_data=form_data), 400

        if not is_valid_email(email_value):
            flash("Please provide a valid email address.", "error")
            return render_template("signup.html", form_data=form_data), 400

        password_error = validate_password_rules(password)
        if password_error:
            flash(password_error, "error")
            return render_template("signup.html", form_data=form_data), 400

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("signup.html", form_data=form_data), 400

        if not accept_terms:
            flash("You must agree to the terms and conditions to create an account.", "error")
            return render_template("signup.html", form_data=form_data), 400

        existing_user = User.query.filter_by(email=email_value).first()
        if existing_user is not None:
            flash("An account with this email already exists.", "error")
            return render_template("signup.html", form_data=form_data), 409

        new_user = User(full_name=full_name, email=email_value)
        new_user.set_password(password)
        new_user.profile = UserProfile()

        try:
            db.session.add(new_user)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash("An account with this email already exists.", "error")
            return render_template("signup.html", form_data=form_data), 409

        flash("Account created successfully! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("signup.html", form_data=form_data)


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out securely.", "success")
    return redirect(url_for("main.landing"))


def _hash_reset_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _get_valid_reset_record(raw_token):
    if not raw_token:
        return None
    token_hash = _hash_reset_token(raw_token)
    record = PasswordResetToken.query.filter_by(token_hash=token_hash).first()
    if record is None or record.used_at is not None:
        return None
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        return None
    return record


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if g.current_user is not None:
        return redirect(url_for("workspace.dashboard"))

    smtp_ready = is_smtp_configured()
    email_value = ""

    if request.method == "POST":
        email_value = normalize_email(request.form.get("email"))
        if not is_valid_email(email_value):
            flash("Please enter a valid email address.", "error")
            return (
                render_template(
                    "forgot_password.html",
                    email=email_value,
                    smtp_ready=smtp_ready,
                ),
                400,
            )

        if not smtp_ready:
            flash(
                "Password reset email service is not configured yet. Configure SMTP_HOST, SMTP_USERNAME, and SMTP_PASSWORD in .env.",
                "warning",
            )
            return (
                render_template(
                    "forgot_password.html",
                    email=email_value,
                    smtp_ready=smtp_ready,
                ),
                503,
            )

        user = User.query.filter_by(email=email_value).first()
        if user is not None:
            now_utc = datetime.now(timezone.utc)
            PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update(
                {"used_at": now_utc}
            )
            raw_token = secrets.token_urlsafe(32)
            expiry_mins = int(current_app.config.get("PASSWORD_RESET_EXPIRY_MINUTES", 30))
            reset_record = PasswordResetToken(
                user_id=user.id,
                token_hash=_hash_reset_token(raw_token),
                expires_at=now_utc + timedelta(minutes=expiry_mins),
            )
            db.session.add(reset_record)
            db.session.commit()

            reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
            try:
                send_password_reset_email(
                    to_email=user.email,
                    full_name=user.full_name,
                    reset_url=reset_url,
                    expiry_minutes=expiry_mins,
                )
            except (EmailConfigError, EmailDeliveryError) as exc:
                flash(str(exc), "error")
                return (
                    render_template(
                        "forgot_password.html",
                        email=email_value,
                        smtp_ready=smtp_ready,
                    ),
                    502,
                )

        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "success",
        )
        return redirect(url_for("auth.forgot_password"))

    return render_template(
        "forgot_password.html",
        email=email_value,
        smtp_ready=smtp_ready,
    )


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if g.current_user is not None:
        return redirect(url_for("workspace.dashboard"))

    record = _get_valid_reset_record(token)
    if record is None:
        flash("This password reset link is invalid, expired, or has already been used.", "error")
        return render_template("reset_password.html", token_valid=False, token=token), 400

    if request.method == "POST":
        new_password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        password_error = validate_password_rules(new_password)
        if password_error:
            flash(password_error, "error")
            return render_template("reset_password.html", token_valid=True, token=token), 400

        if new_password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("reset_password.html", token_valid=True, token=token), 400

        user = db.session.get(User, record.user_id)
        if user is None:
            flash("Account not found.", "error")
            return render_template("reset_password.html", token_valid=False, token=token), 400

        user.set_password(new_password)
        record.used_at = datetime.now(timezone.utc)
        db.session.commit()

        flash("Your password has been reset successfully. Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("reset_password.html", token_valid=True, token=token)
