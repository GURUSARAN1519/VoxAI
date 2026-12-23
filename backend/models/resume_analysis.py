from datetime import datetime, timezone
from backend.extensions import db


class ResumeAnalysis(db.Model):
    __tablename__ = "resume_analyses"

    id = db.Column(db.Integer, primary_key=True)
    resume_id = db.Column(
        db.Integer,
        db.ForeignKey("resumes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    skills = db.Column(db.JSON, nullable=True)
    education_summary = db.Column(db.JSON, nullable=True)
    experience_summary = db.Column(db.JSON, nullable=True)
    project_summary = db.Column(db.JSON, nullable=True)
    strengths = db.Column(db.JSON, nullable=True)
    weaknesses = db.Column(db.JSON, nullable=True)
    skill_gaps = db.Column(db.JSON, nullable=True)
    improvement_suggestions = db.Column(db.JSON, nullable=True)
    overall_score = db.Column(db.Float, nullable=True)
    analysis_status = db.Column(db.String(40), nullable=False, default="pending")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    resume = db.relationship("Resume", back_populates="analyses")
    user = db.relationship("User", back_populates="resume_analyses")

    @property
    def technical_skills_list(self):
        if isinstance(self.skills, dict):
            return list(self.skills.get("technical") or [])
        if isinstance(self.skills, list):
            return list(self.skills)
        return []

    @property
    def soft_skills_list(self):
        if isinstance(self.skills, dict):
            return list(self.skills.get("soft") or [])
        return []

    @property
    def candidate_info_dict(self):
        if isinstance(self.education_summary, dict) and "candidate_info" in self.education_summary:
            return dict(self.education_summary.get("candidate_info") or {})
        return {}

    @property
    def education_list(self):
        if isinstance(self.education_summary, dict):
            if "education" in self.education_summary:
                return list(self.education_summary.get("education") or [])
            return [f"{k}: {v}" for k, v in self.education_summary.items() if v]
        if isinstance(self.education_summary, list):
            return list(self.education_summary)
        return []

    @property
    def certifications_list(self):
        if isinstance(self.education_summary, dict):
            return list(self.education_summary.get("certifications") or [])
        return []

    @property
    def target_role_used(self):
        if isinstance(self.education_summary, dict):
            return self.education_summary.get("target_role") or ""
        return ""

    @property
    def missing_skills_list(self):
        if isinstance(self.skill_gaps, dict):
            return list(self.skill_gaps.get("missing_skills") or [])
        if isinstance(self.skill_gaps, list):
            return list(self.skill_gaps)
        return []

    @property
    def role_compatibility_list(self):
        if isinstance(self.skill_gaps, dict):
            return list(self.skill_gaps.get("job_role_compatibility") or [])
        return []

    @property
    def recommended_topics_list(self):
        if isinstance(self.skill_gaps, dict):
            return list(self.skill_gaps.get("recommended_topics") or [])
        return []
