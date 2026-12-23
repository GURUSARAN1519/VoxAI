from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, text
from sqlalchemy.engine import Engine

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    module_name = type(dbapi_connection).__module__
    if module_name.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _ensure_sqlite_columns():
    if db.engine.dialect.name != "sqlite":
        return
    existing_cols = {
        row[1]
        for row in db.session.execute(text("PRAGMA table_info(interview_questions)")).fetchall()
    }
    column_migrations = {
        "difficulty": "VARCHAR(30)",
        "topic": "VARCHAR(150)",
        "expected_answer_points": "JSON",
        "follow_up_questions": "JSON",
    }
    added = False
    for col_name, col_type in column_migrations.items():
        if col_name not in existing_cols:
            db.session.execute(
                text(f"ALTER TABLE interview_questions ADD COLUMN {col_name} {col_type}")
            )
            added = True
    if added:
        db.session.commit()

    existing_ans_cols = {
        row[1]
        for row in db.session.execute(text("PRAGMA table_info(interview_answers)")).fetchall()
    }
    if "audio_metrics" not in existing_ans_cols:
        db.session.execute(text("ALTER TABLE interview_answers ADD COLUMN audio_metrics JSON"))
        db.session.commit()


def init_database(app):
    with app.app_context():
        db.create_all()
        _ensure_sqlite_columns()
