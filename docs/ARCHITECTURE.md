# VoxAI — Architecture Overview

## Folder Structure

- **`app/`**: Core Flask application package.
  - `app/__init__.py`: Application factory (`create_app`), SQLAlchemy/Bcrypt/CSRF initialization, blueprint registration, and security headers.
  - `app/routes/`: HTTP endpoints (`main`, `auth`, `workspace`, `profile`, `resumes`, `interviews`).
  - `app/models/`: SQLAlchemy ORM models (`User`, `UserProfile`, `Resume`, `ResumeAnalysis`, `InterviewSession`, `InterviewQuestion`, `InterviewAnswer`, `AnswerEvaluation`).
  - `app/services/`: Modular AI and audio services (`resume_service`, `question_service`, `evaluation_service`, `fluency_service`, `career_service`, `audio_analysis_service`).
  - `app/templates/`: Jinja2 HTML templates (`components/`, `layouts/`, and page templates).
  - `app/static/`: CSS (`variables.css`, `base.css`, `components.css`, `pages.css`), JavaScript (`app.js`, `speech_service.js`, `interview_room.js`), and image assets.
  - `app/utils/`: Auth decorators, SMTP password reset email helper, and PyMuPDF PDF validation/extraction utilities.
- **`config/`**: Environment-backed `Config` (`settings.py`, `__init__.py`) and deployment manifests (`Procfile`, `render.yaml`).
- **`data/`**: Local persistent storage (`data/database/app.db` and `data/uploads/`).
- **`tests/`**: Automated `unittest` suite covering authentication, database models, resume analysis, interview flow, evaluation, analytics, career mentor, and deployment checks.
- **`docs/`**: Project documentation.
