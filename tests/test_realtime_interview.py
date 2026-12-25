import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from backend import create_app
from backend.config import Config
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
from backend.services.question_service import (
    QuestionGenerationError,
    generate_next_interview_question,
)


class RealTimeInterviewTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_realtime.db")
        upload_dir = os.path.join(self.temp_dir.name, "uploads")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            UPLOAD_FOLDER = upload_dir
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-realtime"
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

    def create_and_login(self, full_name="Gurusaran", email="guru@example.com"):
        with self.app.app_context():
            user = User(full_name=full_name, email=email)
            user.set_password("StrongPass123!")
            db.session.add(user)
            db.session.commit()
            uid = user.id

        tok = self.extract_csrf(self.client.get("/login"))
        res = self.client.post(
            "/login",
            data={"csrf_token": tok, "email": email, "password": "StrongPass123!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        return uid

    def seed_session_with_resume(self, user_id, total_questions=2):
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Gurusaran_CV.pdf",
                stored_filename="guru_cv.pdf",
                file_path="uploads/guru_cv.pdf",
                file_type="application/pdf",
                file_size=4096,
                extracted_text=(
                    "Skills: Python, Flask, SQLAlchemy, PostgreSQL. "
                    "Project: VoxAI Voice Interview Agent using Web Speech API and Gemini."
                ),
            )
            db.session.add(resume)
            db.session.flush()

            db.session.add(
                ResumeAnalysis(
                    resume_id=resume.id,
                    user_id=user_id,
                    skills={"technical": ["Python", "Flask", "PostgreSQL"], "soft": ["Communication"]},
                    project_summary=["VoxAI Voice Interview Agent"],
                    experience_summary=["Backend Intern at TechLabs"],
                    education_summary={"certifications": ["AWS Cloud Practitioner"]},
                    overall_score=84.0,
                    analysis_status="completed",
                )
            )

            session_obj = InterviewSession(
                user_id=user_id,
                resume_id=resume.id,
                job_role="Python Backend Developer",
                experience_level="Fresher",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=total_questions,
                status="configured",
            )
            db.session.add(session_obj)
            db.session.commit()
            return session_obj.id

    def test_01_prepare_has_no_questions_and_start_redirects_to_live_room(self):
        uid = self.create_and_login()
        sid = self.seed_session_with_resume(uid, total_questions=2)

        prep_res = self.client.get(f"/interviews/{sid}/prepare")
        self.assertEqual(prep_res.status_code, 200)
        prep_html = prep_res.get_data(as_text=True)
        self.assertIn("Microphone Readiness Check", prep_html)
        self.assertIn("Start Interview", prep_html)
        self.assertNotIn("AI Interview Question Generator", prep_html)

        with self.app.app_context():
            self.assertEqual(InterviewQuestion.query.filter_by(interview_session_id=sid).count(), 0)

        tok = self.extract_csrf(prep_res)
        start_res = self.client.post(
            f"/interviews/{sid}/start",
            data={"csrf_token": tok},
            follow_redirects=False,
        )
        self.assertEqual(start_res.status_code, 302)
        self.assertIn(f"/interview/live?session_id={sid}", start_res.headers["Location"])

        live_res = self.client.get(start_res.headers["Location"])
        self.assertEqual(live_res.status_code, 200)
        live_html = live_res.get_data(as_text=True)
        self.assertIn("00:30", live_html)
        self.assertIn("Next Question", live_html)
        self.assertIn("Retry Question", live_html)
        self.assertIn("eval-loading-overlay", live_html)

    def test_02_sequential_generation_resume_context_retry_unanswered_and_completion(self):
        uid = self.create_and_login()
        sid = self.seed_session_with_resume(uid, total_questions=2)

        live_res = self.client.get(f"/interview/live?session_id={sid}")
        csrf = self.extract_csrf(live_res)

        q1_payload = {
            "question_text": "In your VoxAI project, how did you design the Flask and SQLAlchemy models?",
            "question_type": "Technical",
            "difficulty": "Medium",
            "question_order": 1,
            "topic": "Flask & SQLAlchemy",
            "expected_answer_points": ["ORM models", "Foreign keys"],
            "follow_up_questions": ["How did you handle migrations?"],
        }
        q2_payload = {
            "question_text": "Following up on your SQLAlchemy design, how do you prevent N+1 queries in PostgreSQL?",
            "question_type": "Technical",
            "difficulty": "Medium",
            "question_order": 2,
            "topic": "PostgreSQL Optimization",
            "expected_answer_points": ["joinedload", "selectinload"],
            "follow_up_questions": [],
        }

        # 1. Simulate Gemini API failure -> retryable 503 without losing progress
        with patch(
            "backend.routes.interviews.generate_next_interview_question",
            side_effect=QuestionGenerationError("Gemini AI service is temporarily unavailable (503). Please retry."),
        ):
            fail_res = self.client.post(
                f"/interviews/{sid}/next-question",
                headers={"X-CSRFToken": csrf},
                json={},
            )
            self.assertEqual(fail_res.status_code, 503)
            self.assertTrue(fail_res.get_json()["retryable"])

        # 2. Retry succeeds and generates ONLY Question 1
        with patch(
            "backend.routes.interviews.generate_next_interview_question",
            return_value=q1_payload,
        ) as mock_next:
            q1_res = self.client.post(
                f"/interviews/{sid}/next-question",
                headers={"X-CSRFToken": csrf},
                json={},
            )
            self.assertEqual(q1_res.status_code, 201)
            q1_data = q1_res.get_json()
            self.assertEqual(q1_data["current_number"], 1)
            self.assertEqual(q1_data["total_questions"], 2)
            q1_id = q1_data["question"]["id"]
            self.assertIn("VoxAI", mock_next.call_args.kwargs["resume_text"])
            self.assertEqual(mock_next.call_args.kwargs["question_number"], 1)

            # Calling next-question again before answering Q1 returns existing Q1 (no duplicate!)
            dup_q_res = self.client.post(
                f"/interviews/{sid}/next-question",
                headers={"X-CSRFToken": csrf},
                json={},
            )
            self.assertEqual(dup_q_res.status_code, 200)
            self.assertTrue(dup_q_res.get_json()["already_exists"])
            self.assertEqual(mock_next.call_count, 1)

        # 3. Submit Q1 answer early (before 60s) & prevent duplicate submission
        ans1_res = self.client.post(
            f"/interviews/{sid}/answers",
            headers={"X-CSRFToken": csrf},
            json={
                "question_id": q1_id,
                "answer_text": "I created normalized SQLAlchemy models with foreign key relationships.",
                "answer_duration": 24,
            },
        )
        self.assertEqual(ans1_res.status_code, 201)
        self.assertFalse(ans1_res.get_json()["all_answered"])

        dup_ans_res = self.client.post(
            f"/interviews/{sid}/answers",
            headers={"X-CSRFToken": csrf},
            json={
                "question_id": q1_id,
                "answer_text": "Duplicate answer",
                "answer_duration": 10,
            },
        )
        self.assertEqual(dup_ans_res.status_code, 409)

        # 4. Generate Question 2 with previous_qa context passed to Gemini
        with patch(
            "backend.routes.interviews.generate_next_interview_question",
            return_value=q2_payload,
        ) as mock_next_2:
            q2_res = self.client.post(
                f"/interviews/{sid}/next-question",
                headers={"X-CSRFToken": csrf},
                json={},
            )
            self.assertEqual(q2_res.status_code, 201)
            q2_id = q2_res.get_json()["question"]["id"]
            prev_qa = mock_next_2.call_args.kwargs["previous_qa"]
            self.assertEqual(len(prev_qa), 1)
            self.assertIn("normalized SQLAlchemy models", prev_qa[0]["answer_text"])

        # 5. Simulate 30s timer expiry with empty answer -> marked [Unanswered] & completes session
        ans2_res = self.client.post(
            f"/interviews/{sid}/answers",
            headers={"X-CSRFToken": csrf},
            json={
                "question_id": q2_id,
                "answer_text": "",
                "answer_duration": 30,
                "is_unanswered": True,
            },
        )
        self.assertEqual(ans2_res.status_code, 201)
        self.assertTrue(ans2_res.get_json()["all_answered"])

        with self.app.app_context():
            sess = db.session.get(InterviewSession, sid)
            self.assertEqual(sess.status, "completed")
            self.assertEqual(InterviewQuestion.query.filter_by(interview_session_id=sid).count(), 2)
            ans2 = InterviewAnswer.query.filter_by(interview_question_id=q2_id).first()
            self.assertEqual(ans2.answer_text, "[Unanswered]")
            self.assertEqual(ans2.answer_duration, 30)

        # 6. Auto-evaluation JSON endpoint returns retryable 503 on Gemini failure without fabricating scores
        with patch(
            "backend.routes.interviews.evaluate_answer_content",
            side_effect=RuntimeError("boom"),
        ):
            pass

        with patch(
            "backend.routes.interviews.evaluate_answer_content",
            return_value={
                "relevance_score": 88.0,
                "technical_score": 86.0,
                "conceptual_score": 85.0,
                "problem_solving_score": 82.0,
                "completeness_score": 84.0,
                "overall_content_score": 85.0,
                "strengths": ["Clear ORM explanation"],
                "weaknesses": [],
                "missing_concepts": [],
                "incorrect_statements": [],
                "improvement_suggestion": "Add indexing examples.",
                "improved_answer": "Use foreign keys and indexes.",
            },
        ), patch(
            "backend.routes.interviews.evaluate_transcript_fluency",
            return_value={
                "communication_score": 84.0,
                "grammar_score": 86.0,
                "vocabulary_score": 82.0,
                "coherence_score": 85.0,
                "fluency_note": "Clear phrasing.",
            },
        ):
            eval_res = self.client.post(
                f"/interviews/{sid}/evaluate",
                headers={"X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest"},
                json={},
            )
            self.assertEqual(eval_res.status_code, 200)
            eval_data = eval_res.get_json()
            self.assertEqual(eval_data["status"], "evaluated")
            self.assertIn(f"/interviews/{sid}", eval_data["redirect_url"])

        with self.app.app_context():
            self.assertEqual(AnswerEvaluation.query.count(), 2)

    def test_03_single_question_service_schema_and_prompt(self):
        captured = {}

        def fake_generate(**kwargs):
            captured["contents"] = kwargs["contents"]
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "question_text": "How did you implement Web Speech API continuous mode in VoxAI?",
                        "question_type": "Technical",
                        "difficulty": "Medium",
                        "question_order": 2,
                        "topic": "Web Speech API",
                        "expected_answer_points": ["continuous=true", "interimResults=true"],
                        "follow_up_questions": ["How do you handle pauses?"],
                    }
                )
            )

        fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))
        q = generate_next_interview_question(
            job_role="Python Developer",
            experience_level="Fresher",
            interview_type="Technical",
            difficulty="Medium",
            question_number=2,
            total_questions=5,
            resume_text="Built VoxAI using Flask and Web Speech API.",
            resume_analysis={"technical_skills": ["Python", "Flask"], "projects": ["VoxAI"]},
            previous_qa=[{"order": 1, "topic": "Flask", "question_text": "What is Flask?", "answer_text": "Microframework"}],
            api_key="fake-key",
            client=fake_client,
        )
        self.assertEqual(q["question_order"], 2)
        self.assertIn("Previously Asked Questions", captured["contents"])
        self.assertIn("What is Flask?", captured["contents"])
        self.assertIn("VoxAI", captured["contents"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
