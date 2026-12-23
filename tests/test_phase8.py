import os
import re
import tempfile
import unittest
from backend import create_app
from backend.extensions import db
from backend.models import InterviewAnswer, InterviewQuestion, InterviewSession, User
from backend.config import Config


class Phase8VoiceInterviewTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phase8.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phase8"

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

    def create_and_login(self, full_name="Aarav Rao", email="aarav8@example.com"):
        with self.app.app_context():
            user = User(full_name=full_name, email=email)
            user.set_password("Password123!")
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        tok = self.extract_csrf(self.client.get("/login"))
        res = self.client.post(
            "/login",
            data={"csrf_token": tok, "email": email, "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        return user_id

    def seed_session_with_questions(self, user_id, count=3):
        with self.app.app_context():
            session_obj = InterviewSession(
                user_id=user_id,
                job_role="Python Developer",
                experience_level="Fresher",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=count,
                status="questions_ready",
            )
            db.session.add(session_obj)
            db.session.flush()
            q_ids = []
            for idx in range(1, count + 1):
                q = InterviewQuestion(
                    interview_session_id=session_obj.id,
                    question_text=f"Question {idx}: Explain Python concept {idx}.",
                    question_type="Technical",
                    difficulty="Medium",
                    question_order=idx,
                )
                db.session.add(q)
                db.session.flush()
                q_ids.append(q.id)
            db.session.commit()
            return session_obj.id, q_ids

    def test_01_live_room_renders_voice_controls_and_scripts(self):
        user_id = self.create_and_login()
        sid, _ = self.seed_session_with_questions(user_id, count=3)

        live_res = self.client.get(f"/interview/live?session_id={sid}")
        self.assertEqual(live_res.status_code, 200)
        html = live_res.get_data(as_text=True)
        self.assertIn("Question 1 / 3", html)
        self.assertIn("Explain Python concept 1.", html)
        self.assertIn("btn-mic-start", html)
        self.assertIn("btn-mic-stop", html)
        self.assertIn("btn-tts-pause-resume", html)
        self.assertIn("btn-repeat-question", html)
        self.assertIn("voice-select", html)
        self.assertIn("speech_service.js", html)
        self.assertIn("interview_room.js", html)

    def test_02_start_submit_answers_duplicate_guard_and_auto_complete(self):
        user_id = self.create_and_login()
        sid, q_ids = self.seed_session_with_questions(user_id, count=2)

        live_res = self.client.get(f"/interview/live?session_id={sid}")
        csrf = self.extract_csrf(live_res)

        # Start interview updates status and started_at
        start_res = self.client.post(
            f"/interviews/{sid}/start",
            json={},
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(start_res.status_code, 200)
        self.assertEqual(start_res.get_json()["status"], "in_progress")

        # Empty answer rejected
        empty_res = self.client.post(
            f"/interviews/{sid}/answers",
            json={"question_id": q_ids[0], "answer_text": "   ", "answer_duration": 10},
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(empty_res.status_code, 400)

        # Valid first answer saved
        a1_res = self.client.post(
            f"/interviews/{sid}/answers",
            json={
                "question_id": q_ids[0],
                "answer_text": "Edited transcript for question 1.",
                "answer_duration": 25,
            },
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(a1_res.status_code, 201)
        a1_json = a1_res.get_json()
        self.assertEqual(a1_json["answered_count"], 1)
        self.assertFalse(a1_json["all_answered"])

        # Duplicate submission for same question blocked with 409
        dup_res = self.client.post(
            f"/interviews/{sid}/answers",
            json={
                "question_id": q_ids[0],
                "answer_text": "Second attempt should be rejected.",
                "answer_duration": 12,
            },
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(dup_res.status_code, 409)

        # Resuming /interview/live advances to Question 2 / 2 automatically
        resume_live = self.client.get(f"/interview/live?session_id={sid}")
        resume_html = resume_live.get_data(as_text=True)
        self.assertIn("Question 2 / 2", resume_html)
        self.assertIn("1 Answered", resume_html)

        # Submit final answer -> marks session completed
        a2_res = self.client.post(
            f"/interviews/{sid}/answers",
            json={
                "question_id": q_ids[1],
                "answer_text": "Final answer for question 2.",
                "answer_duration": 30,
            },
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(a2_res.status_code, 201)
        a2_json = a2_res.get_json()
        self.assertTrue(a2_json["all_answered"])

        with self.app.app_context():
            s = db.session.get(InterviewSession, sid)
            self.assertEqual(s.status, "completed")
            self.assertIsNotNone(s.started_at)
            self.assertIsNotNone(s.completed_at)
            self.assertEqual(InterviewAnswer.query.filter_by(user_id=user_id).count(), 2)

        # Completion page shows real counts and NO fake scores
        comp_res = self.client.get(f"/interviews/{sid}/complete")
        self.assertEqual(comp_res.status_code, 200)
        comp_html = comp_res.get_data(as_text=True)
        self.assertIn("Interview Session Completed", comp_html)
        self.assertIn("2 / 2", comp_html)
        self.assertIn("Python Developer", comp_html)
        self.assertIn("Evaluate Answers with AI", comp_html)

        # Re-opening live room for completed session redirects to completion page
        reopen = self.client.get(f"/interview/live?session_id={sid}", follow_redirects=False)
        self.assertEqual(reopen.status_code, 302)
        self.assertIn(f"/interviews/{sid}/complete", reopen.headers["Location"])

    def test_03_early_end_interview_and_cross_user_protection(self):
        owner_id = self.create_and_login("Owner", "owner8@example.com")
        sid, q_ids = self.seed_session_with_questions(owner_id, count=3)

        # Seed a separate session for User B to verify cross-session question_id rejection too
        live_res = self.client.get(f"/interview/live?session_id={sid}")
        csrf = self.extract_csrf(live_res)

        self.client.post(f"/interviews/{sid}/start", json={}, headers={"X-CSRFToken": csrf})
        self.client.post(
            f"/interviews/{sid}/answers",
            json={"question_id": q_ids[0], "answer_text": "Answered Q1 only.", "answer_duration": 18},
            headers={"X-CSRFToken": csrf},
        )
        end_res = self.client.post(
            f"/interviews/{sid}/complete",
            json={},
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(end_res.status_code, 200)

        comp_res = self.client.get(f"/interviews/{sid}/complete")
        self.assertIn("1 / 3", comp_res.get_data(as_text=True))

        # Attacker cannot start, submit answer, complete, or view completion page
        logout_tok = self.extract_csrf(self.client.get("/dashboard"))
        self.client.post("/logout", data={"csrf_token": logout_tok})
        self.create_and_login("Attacker", "attacker8@example.com")
        atk_csrf = self.extract_csrf(self.client.get("/dashboard"))

        self.assertEqual(
            self.client.post(f"/interviews/{sid}/start", json={}, headers={"X-CSRFToken": atk_csrf}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/interviews/{sid}/answers",
                json={"question_id": q_ids[1], "answer_text": "Hijack"},
                headers={"X-CSRFToken": atk_csrf},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/interviews/{sid}/complete", json={}, headers={"X-CSRFToken": atk_csrf}).status_code,
            403,
        )
        self.assertEqual(self.client.get(f"/interviews/{sid}/complete").status_code, 403)

    def test_04_csrf_and_cross_session_question_validation(self):
        user_id = self.create_and_login("Tester", "tester8@example.com")
        sid1, _ = self.seed_session_with_questions(user_id, count=2)
        _, q_ids_2 = self.seed_session_with_questions(user_id, count=2)

        csrf = self.extract_csrf(self.client.get(f"/interview/live?session_id={sid1}"))
        # Question from session 2 cannot be submitted to session 1
        mismatch = self.client.post(
            f"/interviews/{sid1}/answers",
            json={"question_id": q_ids_2[0], "answer_text": "Wrong session question"},
            headers={"X-CSRFToken": csrf},
        )
        self.assertEqual(mismatch.status_code, 404)

        # Missing CSRF token rejected
        no_csrf = self.client.post(
            f"/interviews/{sid1}/start",
            json={},
        )
        self.assertEqual(no_csrf.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
