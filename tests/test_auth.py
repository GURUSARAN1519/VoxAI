import os
import re
import tempfile
import unittest
from backend import create_app
from backend.extensions import db
from backend.models.user import User
from backend.config import Config


class AuthTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = os.path.join(self.temp_dir.name, "test_auth.db")

        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path}"
            WTF_CSRF_ENABLED = True
            SECRET_KEY = "test-secret-key-for-auth-suite"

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
        self.assertIsNotNone(match, "CSRF token input missing from form")
        return match.group(1)

    def signup_user(self, full_name="Aarav Rao", email="aarav@example.com", password="Password123!", confirm=None, accept_terms="1"):
        token = self.extract_csrf(self.client.get("/signup"))
        payload = {
            "csrf_token": token,
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password if confirm is None else confirm,
        }
        if accept_terms is not None:
            payload["accept_terms"] = accept_terms
        return self.client.post("/signup", data=payload, follow_redirects=False)

    def login_user(self, email="aarav@example.com", password="Password123!", remember_me=None):
        token = self.extract_csrf(self.client.get("/login"))
        payload = {
            "csrf_token": token,
            "email": email,
            "password": password,
        }
        if remember_me:
            payload["remember_me"] = remember_me
        return self.client.post("/login", data=payload, follow_redirects=False)

    def test_01_successful_signup(self):
        res = self.signup_user()
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login", res.headers["Location"])
        with self.app.app_context():
            user = User.query.filter_by(email="aarav@example.com").first()
            self.assertIsNotNone(user)
            self.assertEqual(user.full_name, "Aarav Rao")
            self.assertNotEqual(user.password_hash, "Password123!")
            self.assertTrue(user.check_password("Password123!"))

    def test_02_duplicate_email_signup(self):
        self.signup_user(email="dup@example.com")
        res = self.signup_user(email="DUP@example.com")
        self.assertEqual(res.status_code, 409)
        self.assertIn("already exists", res.get_data(as_text=True))

    def test_03_invalid_email_signup(self):
        res = self.signup_user(email="not-an-email")
        self.assertEqual(res.status_code, 400)
        self.assertIn("valid email", res.get_data(as_text=True))

    def test_04_password_mismatch_signup(self):
        res = self.signup_user(password="Password123!", confirm="DifferentPass123!")
        self.assertEqual(res.status_code, 400)
        self.assertIn("do not match", res.get_data(as_text=True))

    def test_05_successful_login(self):
        self.signup_user(email="login@example.com")
        res = self.login_user(email="login@example.com", password="Password123!", remember_me="1")
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/dashboard"))
        cookies = res.headers.getlist("Set-Cookie")
        self.assertTrue(any("HttpOnly" in c and "SameSite=Lax" in c for c in cookies))

    def test_06_incorrect_password_login(self):
        self.signup_user(email="wrongpw@example.com")
        res = self.login_user(email="wrongpw@example.com", password="WrongPassword!")
        self.assertEqual(res.status_code, 401)
        self.assertIn("Invalid email or password", res.get_data(as_text=True))

    def test_07_logout_and_10_session_behavior_after_logout(self):
        self.signup_user(email="logout@example.com")
        self.login_user(email="logout@example.com", password="Password123!")
        dash_before = self.client.get("/dashboard")
        self.assertEqual(dash_before.status_code, 200)
        csrf_token = self.extract_csrf(dash_before)

        logout_res = self.client.post("/logout", data={"csrf_token": csrf_token}, follow_redirects=False)
        self.assertEqual(logout_res.status_code, 302)
        self.assertTrue(logout_res.headers["Location"].endswith("/"))

        dash_after = self.client.get("/dashboard", follow_redirects=False)
        self.assertEqual(dash_after.status_code, 302)
        self.assertIn("/login", dash_after.headers["Location"])

    def test_08_accessing_protected_pages_without_login(self):
        protected = [
            "/dashboard",
            "/resume",
            "/interview/configure",
            "/interview/live",
            "/analytics",
            "/mentor",
            "/history",
            "/reports",
            "/settings",
        ]
        for path in protected:
            res = self.client.get(path, follow_redirects=False)
            self.assertEqual(res.status_code, 302, f"{path} did not redirect")
            self.assertIn("/login", res.headers["Location"])

    def test_09_accessing_dashboard_after_login_and_auth_redirects(self):
        self.signup_user(full_name="Priya Sharma", email="priya@example.com")
        self.login_user(email="priya@example.com", password="Password123!")

        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("Welcome back, Priya", dash.get_data(as_text=True))

        login_while_authed = self.client.get("/login", follow_redirects=False)
        self.assertEqual(login_while_authed.status_code, 302)
        self.assertTrue(login_while_authed.headers["Location"].endswith("/dashboard"))

        signup_while_authed = self.client.get("/signup", follow_redirects=False)
        self.assertEqual(signup_while_authed.status_code, 302)
        self.assertTrue(signup_while_authed.headers["Location"].endswith("/dashboard"))

    def test_11_csrf_validation(self):
        signup_res = self.client.post(
            "/signup",
            data={
                "full_name": "No Token",
                "email": "notoken@example.com",
                "password": "Password123!",
                "confirm_password": "Password123!",
                "accept_terms": "1",
            },
        )
        self.assertEqual(signup_res.status_code, 400)

        login_res = self.client.post(
            "/login",
            data={"email": "notoken@example.com", "password": "Password123!"},
        )
        self.assertEqual(login_res.status_code, 400)

        logout_res = self.client.post("/logout", data={})
        self.assertEqual(logout_res.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
