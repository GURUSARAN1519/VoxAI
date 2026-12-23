import os
from flask import Flask, flash, g, render_template, session
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix
from backend.config import Config
from backend.extensions import bcrypt, csrf, db
from database.database import init_database


def create_app(config_class=Config):
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
    app = Flask(
        __name__,
        template_folder=os.path.join(project_root, "frontend", "templates"),
        static_folder=os.path.join(project_root, "frontend", "static"),
        instance_relative_config=True,
    )
    app.config.from_object(config_class)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    os.makedirs(os.path.join(project_root, "database"), exist_ok=True)
    upload_root = app.config.get("UPLOAD_FOLDER") or os.path.join(
        project_root, "uploads"
    )
    app.config["UPLOAD_FOLDER"] = upload_root
    os.makedirs(upload_root, exist_ok=True)

    db.init_app(app)
    bcrypt.init_app(app)
    csrf.init_app(app)

    from backend.models import (  # noqa: F401
        AnswerEvaluation,
        InterviewAnswer,
        InterviewQuestion,
        InterviewSession,
        Resume,
        ResumeAnalysis,
        User,
        UserProfile,
    )

    init_database(app)

    @app.before_request
    def load_logged_in_user():
        user_id = session.get("user_id")
        if user_id is None:
            g.current_user = None
            return
        user = db.session.get(User, user_id)
        if user is None:
            session.clear()
            g.current_user = None
            return
        g.current_user = user

    @app.context_processor
    def inject_current_user():
        return {"current_user": getattr(g, "current_user", None)}

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        flash("Your session expired or the security token was invalid. Please try again.", "error")
        return render_template("login.html", csrf_error=error.description), 400

    from backend.routes.main import main_bp
    from backend.routes.auth import auth_bp
    from backend.routes.profile import profile_bp
    from backend.routes.resumes import resumes_bp
    from backend.routes.interviews import interviews_bp
    from backend.routes.workspace import workspace_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(resumes_bp)
    app.register_blueprint(interviews_bp)
    app.register_blueprint(workspace_bp)

    return app
