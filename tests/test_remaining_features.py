from datetime import datetime, timedelta, timezone
import io
import math
import os
import re
import struct
import tempfile
import unittest
from unittest.mock import patch
import wave
from backend import create_app
from backend.extensions import db
from backend.models import (
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
    PasswordResetToken,
    User,
)
from backend.services.audio_analysis_service import analyze_audio_metrics
from backend.config import Config


def make_test_wav_bytes(sample_rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        frames = []
        # 1.0s speech tone
        for i in range(sample_rate):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
            frames.append(struct.pack("<h", val))
        # 0.7s silence pause (>= 0.4s -> pause_count = 1)
        for _ in range(int(sample_rate * 0.7)):
            frames.append(struct.pack("<h", 0))
        # 1.0s speech tone
        for i in range(sample_rate):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate))
            frames.append(struct.pack("<h", val))

        wf.writeframes(b"".join(frames))
    return buf.getvalue()


class RemainingFeaturesTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_remaining.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-remaining"
            SMTP_HOST = "smtp.example.com"
            SMTP_PORT = 587
            SMTP_USERNAME = "noreply@example.com"
            SMTP_PASSWORD = "app-password"
            SMTP_FROM_EMAIL = "noreply@example.com"
            SMTP_USE_TLS = True
            PASSWORD_RESET_EXPIRY_MINUTES = 30

        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.temp_dir.cleanup()

    def extract_csrf(self, response):
        html = response.get_data(as_text=True)
        match = re.search(
            r'(?:name="csrf_token"\s+value="([^"]+)"|name="csrf-token"\s+content="([^"]+)")',
            html,
        )
        self.assertIsNotNone(match, "CSRF token missing")
        return match.group(1) or match.group(2)

    def create_user(self, full_name="Aarav Rao", email="aarav@example.com", password="OldPassword123!"):
        with self.app.app_context():
            user = User(full_name=full_name, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            return user.id

    def login_user(self, email="aarav@example.com", password="OldPassword123!"):
        tok = self.extract_csrf(self.client.get("/login"))
        return self.client.post(
            "/login",
            data={"csrf_token": tok, "email": email, "password": password},
            follow_redirects=False,
        )

    def test_01_forgot_password_smtp_not_configured(self):
        self.app.config["SMTP_HOST"] = ""
        tok = self.extract_csrf(self.client.get("/forgot-password"))
        res = self.client.post(
            "/forgot-password",
            data={"csrf_token": tok, "email": "anyone@example.com"},
        )
        self.assertEqual(res.status_code, 503)
        self.assertIn("not configured", res.get_data(as_text=True))

    def test_02_forgot_password_and_reset_flow_prevents_enumeration_and_reuse(self):
        user_id = self.create_user()
        sent_urls = []

        def fake_send(to_email, full_name, reset_url, expiry_minutes=30):
            sent_urls.append((to_email, reset_url))

        with patch("backend.routes.auth.send_password_reset_email", side_effect=fake_send):
            # Unregistered email returns same generic message and sends no email
            tok1 = self.extract_csrf(self.client.get("/forgot-password"))
            unknown_res = self.client.post(
                "/forgot-password",
                data={"csrf_token": tok1, "email": "nobody@example.com"},
                follow_redirects=True,
            )
            self.assertEqual(unknown_res.status_code, 200)
            self.assertIn("If an account with that email exists", unknown_res.get_data(as_text=True))
            self.assertEqual(len(sent_urls), 0)

            # Registered email generates token and sends email
            tok2 = self.extract_csrf(self.client.get("/forgot-password"))
            known_res = self.client.post(
                "/forgot-password",
                data={"csrf_token": tok2, "email": "aarav@example.com"},
                follow_redirects=True,
            )
            self.assertEqual(known_res.status_code, 200)
            self.assertIn("If an account with that email exists", known_res.get_data(as_text=True))
            self.assertEqual(len(sent_urls), 1)

        raw_token = sent_urls[0][1].rsplit("/", 1)[-1]
        reset_page = self.client.get(f"/reset-password/{raw_token}")
        self.assertEqual(reset_page.status_code, 200)
        reset_csrf = self.extract_csrf(reset_page)

        # Mismatched passwords rejected
        bad_reset = self.client.post(
            f"/reset-password/{raw_token}",
            data={
                "csrf_token": reset_csrf,
                "password": "NewPassword123!",
                "confirm_password": "DifferentPassword123!",
            },
        )
        self.assertEqual(bad_reset.status_code, 400)
        self.assertIn("do not match", bad_reset.get_data(as_text=True))

        # Valid reset updates password and marks token used
        ok_reset = self.client.post(
            f"/reset-password/{raw_token}",
            data={
                "csrf_token": self.extract_csrf(bad_reset),
                "password": "NewPassword123!",
                "confirm_password": "NewPassword123!",
            },
            follow_redirects=False,
        )
        self.assertEqual(ok_reset.status_code, 302)
        self.assertIn("/login", ok_reset.headers["Location"])

        # Reusing the same token fails
        reuse_res = self.client.get(f"/reset-password/{raw_token}")
        self.assertEqual(reuse_res.status_code, 400)
        self.assertIn("invalid, expired, or has already been used", reuse_res.get_data(as_text=True))

        # Old password fails, new password succeeds
        self.assertEqual(self.login_user(password="OldPassword123!").status_code, 401)
        self.assertEqual(self.login_user(password="NewPassword123!").status_code, 302)

    def test_03_expired_reset_token_rejected(self):
        user_id = self.create_user(email="exp@example.com")
        sent_urls = []
        with patch(
            "backend.routes.auth.send_password_reset_email",
            side_effect=lambda to_email, full_name, reset_url, expiry_minutes=30: sent_urls.append(reset_url),
        ):
            tok = self.extract_csrf(self.client.get("/forgot-password"))
            self.client.post("/forgot-password", data={"csrf_token": tok, "email": "exp@example.com"})

        raw_token = sent_urls[0].rsplit("/", 1)[-1]
        with self.app.app_context():
            rec = PasswordResetToken.query.filter_by(user_id=user_id).first()
            rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
            db.session.commit()

        res = self.client.get(f"/reset-password/{raw_token}")
        self.assertEqual(res.status_code, 400)
        self.assertIn("invalid, expired", res.get_data(as_text=True))

    def test_04_settings_change_password_workflow(self):
        self.create_user(email="sec@example.com", password="StartPassword1!")
        self.assertEqual(self.login_user(email="sec@example.com", password="StartPassword1!").status_code, 302)

        settings_page = self.client.get("/settings")
        csrf = self.extract_csrf(settings_page)

        # Wrong current password rejected
        wrong_cur = self.client.post(
            "/settings/change-password",
            data={
                "csrf_token": csrf,
                "current_password": "WrongPassword1!",
                "new_password": "UpdatedPassword2!",
                "confirm_password": "UpdatedPassword2!",
            },
            follow_redirects=True,
        )
        self.assertIn("Current password is incorrect", wrong_cur.get_data(as_text=True))

        # Valid change succeeds
        ok_change = self.client.post(
            "/settings/change-password",
            data={
                "csrf_token": self.extract_csrf(wrong_cur),
                "current_password": "StartPassword1!",
                "new_password": "UpdatedPassword2!",
                "confirm_password": "UpdatedPassword2!",
            },
            follow_redirects=True,
        )
        self.assertIn("Password updated successfully", ok_change.get_data(as_text=True))

        # Logout and verify new password works
        self.client.post("/logout", data={"csrf_token": self.extract_csrf(ok_change)})
        self.assertEqual(self.login_user(email="sec@example.com", password="StartPassword1!").status_code, 401)
        self.assertEqual(self.login_user(email="sec@example.com", password="UpdatedPassword2!").status_code, 302)

    def test_05_direct_audio_metrics_service_and_upload(self):
        wav_bytes = make_test_wav_bytes()
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        try:
            with os.fdopen(tmp_fd, "wb") as f:
                f.write(wav_bytes)
            metrics = analyze_audio_metrics(
                tmp_path,
                transcript_text="Um I used Flask blueprints and SQLite actually.",
            )
        finally:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)

        self.assertTrue(metrics["available"])
        self.assertAlmostEqual(metrics["audio_duration_seconds"], 2.7, delta=0.15)
        self.assertGreaterEqual(metrics["speech_duration_seconds"], 1.8)
        self.assertEqual(metrics["pause_count"], 1)
        self.assertGreater(metrics["speaking_rate_wpm"], 0)
        self.assertEqual(metrics["filler_word_count"], 2)
        self.assertIsNone(metrics["pronunciation_score"])

        # Test multipart WAV upload on POST /interviews/<id>/answers
        user_id = self.create_user(email="audio@example.com", password="AudioPass123!")
        self.assertEqual(self.login_user(email="audio@example.com", password="AudioPass123!").status_code, 302)

        with self.app.app_context():
            s = InterviewSession(
                user_id=user_id,
                job_role="Python Developer",
                experience_level="Fresher",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=1,
                status="questions_ready",
            )
            db.session.add(s)
            db.session.flush()
            q = InterviewQuestion(
                interview_session_id=s.id,
                question_text="Explain Flask.",
                question_type="Technical",
                difficulty="Medium",
                question_order=1,
            )
            db.session.add(q)
            db.session.commit()
            sid, qid = s.id, q.id

        csrf = self.extract_csrf(self.client.get(f"/interview/live?session_id={sid}"))
        upload_res = self.client.post(
            f"/interviews/{sid}/answers",
            data={
                "question_id": str(qid),
                "answer_text": "Um I used Flask blueprints and SQLite actually.",
                "answer_duration": "3",
                "audio_file": (io.BytesIO(wav_bytes), f"answer_{qid}.wav"),
            },
            headers={"X-CSRFToken": csrf},
            content_type="multipart/form-data",
        )
        self.assertEqual(upload_res.status_code, 201)

        with self.app.app_context():
            ans = InterviewAnswer.query.filter_by(interview_question_id=qid).first()
            self.assertIsNotNone(ans.audio_metrics)
            self.assertTrue(ans.audio_metrics["available"])
            self.assertEqual(ans.audio_metrics["pause_count"], 1)

        detail_html = self.client.get(f"/interviews/{sid}").get_data(as_text=True)
        self.assertIn("Measured Audio Metrics:", detail_html)
        self.assertIn("Pauses: 1", detail_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
