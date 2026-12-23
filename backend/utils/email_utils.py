from email.message import EmailMessage
import smtplib
from flask import current_app


class EmailConfigError(RuntimeError):
    pass


class EmailDeliveryError(RuntimeError):
    pass


def is_smtp_configured():
    host = (current_app.config.get("SMTP_HOST") or "").strip()
    username = (current_app.config.get("SMTP_USERNAME") or "").strip()
    password = (current_app.config.get("SMTP_PASSWORD") or "").strip()
    return bool(host and username and password)


def send_password_reset_email(to_email, full_name, reset_url, expiry_minutes=30):
    if not is_smtp_configured():
        raise EmailConfigError(
            "Password reset email service is not configured. Set SMTP_HOST, SMTP_USERNAME, and SMTP_PASSWORD in .env."
        )

    host = current_app.config["SMTP_HOST"].strip()
    port = int(current_app.config.get("SMTP_PORT", 587))
    username = current_app.config["SMTP_USERNAME"].strip()
    password = current_app.config["SMTP_PASSWORD"]
    from_email = (current_app.config.get("SMTP_FROM_EMAIL") or username).strip()
    use_tls = bool(current_app.config.get("SMTP_USE_TLS", True))

    msg = EmailMessage()
    msg["Subject"] = "VoxAI — Password Reset Request"
    msg["From"] = from_email
    msg["To"] = to_email
    msg.set_content(
        f"Hello {full_name},\n\n"
        "We received a request to reset your VoxAI account password.\n"
        f"Use the link below within {expiry_minutes} minutes to choose a new password:\n\n"
        f"{reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this email.\n\n"
        "— VoxAI Team"
    )

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            if use_tls:
                server.starttls()
            server.login(username, password)
            server.send_message(msg)
    except smtplib.SMTPException as exc:
        raise EmailDeliveryError("Unable to send password reset email right now.") from exc
    except OSError as exc:
        raise EmailDeliveryError("Could not connect to the SMTP mail server.") from exc
