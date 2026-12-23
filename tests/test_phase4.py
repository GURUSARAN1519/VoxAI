import os
import re
import tempfile
import unittest
from sqlalchemy import text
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
    UserProfile,
)
from backend.config import Config


class Phase4DatabaseTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phase4.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phase4"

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
        self.assertIsNotNone(match, "CSRF token input missing")
        return match.group(1)

    def create_and_login_user(self, full_name, email, password="Password123!"):
        with self.app.app_context():
            user = User(full_name=full_name, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        token = self.extract_csrf(self.client.get("/login"))
        res = self.client.post(
            "/login",
            data={"csrf_token": token, "email": email, "password": password},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        return user_id

    def test_01_sqlite_foreign_keys_enabled_and_existing_user_login(self):
        with self.app.app_context():
            fk_status = db.session.execute(text("PRAGMA foreign_keys")).scalar()
            self.assertEqual(fk_status, 1)

        # Simulate a Phase 3 user created before UserProfile existed
        user_id = self.create_and_login_user("Gurusaran G", "legacy@example.com")
        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        html = dash.get_data(as_text=True)
        self.assertIn("Welcome back, Gurusaran", html)
        self.assertIn("0%", html)
        self.assertIn("No interview sessions yet", html)

        # Visiting /profile creates UserProfile cleanly for existing user
        prof_res = self.client.get("/profile")
        self.assertEqual(prof_res.status_code, 200)
        with self.app.app_context():
            prof = UserProfile.query.filter_by(user_id=user_id).first()
            self.assertIsNotNone(prof)

    def test_02_profile_creation_and_update(self):
        user_id = self.create_and_login_user("Aarav Rao", "aarav@example.com")
        csrf_token = self.extract_csrf(self.client.get("/profile"))
        post_res = self.client.post(
            "/profile",
            data={
                "csrf_token": csrf_token,
                "source": "profile",
                "full_name": "Aarav K Rao",
                "phone": "+91 9876543210",
                "education": "Undergraduate",
                "college": "NIT Trichy",
                "degree": "B.Tech CSE",
                "graduation_year": "2026",
                "target_role": "Python Backend Developer",
                "experience_level": "Fresher (0-1 yr)",
                "bio": "Building Flask APIs and SQL tools.",
            },
            follow_redirects=True,
        )
        self.assertEqual(post_res.status_code, 200)
        html = post_res.get_data(as_text=True)
        self.assertIn("Profile updated successfully", html)
        self.assertIn("100% Complete", html)

        with self.app.app_context():
            user = db.session.get(User, user_id)
            self.assertEqual(user.full_name, "Aarav K Rao")
            self.assertEqual(user.profile.college, "NIT Trichy")
            self.assertEqual(user.profile.graduation_year, 2026)
            self.assertEqual(user.profile.completion_percentage, 100)

    def test_03_resume_and_analysis_storage_and_retrieval(self):
        user_id = self.create_and_login_user("Riya Sen", "riya@example.com")
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Riya_Sen_Resume.pdf",
                stored_filename="riya_uuid_1.pdf",
                file_path="instance/uploads/riya_uuid_1.pdf",
                file_type="application/pdf",
                file_size=204800,
                extracted_text="Python, Flask, SQLite",
            )
            db.session.add(resume)
            db.session.flush()

            analysis = ResumeAnalysis(
                resume_id=resume.id,
                user_id=user_id,
                skills=["Python", "Flask", "SQLite"],
                education_summary={"degree": "B.Tech CS"},
                experience_summary=[],
                project_summary=["Voice Agent"],
                strengths=["Strong Python fundamentals"],
                weaknesses=["Limited Docker experience"],
                skill_gaps=["Pytest"],
                improvement_suggestions=["Add unit test metrics"],
                overall_score=84.5,
                analysis_status="completed",
            )
            db.session.add(analysis)
            db.session.commit()
            resume_id = resume.id

        list_res = self.client.get("/resumes")
        self.assertEqual(list_res.status_code, 200)
        self.assertIn("Riya_Sen_Resume.pdf", list_res.get_data(as_text=True))

        detail_res = self.client.get(f"/resumes/{resume_id}")
        self.assertEqual(detail_res.status_code, 200)
        detail_html = detail_res.get_data(as_text=True)
        self.assertIn("Python, Flask, SQLite", detail_html)
        self.assertIn("84.5%", detail_html)

    def test_04_interview_session_creation_and_dashboard_counts(self):
        user_id = self.create_and_login_user("Kabir Das", "kabir@example.com")
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Kabir_CV.pdf",
                stored_filename="kabir_uuid_1.pdf",
                file_path="instance/uploads/kabir_uuid_1.pdf",
                file_type="application/pdf",
                file_size=102400,
            )
            db.session.add(resume)
            db.session.commit()
            resume_id = resume.id

        csrf_token = self.extract_csrf(self.client.get("/interview/configure"))
        create_res = self.client.post(
            "/interviews",
            data={
                "csrf_token": csrf_token,
                "job_role": "Backend Python Engineer",
                "resume_id": str(resume_id),
                "experience_level": "Fresher",
                "interview_type": "Technical",
                "difficulty": "Medium",
                "duration": "20",
                "total_questions": "5",
                "job_description": "Flask APIs and SQL",
            },
            follow_redirects=True,
        )
        self.assertEqual(create_res.status_code, 200)
        create_html = create_res.get_data(as_text=True)
        self.assertIn("Backend Python Engineer", create_html)
        self.assertIn("Kabir_CV.pdf", create_html)

        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        dash_html = dash.get_data(as_text=True)
        self.assertIn("Backend Python Engineer", dash_html)
        self.assertIn("Kabir_CV.pdf", dash_html)
        self.assertIn("Sessions configured", dash_html)

    def test_05_06_questions_answers_and_evaluation_relationships(self):
        user_id = self.create_and_login_user("Meera Nair", "meera@example.com")
        with self.app.app_context():
            session_obj = InterviewSession(
                user_id=user_id,
                job_role="Python Developer",
                experience_level="Fresher (0-1 yr)",
                interview_type="Technical",
                difficulty="Medium",
                duration=20,
                total_questions=3,
                status="completed",
            )
            db.session.add(session_obj)
            db.session.flush()

            question = InterviewQuestion(
                interview_session_id=session_obj.id,
                question_text="Explain Flask Blueprints.",
                question_type="technical",
                question_order=1,
            )
            db.session.add(question)
            db.session.flush()

            answer = InterviewAnswer(
                interview_question_id=question.id,
                user_id=user_id,
                answer_text="Blueprints organize routes and templates into modular components.",
                answer_duration=45,
            )
            db.session.add(answer)
            db.session.flush()

            evaluation = AnswerEvaluation(
                interview_answer_id=answer.id,
                relevance_score=90.0,
                technical_score=88.0,
                conceptual_score=87.0,
                problem_solving_score=85.0,
                completeness_score=86.0,
                communication_score=89.0,
                grammar_score=92.0,
                overall_score=88.0,
                strengths=["Clear modular explanation"],
                weaknesses=["Could mention URL prefixes"],
                missing_concepts=["url_prefix"],
                improvement_suggestion="Mention blueprint registration and url_prefix.",
                improved_answer="Flask Blueprints group related routes and can mount under a url_prefix.",
            )
            db.session.add(evaluation)
            db.session.commit()
            session_id = session_obj.id

        detail = self.client.get(f"/interviews/{session_id}")
        self.assertEqual(detail.status_code, 200)
        html = detail.get_data(as_text=True)
        self.assertIn("Explain Flask Blueprints.", html)
        self.assertIn("Blueprints organize routes", html)
        self.assertIn("88.0%", html)

    def test_08_cross_user_authorization_blocked(self):
        # User A creates a resume and interview session
        user_a_id = self.create_and_login_user("User A", "usera@example.com")
        with self.app.app_context():
            resume_a = Resume(
                user_id=user_a_id,
                original_filename="Secret_A.pdf",
                stored_filename="secret_a.pdf",
                file_path="instance/uploads/secret_a.pdf",
                file_type="application/pdf",
                file_size=5000,
            )
            db.session.add(resume_a)
            db.session.flush()
            session_a = InterviewSession(
                user_id=user_a_id,
                resume_id=resume_a.id,
                job_role="User A Role",
                experience_level="Fresher (0-1 yr)",
                interview_type="HR",
                difficulty="Easy",
                duration=15,
                total_questions=3,
            )
            db.session.add(session_a)
            db.session.commit()
            resume_a_id = resume_a.id
            session_a_id = session_a.id

        # Log out User A and log in User B
        logout_token = self.extract_csrf(self.client.get("/dashboard"))
        self.client.post("/logout", data={"csrf_token": logout_token})
        self.create_and_login_user("User B", "userb@example.com")

        self.assertEqual(self.client.get(f"/resumes/{resume_a_id}").status_code, 403)
        self.assertEqual(self.client.get(f"/interviews/{session_a_id}").status_code, 403)

        b_token = self.extract_csrf(self.client.get("/dashboard"))
        self.assertEqual(
            self.client.post(f"/resumes/{resume_a_id}/delete", data={"csrf_token": b_token}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/interviews/{session_a_id}/delete", data={"csrf_token": b_token}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/interviews",
                data={
                    "csrf_token": b_token,
                    "job_role": "Hijack Attempt",
                    "resume_id": str(resume_a_id),
                    "experience_level": "Fresher",
                    "interview_type": "Technical",
                    "difficulty": "Medium",
                    "duration": "20",
                    "total_questions": "5",
                },
            ).status_code,
            403,
        )

    def test_09_deletion_and_cascade_rules(self):
        user_id = self.create_and_login_user("Cascade User", "cascade@example.com")
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Cascade.pdf",
                stored_filename="cascade_1.pdf",
                file_path="instance/uploads/cascade_1.pdf",
                file_type="application/pdf",
                file_size=12345,
            )
            db.session.add(resume)
            db.session.flush()

            analysis = ResumeAnalysis(
                resume_id=resume.id,
                user_id=user_id,
                skills=["Python"],
                analysis_status="completed",
            )
            session_obj = InterviewSession(
                user_id=user_id,
                resume_id=resume.id,
                job_role="Cascade Test Role",
                experience_level="Fresher (0-1 yr)",
                interview_type="Technical",
                difficulty="Hard",
                duration=30,
                total_questions=5,
            )
            db.session.add_all([analysis, session_obj])
            db.session.flush()

            q = InterviewQuestion(
                interview_session_id=session_obj.id,
                question_text="Q1?",
                question_order=1,
            )
            db.session.add(q)
            db.session.flush()

            a = InterviewAnswer(
                interview_question_id=q.id,
                user_id=user_id,
                answer_text="Answer 1",
            )
            db.session.add(a)
            db.session.flush()

            ev = AnswerEvaluation(interview_answer_id=a.id, overall_score=91.0)
            db.session.add(ev)
            db.session.commit()

            resume_id = resume.id
            session_id = session_obj.id

        token = self.extract_csrf(self.client.get("/resumes"))
        del_resume_res = self.client.post(
            f"/resumes/{resume_id}/delete",
            data={"csrf_token": token},
            follow_redirects=False,
        )
        self.assertEqual(del_resume_res.status_code, 302)

        with self.app.app_context():
            self.assertIsNone(db.session.get(Resume, resume_id))
            self.assertEqual(ResumeAnalysis.query.filter_by(resume_id=resume_id).count(), 0)
            surviving_session = db.session.get(InterviewSession, session_id)
            self.assertIsNotNone(surviving_session)
            self.assertIsNone(surviving_session.resume_id)

        token2 = self.extract_csrf(self.client.get("/interviews"))
        del_session_res = self.client.post(
            f"/interviews/{session_id}/delete",
            data={"csrf_token": token2},
            follow_redirects=False,
        )
        self.assertEqual(del_session_res.status_code, 302)

        with self.app.app_context():
            self.assertIsNone(db.session.get(InterviewSession, session_id))
            self.assertEqual(InterviewQuestion.query.count(), 0)
            self.assertEqual(InterviewAnswer.query.count(), 0)
            self.assertEqual(AnswerEvaluation.query.count(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
