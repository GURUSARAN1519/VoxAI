from datetime import datetime, timezone
from backend.extensions import db


class UserProfile(db.Model):
    __tablename__ = "user_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    phone = db.Column(db.String(30), nullable=True)
    profile_picture = db.Column(db.String(255), nullable=True)
    education = db.Column(db.String(120), nullable=True)
    college = db.Column(db.String(180), nullable=True)
    degree = db.Column(db.String(120), nullable=True)
    graduation_year = db.Column(db.Integer, nullable=True)
    target_role = db.Column(db.String(120), nullable=True)
    experience_level = db.Column(db.String(60), nullable=True)
    bio = db.Column(db.Text, nullable=True)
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

    user = db.relationship("User", back_populates="profile")

    COMPLETION_FIELDS = (
        "phone",
        "education",
        "college",
        "degree",
        "graduation_year",
        "target_role",
        "experience_level",
        "bio",
    )

    @property
    def completion_percentage(self):
        filled = 0
        for field in self.COMPLETION_FIELDS:
            value = getattr(self, field, None)
            if value is not None and str(value).strip() != "":
                filled += 1
        return round((filled / len(self.COMPLETION_FIELDS)) * 100)

    @property
    def filled_fields_count(self):
        count = 0
        for field in self.COMPLETION_FIELDS:
            value = getattr(self, field, None)
            if value is not None and str(value).strip() != "":
                count += 1
        return count
