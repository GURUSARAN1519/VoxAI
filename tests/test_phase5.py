import io
import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import pymupdf
from backend import create_app
from backend.extensions import db
from backend.models import Resume, ResumeAnalysis, User
from backend.services.resume_service import (
    ResumeAnalysisConfigError,
    ResumeAnalysisError,
    analyze_resume_text,
)
from backend.config import Config


def make_pdf_bytes(text_lines):
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in text_lines:
        page.insert_text((72, y), line, fontsize=11)
        y += 18
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


class Phase5ResumeAnalysisTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_phase5.db")
        self.instance_dir = os.path.join(self.temp_dir.name, "instance")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-phase5"
            GEMINI_API_KEY = "your-gemini-api-key-here"
            GEMINI_MODEL = "gemini-2.5-flash"

        self.app = create_app(TestConfig)
        self.app.instance_path = self.instance_dir
        os.makedirs(self.app.instance_path, exist_ok=True)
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

    def test_01_missing_api_key_raises_config_error_and_records_failed_status(self):
        with self.assertRaises(ResumeAnalysisConfigError):
            analyze_resume_text("Sample resume text with Python and Flask.", api_key="")

        user_id = self.create_and_login()
        pdf_data = make_pdf_bytes(
            [
                "Aarav Rao",
                "Education: B.Tech Computer Science",
                "Skills: Python, Flask, SQLite",
                "Projects: AI Voice Interview Agent",
            ]
        )
        token = self.extract_csrf(self.client.get("/resumes"))
        res = self.client.post(
            "/resumes/upload",
            data={
                "csrf_token": token,
                "target_role": "Python Backend Developer",
                "resume_file": (io.BytesIO(pdf_data), "Aarav_Resume.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Gemini API key is not configured", html)
        self.assertIn("Aarav Rao", html)

        with self.app.app_context():
            resume = Resume.query.filter_by(user_id=user_id).first()
            self.assertIsNotNone(resume)
            self.assertIn("Python, Flask, SQLite", resume.extracted_text)
            self.assertTrue(os.path.isfile(resume.file_path))
            analysis = ResumeAnalysis.query.filter_by(resume_id=resume.id).first()
            self.assertIsNotNone(analysis)
            self.assertEqual(analysis.analysis_status, "failed")

    def test_02_invalid_and_spoofed_pdf_uploads_rejected(self):
        self.create_and_login()
        token = self.extract_csrf(self.client.get("/resumes"))

        # Wrong extension
        res_txt = self.client.post(
            "/resumes/upload",
            data={
                "csrf_token": token,
                "resume_file": (io.BytesIO(b"hello world"), "notes.txt"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn("Only PDF (.pdf) resume files are supported", res_txt.get_data(as_text=True))

        # Spoofed PDF without %PDF- signature
        token2 = self.extract_csrf(self.client.get("/resumes"))
        res_fake = self.client.post(
            "/resumes/upload",
            data={
                "csrf_token": token2,
                "resume_file": (io.BytesIO(b"NOT A REAL PDF"), "fake.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn("not a valid PDF document", res_fake.get_data(as_text=True))

        # Empty image-only PDF with no readable text
        doc = pymupdf.open()
        doc.new_page()
        blank_pdf = doc.tobytes()
        doc.close()

        token3 = self.extract_csrf(self.client.get("/resumes"))
        res_blank = self.client.post(
            "/resumes/upload",
            data={
                "csrf_token": token3,
                "resume_file": (io.BytesIO(blank_pdf), "blank.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertIn("No readable text was found", res_blank.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(Resume.query.count(), 0)

    def test_03_gemini_service_schema_validation_and_bad_json_handling(self):
        fake_valid_payload = {
            "candidate_info": {"full_name": "Aarav Rao", "email": "aarav@example.com"},
            "education": ["B.Tech Computer Science"],
            "technical_skills": ["Python", "Flask", "SQLite"],
            "soft_skills": ["Communication"],
            "projects": ["Voice Agent"],
            "experience": ["Backend Intern at DevLabs"],
            "certifications": ["Python Foundations"],
            "strengths": ["Strong backend API structure"],
            "weaknesses": ["Missing test metrics"],
            "missing_skills": ["Pytest", "Docker"],
            "improvement_suggestions": ["Quantify API latency improvements"],
            "job_role_compatibility": [
                {"role": "Python Backend Developer", "fit_score": 86, "reason": "Strong Flask and SQL skills."}
            ],
            "recommended_interview_topics": ["Flask Blueprints", "SQL Indexing"],
            "overall_score": 86,
        }

        class FakeClient:
            def __init__(self, text):
                self._text = text
                self.models = SimpleNamespace(
                    generate_content=lambda **kwargs: SimpleNamespace(text=self._text)
                )

        result = analyze_resume_text(
            "Aarav Rao Python Flask SQLite",
            target_role="Python Backend Developer",
            api_key="fake-key",
            model_name="gemini-2.5-flash",
            client=FakeClient(json.dumps(fake_valid_payload)),
        )
        self.assertEqual(result["overall_score"], 86.0)
        self.assertEqual(result["technical_skills"], ["Python", "Flask", "SQLite"])

        with self.assertRaises(ResumeAnalysisError):
            analyze_resume_text(
                "Sample resume",
                api_key="fake-key",
                client=FakeClient("NOT VALID JSON"),
            )

    def test_04_full_upload_reanalyze_and_version_comparison(self):
        user_id = self.create_and_login()

        v1_payload = {
            "candidate_info": {"full_name": "Aarav Rao"},
            "education": ["B.Tech Computer Science"],
            "technical_skills": ["Python", "SQLite"],
            "soft_skills": ["Teamwork"],
            "projects": ["Student Portal"],
            "experience": [],
            "certifications": [],
            "strengths": ["Good Python basics"],
            "weaknesses": ["No REST API framework listed"],
            "missing_skills": ["Flask", "Pytest"],
            "improvement_suggestions": ["Add web framework project"],
            "job_role_compatibility": [
                {"role": "Python Backend Developer", "fit_score": 72, "reason": "Core Python only."}
            ],
            "recommended_interview_topics": ["Python OOP"],
            "overall_score": 72,
        }
        v2_payload = {
            "candidate_info": {"full_name": "Aarav Rao"},
            "education": ["B.Tech Computer Science"],
            "technical_skills": ["Python", "SQLite", "Flask", "Pytest"],
            "soft_skills": ["Teamwork"],
            "projects": ["AI Voice Interview Agent"],
            "experience": ["Backend Intern"],
            "certifications": ["Flask API Cert"],
            "strengths": ["Production-minded Flask architecture"],
            "weaknesses": ["Add Docker deployment details"],
            "missing_skills": ["Docker"],
            "improvement_suggestions": ["Include Docker Compose setup"],
            "job_role_compatibility": [
                {"role": "Python Backend Developer", "fit_score": 88, "reason": "Strong Flask + testing."}
            ],
            "recommended_interview_topics": ["Flask Security", "SQL Joins"],
            "overall_score": 88,
        }

        pdf_v1 = make_pdf_bytes(["Aarav Rao", "B.Tech CS", "Skills: Python, SQLite", "Project: Student Portal"])
        pdf_v2 = make_pdf_bytes(["Aarav Rao", "B.Tech CS", "Skills: Python, SQLite, Flask, Pytest", "Intern"])

        with patch("backend.routes.resumes.analyze_resume_text", return_value=v1_payload):
            token = self.extract_csrf(self.client.get("/resumes"))
            r1 = self.client.post(
                "/resumes/upload",
                data={
                    "csrf_token": token,
                    "target_role": "Python Backend Developer",
                    "resume_file": (io.BytesIO(pdf_v1), "Resume_v1.pdf"),
                },
                content_type="multipart/form-data",
                follow_redirects=True,
            )
            self.assertEqual(r1.status_code, 200)
            self.assertIn("72.0%", r1.get_data(as_text=True))

        with patch("backend.routes.resumes.analyze_resume_text", return_value=v2_payload):
            token = self.extract_csrf(self.client.get("/resumes"))
            r2 = self.client.post(
                "/resumes/upload",
                data={
                    "csrf_token": token,
                    "target_role": "Python Backend Developer",
                    "resume_file": (io.BytesIO(pdf_v2), "Resume_v2.pdf"),
                },
                content_type="multipart/form-data",
                follow_redirects=True,
            )
            self.assertEqual(r2.status_code, 200)
            html2 = r2.get_data(as_text=True)
            self.assertIn("88.0%", html2)
            self.assertIn("Pytest", html2)
            self.assertIn("Flask Security", html2)

        with self.app.app_context():
            resumes = Resume.query.filter_by(user_id=user_id).order_by(Resume.id.asc()).all()
            self.assertEqual(len(resumes), 2)
            id1, id2 = resumes[0].id, resumes[1].id

        compare_res = self.client.get(f"/resumes/compare?left={id1}&right={id2}")
        self.assertEqual(compare_res.status_code, 200)
        compare_html = compare_res.get_data(as_text=True)
        self.assertIn("+16.0%", compare_html)
        self.assertIn("Flask", compare_html)
        self.assertIn("Pytest", compare_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
