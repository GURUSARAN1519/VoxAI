import os
import re
import tempfile
import unittest
from backend import create_app
from backend.extensions import db
from backend.models import InterviewQuestion, InterviewSession, Resume, User
from backend.config import Config


class Phase6ConfigurationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phase6.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phase6"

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

    def create_and_login(self, full_name="Aarav Rao", email="aarav@example.com"):
        with self.app.app_context():
            user = User(full_name=full_name, email=email)
            user.set_password("Password123!")
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        token = self.extract_csrf(self.client.get("/login"))
        res = self.client.post(
            "/login",
            data={"csrf_token": token, "email": email, "password": "Password123!"},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        return user_id

    def test_01_03_04_valid_configuration_creates_session_and_redirects_to_prepare(self):
        user_id = self.create_and_login()
        with self.app.app_context():
            resume = Resume(
                user_id=user_id,
                original_filename="Aarav_Python_CV.pdf",
                stored_filename="aarav_cv_1.pdf",
                file_path="instance/uploads/aarav_cv_1.pdf",
                file_type="application/pdf",
                file_size=40960,
            )
            db.session.add(resume)
            db.session.commit()
            resume_id = resume.id

        cfg_page = self.client.get("/interview/configure")
        self.assertEqual(cfg_page.status_code, 200)
        cfg_html = cfg_page.get_data(as_text=True)
        self.assertIn("Python Developer", cfg_html)
        self.assertIn("0–1 Years", cfg_html)
        self.assertIn("Aarav_Python_CV.pdf", cfg_html)

        token = self.extract_csrf(cfg_page)
        post_res = self.client.post(
            "/interviews",
            data={
                "csrf_token": token,
                "job_role": "Full Stack Developer",
                "experience_level": "0–1 Years",
                "interview_type": "Mixed",
                "difficulty": "Hard",
                "duration": "30",
                "total_questions": "10",
                "resume_id": str(resume_id),
                "job_description": "Build Flask APIs and SQL schemas.",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_res.status_code, 302)
        self.assertIn("/prepare", post_res.headers["Location"])

        prep_res = self.client.get(post_res.headers["Location"])
        self.assertEqual(prep_res.status_code, 200)
        prep_html = prep_res.get_data(as_text=True)
        self.assertIn("Full Stack Developer", prep_html)
        self.assertIn("0–1 Years", prep_html)
        self.assertIn("Mixed", prep_html)
        self.assertIn("Hard", prep_html)
        self.assertIn("30m / 10 Qs", prep_html)
        self.assertIn("Aarav_Python_CV.pdf", prep_html)
        self.assertIn("Build Flask APIs and SQL schemas.", prep_html)
        self.assertIn("Edit Configuration", prep_html)
        self.assertIn("Start Interview", prep_html)

        with self.app.app_context():
            saved = InterviewSession.query.filter_by(user_id=user_id).first()
            self.assertIsNotNone(saved)
            self.assertEqual(saved.status, "configured")
            self.assertEqual(saved.duration, 30)
            self.assertEqual(saved.total_questions, 10)
            session_id = saved.id
            db.session.add(
                InterviewQuestion(
                    interview_session_id=session_id,
                    question_text="Explain RESTful resource design.",
                    question_type="Technical",
                    difficulty="Hard",
                    question_order=1,
                )
            )
            db.session.commit()

        live_res = self.client.get(f"/interview/live?session_id={session_id}")
        self.assertEqual(live_res.status_code, 200)
        live_html = live_res.get_data(as_text=True)
        self.assertIn("Full Stack Developer", live_html)
        self.assertIn("Question 1 / 1", live_html)
        self.assertIn("30:00", live_html)

    def test_02_invalid_configuration_rejected(self):
        self.create_and_login()
        token = self.extract_csrf(self.client.get("/interview/configure"))

        bad_duration = self.client.post(
            "/interviews",
            data={
                "csrf_token": token,
                "job_role": "Data Analyst",
                "experience_level": "Fresher",
                "interview_type": "Technical",
                "difficulty": "Medium",
                "duration": "999",
                "total_questions": "5",
            },
        )
        self.assertEqual(bad_duration.status_code, 400)
        self.assertIn("supported interview durations", bad_duration.get_data(as_text=True))

        bad_qcount = self.client.post(
            "/interviews",
            data={
                "csrf_token": self.extract_csrf(bad_duration),
                "job_role": "Data Analyst",
                "experience_level": "Invalid Level",
                "interview_type": "Technical",
                "difficulty": "Medium",
                "duration": "15",
                "total_questions": "5",
            },
        )
        self.assertEqual(bad_qcount.status_code, 400)
        self.assertIn("valid experience level", bad_qcount.get_data(as_text=True))

        with self.app.app_context():
            self.assertEqual(InterviewSession.query.count(), 0)

    def test_05_empty_resume_state_and_cross_user_resume_blocked(self):
        user_a_id = self.create_and_login("Owner A", "ownera@example.com")
        with self.app.app_context():
            resume_a = Resume(
                user_id=user_a_id,
                original_filename="Private_A.pdf",
                stored_filename="priv_a.pdf",
                file_path="instance/uploads/priv_a.pdf",
                file_type="application/pdf",
                file_size=10240,
            )
            db.session.add(resume_a)
            db.session.commit()
            resume_a_id = resume_a.id

        logout_tok = self.extract_csrf(self.client.get("/dashboard"))
        self.client.post("/logout", data={"csrf_token": logout_tok})
        self.create_and_login("User B", "userb@example.com")

        cfg_b = self.client.get("/interview/configure")
        cfg_b_html = cfg_b.get_data(as_text=True)
        self.assertIn("No resumes uploaded yet", cfg_b_html)
        self.assertNotIn("Private_A.pdf", cfg_b_html)

        tok_b = self.extract_csrf(cfg_b)
        hijack = self.client.post(
            "/interviews",
            data={
                "csrf_token": tok_b,
                "job_role": "DevOps Engineer",
                "experience_level": "1–3 Years",
                "interview_type": "Technical",
                "difficulty": "Medium",
                "duration": "20",
                "total_questions": "5",
                "resume_id": str(resume_a_id),
            },
        )
        self.assertEqual(hijack.status_code, 403)

    def test_06_edit_configuration_and_block_completed_edits(self):
        user_id = self.create_and_login()
        tok = self.extract_csrf(self.client.get("/interview/configure"))
        self.client.post(
            "/interviews",
            data={
                "csrf_token": tok,
                "job_role": "Java Developer",
                "experience_level": "Fresher",
                "interview_type": "Technical",
                "difficulty": "Easy",
                "duration": "15",
                "total_questions": "5",
                "job_description": "Initial JD",
            },
        )
        with self.app.app_context():
            session_id = InterviewSession.query.filter_by(user_id=user_id).first().id

        edit_page = self.client.get(f"/interviews/{session_id}/edit")
        self.assertEqual(edit_page.status_code, 200)
        self.assertIn("Java Developer", edit_page.get_data(as_text=True))

        edit_tok = self.extract_csrf(edit_page)
        upd_res = self.client.post(
            f"/interviews/{session_id}/edit",
            data={
                "csrf_token": edit_tok,
                "job_role": "Python Developer",
                "experience_level": "1–3 Years",
                "interview_type": "Behavioral",
                "difficulty": "Hard",
                "duration": "45",
                "total_questions": "15",
                "job_description": "Updated JD",
            },
            follow_redirects=True,
        )
        self.assertEqual(upd_res.status_code, 200)
        upd_html = upd_res.get_data(as_text=True)
        self.assertIn("Interview configuration updated", upd_html)
        self.assertIn("Python Developer", upd_html)
        self.assertIn("45m / 15 Qs", upd_html)

        with self.app.app_context():
            s = db.session.get(InterviewSession, session_id)
            s.status = "completed"
            db.session.commit()

        blocked_get = self.client.get(f"/interviews/{session_id}/edit", follow_redirects=False)
        self.assertEqual(blocked_get.status_code, 302)

        blocked_post = self.client.post(
            f"/interviews/{session_id}/edit",
            data={
                "csrf_token": self.extract_csrf(self.client.get(f"/interviews/{session_id}")),
                "job_role": "Should Not Change",
                "experience_level": "5+ Years",
                "interview_type": "HR",
                "difficulty": "Easy",
                "duration": "10",
                "total_questions": "5",
            },
        )
        self.assertEqual(blocked_post.status_code, 400)
        with self.app.app_context():
            s_after = db.session.get(InterviewSession, session_id)
            self.assertEqual(s_after.job_role, "Python Developer")

    def test_07_08_09_10_11_dashboard_history_search_filter_delete_and_authz(self):
        user_a_id = self.create_and_login("User A", "a6@example.com")
        tok = self.extract_csrf(self.client.get("/interview/configure"))
        self.client.post(
            "/interviews",
            data={
                "csrf_token": tok,
                "job_role": "Python Developer",
                "experience_level": "Fresher",
                "interview_type": "Technical",
                "difficulty": "Medium",
                "duration": "20",
                "total_questions": "5",
            },
        )
        tok2 = self.extract_csrf(self.client.get("/interview/configure"))
        self.client.post(
            "/interviews",
            data={
                "csrf_token": tok2,
                "job_role": "Data Analyst",
                "experience_level": "0–1 Years",
                "interview_type": "HR",
                "difficulty": "Easy",
                "duration": "10",
                "total_questions": "5",
            },
        )

        dash_html = self.client.get("/dashboard").get_data(as_text=True)
        self.assertIn("Configured Interviews", dash_html)
        self.assertIn("Python Developer", dash_html)
        self.assertIn("Data Analyst", dash_html)

        hist_search = self.client.get("/interviews?q=Python").get_data(as_text=True)
        self.assertIn("Python Developer", hist_search)
        self.assertNotIn("Data Analyst", hist_search)

        hist_filter = self.client.get("/history?type=HR").get_data(as_text=True)
        self.assertIn("Data Analyst", hist_filter)
        self.assertNotIn("Python Developer", hist_filter)

        with self.app.app_context():
            sessions = InterviewSession.query.filter_by(user_id=user_a_id).all()
            target_id = sessions[0].id

        # Another user cannot prepare, edit, live-view, or delete User A's session
        logout_tok = self.extract_csrf(self.client.get("/dashboard"))
        self.client.post("/logout", data={"csrf_token": logout_tok})
        self.create_and_login("User B", "b6@example.com")

        self.assertEqual(self.client.get(f"/interviews/{target_id}/prepare").status_code, 403)
        self.assertEqual(self.client.get(f"/interviews/{target_id}/edit").status_code, 403)
        self.assertEqual(self.client.get(f"/interview/live?session_id={target_id}").status_code, 403)
        b_tok = self.extract_csrf(self.client.get("/dashboard"))
        self.assertEqual(
            self.client.post(f"/interviews/{target_id}/delete", data={"csrf_token": b_tok}).status_code,
            403,
        )

        # Log back in as User A and delete session cleanly
        self.client.post("/logout", data={"csrf_token": b_tok})
        login_tok = self.extract_csrf(self.client.get("/login"))
        self.client.post(
            "/login",
            data={"csrf_token": login_tok, "email": "a6@example.com", "password": "Password123!"},
        )
        del_tok = self.extract_csrf(self.client.get("/interviews"))
        del_res = self.client.post(
            f"/interviews/{target_id}/delete",
            data={"csrf_token": del_tok},
            follow_redirects=False,
        )
        self.assertEqual(del_res.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(InterviewSession, target_id))


if __name__ == "__main__":
    unittest.main(verbosity=2)
