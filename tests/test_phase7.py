import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend import create_app
from backend.extensions import db
from backend.models import InterviewQuestion, InterviewSession, Resume, User
from backend.services.question_service import (
    QuestionGenerationConfigError,
    QuestionGenerationError,
    generate_interview_questions,
)
from backend.config import Config


def build_fake_questions(count, interview_type="Technical", difficulty="Medium", prefix="Question"):
    categories = (
        ["Technical", "HR", "Behavioral"]
        if interview_type == "Mixed"
        else [interview_type]
    )
    items = []
    for i in range(1, count + 1):
        cat = categories[(i - 1) % len(categories)]
        items.append(
            {
                "question_text": f"{prefix} {i}: Explain a core {cat} concept at {difficulty} level.",
                "question_type": cat,
                "difficulty": difficulty,
                "question_order": i,
                "topic": f"Topic {i}",
                "expected_answer_points": [f"Key point {i}A", f"Key point {i}B"],
                "follow_up_questions": [f"Follow-up for question {i}?"],
            }
        )
    return {"questions": items}


class Phase7QuestionGenerationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phase7.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phase7"
            GEMINI_API_KEY = "test-gemini-key-placeholder-override"
            GEMINI_MODEL = "gemini-2.5-flash"

        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.temp_dir.cleanup()

    def extract_csrf(self, response):
        html = response.get_data(as_text=True)
        match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
        self.assertIsNotNone(match, "CSRF token missing")
        return match.group(1)

    def create_and_login(self, full_name="Aarav Rao", email="aarav7@example.com"):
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

    def test_01_to_08_service_types_difficulty_personalization_and_count(self):
        captured_prompts = []

        def make_fake_client(payload_dict):
            def fake_generate_content(**kwargs):
                captured_prompts.append(kwargs["contents"])
                return SimpleNamespace(text=json.dumps(payload_dict))

            return SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))

        for itype in ("Technical", "HR", "Behavioral", "Mixed"):
            payload = build_fake_questions(5, interview_type=itype, difficulty="Hard")
            result = generate_interview_questions(
                job_role="Python Developer",
                experience_level="1–3 Years",
                interview_type=itype,
                difficulty="Hard",
                total_questions=5,
                resume_text="Built Campus Placement Tracker using Flask and SQLite.",
                job_description="Experience with REST APIs and SQL optimization required.",
                api_key="valid-test-key",
                model_name="gemini-2.5-flash",
                client=make_fake_client(payload),
            )
            self.assertEqual(len(result), 5)
            self.assertEqual([q["question_order"] for q in result], [1, 2, 3, 4, 5])
            if itype == "Mixed":
                self.assertEqual({q["question_type"] for q in result}, {"Technical", "HR", "Behavioral"})
            else:
                self.assertTrue(all(q["question_type"] == itype for q in result))
            self.assertTrue(all(q["difficulty"] == "Hard" for q in result))
            self.assertTrue(all(len(q["expected_answer_points"]) >= 1 for q in result))

        self.assertIn("Campus Placement Tracker", captured_prompts[0])
        self.assertIn("REST APIs and SQL optimization", captured_prompts[0])
        self.assertIn("Difficulty Level: Hard", captured_prompts[0])

    def test_09_to_12_persistence_ordering_regeneration_and_start_flow(self):
        user_id = self.create_and_login()
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Aarav_Resume.pdf",
                stored_filename="aarav7.pdf",
                file_path="instance/uploads/aarav7.pdf",
                file_type="application/pdf",
                file_size=25000,
                extracted_text="Projects: Campus Tracker Flask API, SQLite indexing.",
            )
            db.session.add(resume)
            db.session.flush()
            session_obj = InterviewSession(
                user_id=user_id,
                resume_id=resume.id,
                job_role="Python Developer",
                experience_level="Fresher",
                interview_type="Mixed",
                difficulty="Medium",
                duration=20,
                total_questions=5,
                job_description="Flask backend APIs",
                status="configured",
            )
            db.session.add(session_obj)
            db.session.commit()
            session_id = session_obj.id

        # Cannot enter live interview with session_id before questions exist
        blocked_live = self.client.get(f"/interview/live?session_id={session_id}", follow_redirects=False)
        self.assertEqual(blocked_live.status_code, 302)
        self.assertIn(f"/interviews/{session_id}/prepare", blocked_live.headers["Location"])

        prep_before = self.client.get(f"/interviews/{session_id}/prepare")
        self.assertIn("Generate Questions", prep_before.get_data(as_text=True))

        first_set = build_fake_questions(5, interview_type="Mixed", difficulty="Medium", prefix="FirstSet")["questions"]
        with patch("backend.routes.interviews.generate_interview_questions", return_value=first_set) as mock_gen:
            tok = self.extract_csrf(prep_before)
            gen_res = self.client.post(
                f"/interviews/{session_id}/generate-questions",
                data={"csrf_token": tok},
                follow_redirects=True,
            )
            self.assertEqual(gen_res.status_code, 200)
            self.assertEqual(mock_gen.call_count, 1)
            self.assertIn("Campus Tracker Flask API", mock_gen.call_args.kwargs["resume_text"])
            html = gen_res.get_data(as_text=True)
            self.assertIn("FirstSet 1:", html)
            self.assertIn("Regenerate Questions", html)
            # Candidate preview must NOT expose expected answers
            self.assertNotIn("Key point 1A", html)

            # Duplicate POST without regenerate=1 does not duplicate or overwrite
            tok2 = self.extract_csrf(gen_res)
            dup_res = self.client.post(
                f"/interviews/{session_id}/generate-questions",
                data={"csrf_token": tok2},
                follow_redirects=True,
            )
            self.assertEqual(mock_gen.call_count, 1)
            self.assertIn("Questions are already generated", dup_res.get_data(as_text=True))

        with self.app.app_context():
            saved_qs = (
                InterviewQuestion.query.filter_by(interview_session_id=session_id)
                .order_by(InterviewQuestion.question_order.asc())
                .all()
            )
            self.assertEqual(len(saved_qs), 5)
            self.assertEqual([q.question_order for q in saved_qs], [1, 2, 3, 4, 5])
            self.assertEqual(saved_qs[0].expected_answer_points, ["Key point 1A", "Key point 1B"])

        # Regenerate with regenerate=1 replaces questions cleanly
        second_set = build_fake_questions(5, interview_type="Mixed", difficulty="Medium", prefix="SecondSet")["questions"]
        with patch("backend.routes.interviews.generate_interview_questions", return_value=second_set):
            tok3 = self.extract_csrf(self.client.get(f"/interviews/{session_id}/prepare"))
            regen_res = self.client.post(
                f"/interviews/{session_id}/generate-questions",
                data={"csrf_token": tok3, "regenerate": "1"},
                follow_redirects=True,
            )
            self.assertIn("SecondSet 1:", regen_res.get_data(as_text=True))
            self.assertNotIn("FirstSet 1:", regen_res.get_data(as_text=True))

        # Now Start Interview opens Live Interview Room with generated questions
        live_res = self.client.get(f"/interview/live?session_id={session_id}")
        self.assertEqual(live_res.status_code, 200)
        live_html = live_res.get_data(as_text=True)
        self.assertIn("SecondSet 1:", live_html)
        self.assertIn("SecondSet 5:", live_html)
        self.assertNotIn("Key point 1A", live_html)

    def test_13_14_unauthorized_access_and_gemini_error_handling(self):
        with self.assertRaises(QuestionGenerationConfigError):
            generate_interview_questions(
                "Python Developer",
                "Fresher",
                "Technical",
                "Easy",
                5,
                api_key="",
            )

        with self.assertRaises(QuestionGenerationError):
            bad_client = SimpleNamespace(
                models=SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(text="not-json"))
            )
            generate_interview_questions(
                "Python Developer",
                "Fresher",
                "Technical",
                "Easy",
                5,
                api_key="fake",
                client=bad_client,
            )

        owner_id = self.create_and_login("Owner", "owner7@example.com")
        with self.app.app_context():
            s = InterviewSession(
                user_id=owner_id,
                job_role="DevOps Engineer",
                experience_level="1–3 Years",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=5,
                status="configured",
            )
            db.session.add(s)
            db.session.commit()
            sid = s.id

        # Simulate API failure on owner request -> no fake questions saved
        with patch(
            "backend.routes.interviews.generate_interview_questions",
            side_effect=QuestionGenerationError("Gemini rate limit reached."),
        ):
            tok = self.extract_csrf(self.client.get(f"/interviews/{sid}/prepare"))
            fail_res = self.client.post(
                f"/interviews/{sid}/generate-questions",
                data={"csrf_token": tok},
                follow_redirects=True,
            )
            self.assertEqual(fail_res.status_code, 200)
            self.assertIn("Gemini rate limit reached.", fail_res.get_data(as_text=True))

        with self.app.app_context():
            self.assertEqual(InterviewQuestion.query.filter_by(interview_session_id=sid).count(), 0)

        # Cross-user POST to generate-questions blocked with 403
        logout_tok = self.extract_csrf(self.client.get("/dashboard"))
        self.client.post("/logout", data={"csrf_token": logout_tok})
        self.create_and_login("Attacker", "attacker7@example.com")
        atk_tok = self.extract_csrf(self.client.get("/dashboard"))
        atk_res = self.client.post(
            f"/interviews/{sid}/generate-questions",
            data={"csrf_token": atk_tok},
        )
        self.assertEqual(atk_res.status_code, 403)


if __name__ == "__main__":
    unittest.main(verbosity=2)
