from functools import wraps
import re
from urllib.parse import urlparse
from flask import flash, g, redirect, request, session, url_for

EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def normalize_email(email):
    return (email or "").strip().lower()


def is_valid_email(email):
    return bool(email and len(email) <= 255 and EMAIL_PATTERN.match(email))


def validate_password_rules(password):
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password.encode("utf-8")) > 72:
        return "Password must be 72 bytes or fewer."
    return None


def is_safe_next_url(target):
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/") and not target.startswith("//")


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if g.current_user is None:
            session.clear()
            flash("Please log in to access your workspace.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view_func(*args, **kwargs)

    return wrapped
