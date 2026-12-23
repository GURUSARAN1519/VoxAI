from datetime import datetime, timezone
from backend.extensions import db


class InterviewSession(db.Model):
    __tablename__ = "interview_sessions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    resume_id = db.Column(
        db.Integer,
        db.ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_role = db.Column(db.String(150), nullable=False)
    experience_level = db.Column(db.String(60), nullable=False)
    interview_type = db.Column(db.String(40), nullable=False)
    difficulty = db.Column(db.String(30), nullable=False)
    duration = db.Column(db.Integer, nullable=False)
    total_questions = db.Column(db.Integer, nullable=False)
    job_description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(40), nullable=False, default="configured", index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User", back_populates="interview_sessions")
    resume = db.relationship("Resume", back_populates="interview_sessions")
    questions = db.relationship(
        "InterviewQuestion",
        back_populates="interview_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="InterviewQuestion.question_order.asc()",
    )


class InterviewQuestion(db.Model):
    __tablename__ = "interview_questions"
    __table_args__ = (
        db.UniqueConstraint(
            "interview_session_id",
            "question_order",
            name="uq_session_question_order",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    interview_session_id = db.Column(
        db.Integer,
        db.ForeignKey("interview_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(db.String(60), nullable=False, default="Technical")
    difficulty = db.Column(db.String(30), nullable=True)
    question_order = db.Column(db.Integer, nullable=False, default=1)
    topic = db.Column(db.String(150), nullable=True)
    expected_answer_points = db.Column(db.JSON, nullable=True)
    follow_up_questions = db.Column(db.JSON, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    interview_session = db.relationship("InterviewSession", back_populates="questions")
    answers = db.relationship(
        "InterviewAnswer",
        back_populates="question",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="InterviewAnswer.created_at.desc()",
    )


class InterviewAnswer(db.Model):
    __tablename__ = "interview_answers"

    id = db.Column(db.Integer, primary_key=True)
    interview_question_id = db.Column(
        db.Integer,
        db.ForeignKey("interview_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    answer_text = db.Column(db.Text, nullable=False)
    answer_duration = db.Column(db.Integer, nullable=True)
    audio_metrics = db.Column(db.JSON, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    question = db.relationship("InterviewQuestion", back_populates="answers")
    user = db.relationship("User", back_populates="interview_answers")
    evaluation = db.relationship(
        "AnswerEvaluation",
        back_populates="answer",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AnswerEvaluation(db.Model):
    __tablename__ = "answer_evaluations"

    id = db.Column(db.Integer, primary_key=True)
    interview_answer_id = db.Column(
        db.Integer,
        db.ForeignKey("interview_answers.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    relevance_score = db.Column(db.Float, nullable=True)
    technical_score = db.Column(db.Float, nullable=True)
    conceptual_score = db.Column(db.Float, nullable=True)
    problem_solving_score = db.Column(db.Float, nullable=True)
    completeness_score = db.Column(db.Float, nullable=True)
    communication_score = db.Column(db.Float, nullable=True)
    grammar_score = db.Column(db.Float, nullable=True)
    overall_score = db.Column(db.Float, nullable=True)
    strengths = db.Column(db.JSON, nullable=True)
    weaknesses = db.Column(db.JSON, nullable=True)
    missing_concepts = db.Column(db.JSON, nullable=True)
    improvement_suggestion = db.Column(db.Text, nullable=True)
    improved_answer = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    answer = db.relationship("InterviewAnswer", back_populates="evaluation")
