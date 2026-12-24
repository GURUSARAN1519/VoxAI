import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend import create_app
from backend.extensions import db
from backend.models import (
    AnswerEvaluation,
    InterviewAnswer,
    InterviewQuestion,
    InterviewSession,
    Resume,
    ResumeAnalysis,
    User,
)
from backend.services.career_service import (
    CareerGuidanceConfigError,
    CareerGuidanceError,
    generate_career_guidance,
)
from backend.services.evaluation_service import (
    EvaluationConfigError,
    EvaluationError,
    evaluate_answer_content,
)
from backend.services.fluency_service import (
    FluencyEvaluationConfigError,
    evaluate_transcript_fluency,
)
from backend.config import Config


class Phases9To12TestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phases_9_12.db")
        upload_dir = os.path.join(self.temp_dir.name, "uploads")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            UPLOAD_FOLDER = upload_dir
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phases-9-12"
            GEMINI_API_KEY = "test-key"
            GEMINI_MODEL = "gemini-3.5-flash-lite"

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

    def create_and_login(self, full_name="Aarav Rao", email="aarav9@example.com"):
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

    def seed_completed_interview_with_answer(self, user_id):
        with self.app.app_context():
            s = InterviewSession(
                user_id=user_id,
                job_role="Python Backend Developer",
                experience_level="Fresher",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=1,
                status="completed",
            )
            db.session.add(s)
            db.session.flush()

            q = InterviewQuestion(
                interview_session_id=s.id,
                question_text="Explain how Flask Blueprints help organize an application.",
                question_type="Technical",
                difficulty="Medium",
                question_order=1,
                expected_answer_points=["Modular routes", "register_blueprint"],
            )
            db.session.add(q)
            db.session.flush()

            a = InterviewAnswer(
                interview_question_id=q.id,
                user_id=user_id,
                answer_text="Blueprints let us split routes into modular files and register them in create_app.",
                answer_duration=35,
            )
            db.session.add(a)
            db.session.commit()
            return s.id, a.id

    def test_01_phase9_evaluation_and_fluency_services(self):
        with self.assertRaises(EvaluationConfigError):
            evaluate_answer_content("Q?", "Ans", api_key="")
        with self.assertRaises(FluencyEvaluationConfigError):
            evaluate_transcript_fluency("Ans", api_key="")

        content_payload = {
            "relevance_score": 90,
            "technical_score": 88,
            "conceptual_score": 86,
            "problem_solving_score": 84,
            "completeness_score": 85,
            "overall_content_score": 87,
            "strengths": ["Clear modular explanation"],
            "weaknesses": ["Could mention url_prefix"],
            "missing_concepts": ["url_prefix"],
            "incorrect_statements": [],
            "improvement_suggestion": "Mention url_prefix when registering blueprints.",
            "improved_answer": "Flask Blueprints modularize routes and templates and mount via register_blueprint.",
        }
        fluency_payload = {
            "communication_score": 84,
            "grammar_score": 88,
            "vocabulary_score": 82,
            "coherence_score": 85,
            "fluency_note": "Clear and direct written phrasing.",
        }

        fake_eval_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kwargs: SimpleNamespace(text=json.dumps(content_payload))
            )
        )
        fake_fluency_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kwargs: SimpleNamespace(text=json.dumps(fluency_payload))
            )
        )

        c_res = evaluate_answer_content(
            "Explain Blueprints",
            "Blueprints split routes.",
            api_key="fake",
            client=fake_eval_client,
        )
        f_res = evaluate_transcript_fluency(
            "Blueprints split routes.",
            api_key="fake",
            client=fake_fluency_client,
        )
        self.assertEqual(c_res["technical_score"], 88.0)
        self.assertEqual(f_res["communication_score"], 84.0)

        from google.genai import errors as genai_errors

        def make_error_client(code, message="err"):
            def _raise(**kwargs):
                raise genai_errors.APIError(code, {"error": {"code": code, "message": message}})

            return SimpleNamespace(models=SimpleNamespace(generate_content=_raise))

        with self.assertRaises(EvaluationConfigError) as ctx_401:
            evaluate_answer_content("Q?", "Ans", api_key="fake", client=make_error_client(401))
        self.assertIn("authentication failed", str(ctx_401.exception).lower())

        with self.assertRaises(EvaluationError) as ctx_400:
            evaluate_answer_content("Q?", "Ans", api_key="fake", client=make_error_client(400))
        self.assertIn("400", str(ctx_400.exception))

        with self.assertRaises(EvaluationConfigError) as ctx_404:
            evaluate_answer_content("Q?", "Ans", api_key="fake", client=make_error_client(404))
        self.assertIn("404", str(ctx_404.exception))

        with self.assertRaises(EvaluationError) as ctx_429:
            evaluate_answer_content("Q?", "Ans", api_key="fake", client=make_error_client(429))
        self.assertIn("429", str(ctx_429.exception))

        with self.assertRaises(EvaluationError) as ctx_503:
            evaluate_answer_content("Q?", "Ans", api_key="fake", client=make_error_client(503))
        self.assertIn("503", str(ctx_503.exception))

        with self.assertRaises(EvaluationError):
            bad_client = SimpleNamespace(
                models=SimpleNamespace(generate_content=lambda **kwargs: SimpleNamespace(text="not-json"))
            )
            evaluate_answer_content("Q?", "A", api_key="fake", client=bad_client)

    def test_02_phase9_and_10_evaluate_route_analytics_and_reports(self):
        user_id = self.create_and_login()

        # Before any evaluations, /analytics shows honest empty state (no fake data)
        empty_analytics = self.client.get("/analytics")
        self.assertEqual(empty_analytics.status_code, 200)
        self.assertIn("No Evaluated Interviews Yet", empty_analytics.get_data(as_text=True))

        sid, ans_id = self.seed_completed_interview_with_answer(user_id)

        content_mock = {
            "relevance_score": 92.0,
            "technical_score": 88.0,
            "conceptual_score": 86.0,
            "problem_solving_score": 84.0,
            "completeness_score": 85.0,
            "overall_content_score": 88.0,
            "strengths": ["Clear blueprint explanation"],
            "weaknesses": ["Missing url_prefix example"],
            "missing_concepts": ["url_prefix"],
            "incorrect_statements": [],
            "improvement_suggestion": "Include a brief url_prefix example.",
            "improved_answer": "Blueprints organize Flask apps cleanly.",
        }
        fluency_mock = {
            "communication_score": 84.0,
            "grammar_score": 90.0,
            "vocabulary_score": 82.0,
            "coherence_score": 86.0,
            "fluency_note": "Well structured sentence.",
        }

        csrf = self.extract_csrf(self.client.get(f"/interviews/{sid}/complete"))
        with (
            patch("backend.routes.interviews.evaluate_answer_content", return_value=content_mock),
            patch("backend.routes.interviews.evaluate_transcript_fluency", return_value=fluency_mock),
        ):
            eval_res = self.client.post(
                f"/interviews/{sid}/evaluate",
                data={"csrf_token": csrf},
                follow_redirects=True,
            )
            self.assertEqual(eval_res.status_code, 200)
            html = eval_res.get_data(as_text=True)
            self.assertIn("87.0%", html)
            self.assertIn("Clear blueprint explanation", html)

        with self.app.app_context():
            ev = AnswerEvaluation.query.filter_by(interview_answer_id=ans_id).first()
            self.assertIsNotNone(ev)
            self.assertEqual(ev.overall_score, 87.0)

        # Phase 10 Analytics now shows real DB scores + Chart.js
        analytics_res = self.client.get("/analytics")
        self.assertEqual(analytics_res.status_code, 200)
        a_html = analytics_res.get_data(as_text=True)
        self.assertIn("chart.umd.min.js", a_html)
        self.assertIn("87.0%", a_html)
        self.assertIn("Clear blueprint explanation", a_html)

        # Phase 10 Reports shows real DB session + jsPDF
        reports_res = self.client.get(f"/reports?session_id={sid}")
        self.assertEqual(reports_res.status_code, 200)
        r_html = reports_res.get_data(as_text=True)
        self.assertIn("jspdf.umd.min.js", r_html)
        self.assertIn("Python Backend Developer", r_html)
        self.assertIn("87.0%", r_html)

    def test_03_phase11_career_mentor_service_and_route(self):
        with self.assertRaises(CareerGuidanceConfigError):
            generate_career_guidance("What next?", api_key="")

        user_id = self.create_and_login("Priya", "priya11@example.com")
        with self.app.app_context():
            r = Resume(
                user_id=user_id,
                original_filename="Priya.pdf",
                stored_filename="priya_11.pdf",
                file_path="instance/uploads/priya_11.pdf",
                file_type="application/pdf",
                file_size=2048,
            )
            db.session.add(r)
            db.session.flush()
            db.session.add(
                ResumeAnalysis(
                    resume_id=r.id,
                    user_id=user_id,
                    skills={"technical": ["Python", "Flask"], "soft": ["Teamwork"]},
                    skill_gaps={"missing_skills": ["Pytest"]},
                    overall_score=80.0,
                    analysis_status="completed",
                )
            )
            db.session.commit()

        mentor_payload = {
            "mentor_reply": "Focus on automated Pytest coverage and SQL indexing to strengthen your Flask backend profile.",
            "recommended_roles": [
                {"role": "Python Backend Developer", "fit_score": 89, "reason": "Strong Flask foundation."}
            ],
            "skill_gaps": ["Pytest", "Docker"],
            "learning_roadmap": [
                {"week": "Week 1", "title": "Pytest Fixtures", "focus": "Write route and service unit tests."}
            ],
            "interview_prep_topics": ["Flask Application Factory", "SQL Joins"],
        }

        csrf = self.extract_csrf(self.client.get("/mentor"))
        with patch("backend.routes.workspace.generate_career_guidance", return_value=mentor_payload):
            m_res = self.client.post(
                "/mentor",
                data={
                    "csrf_token": csrf,
                    "target_role": "Python Backend Developer",
                    "question": "How should I prepare for backend interviews?",
                },
            )
            self.assertEqual(m_res.status_code, 200)
            m_html = m_res.get_data(as_text=True)
            self.assertIn("automated Pytest coverage", m_html)
            self.assertIn("89% Fit", m_html)
            self.assertIn("Week 1", m_html)

        with patch(
            "backend.routes.workspace.generate_career_guidance",
            side_effect=CareerGuidanceError("Gemini rate limit reached."),
        ):
            err_res = self.client.post(
                "/mentor",
                data={
                    "csrf_token": self.extract_csrf(m_res),
                    "target_role": "Python Backend Developer",
                    "question": "Test error handling",
                },
            )
            self.assertIn("Gemini rate limit reached.", err_res.get_data(as_text=True))

    def test_04_phase12_deployment_files_and_health_check(self):
        self.assertTrue(os.path.isfile(os.path.join("server", "Procfile")))
        self.assertTrue(os.path.isfile(os.path.join("server", "render.yaml")))
        self.assertTrue(os.path.isdir(self.app.config["UPLOAD_FOLDER"]))

        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"status": "ok"})

        from backend.config.settings import build_engine_options, resolve_database_uri

        pg_uri_from_short = resolve_database_uri("postgres://user:pass@host:5432/voxai")
        self.assertEqual(pg_uri_from_short, "postgresql+psycopg2://user:pass@host:5432/voxai")
        self.assertEqual(
            resolve_database_uri("postgresql://user:pass@host:5432/voxai"),
            "postgresql+psycopg2://user:pass@host:5432/voxai",
        )
        self.assertEqual(
            resolve_database_uri("postgresql+psycopg2://user:pass@host:5432/voxai"),
            "postgresql+psycopg2://user:pass@host:5432/voxai",
        )
        self.assertTrue(build_engine_options(pg_uri_from_short).get("pool_pre_ping"))
        self.assertTrue(resolve_database_uri("").startswith("sqlite:///"))
        self.assertEqual(build_engine_options("sqlite:///local.db"), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
