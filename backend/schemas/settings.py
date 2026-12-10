"""
Pydantic Schemas for Settings API.

Validates updates to:
1. Daily study hours, pacing, and time availability constraints.
2. Academic goals, focus areas, target CGPA, and semester enrollments.
3. User password changes with strict enterprise security policies.
4. Notification preferences and AI diagnostic toggles.
"""

import re
from datetime import date
from typing import Any, Dict, List, Optional, Union
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator, model_validator


DEFAULT_NOTIFICATION_PREFERENCES: Dict[str, bool] = {
    "upcoming_exam_reminders": True,
    "task_deadline_alerts": True,
    "weak_topic_revision_nudges": True,
    "adaptive_schedule_updates": True,
}


class ExamDateEntrySchema(BaseModel):
    """Validates an upcoming exam schedule entry persisted on student_profiles."""
    subject: str = Field(..., min_length=1, max_length=150, description="Course or subject name")
    exam_date: str = Field(..., description="Exam date in ISO YYYY-MM-DD format")

    @field_validator("subject")
    @classmethod
    def clean_subject(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Exam subject cannot be empty")
        return cleaned

    @field_validator("exam_date")
    @classmethod
    def validate_exam_date_iso(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            parsed = date.fromisoformat(cleaned[:10])
        except ValueError as exc:
            raise ValueError(f"Invalid exam_date '{value}'. Expected YYYY-MM-DD format.") from exc
        return parsed.isoformat()


def normalize_exam_dates(raw_exam_dates: Any) -> List[Dict[str, str]]:
    """
    Normalizes exam_dates input (list of dicts or {subject: date} mapping)
    into a validated, chronologically sorted list of {subject, exam_date} dicts.
    """
    if raw_exam_dates is None:
        return []

    candidates: List[Dict[str, str]] = []
    if isinstance(raw_exam_dates, dict):
        for subject_key, dt_val in raw_exam_dates.items():
            subj = str(subject_key or "").strip()
            dt_str = str(dt_val or "").strip()
            if subj and dt_str:
                candidates.append({"subject": subj, "exam_date": dt_str})
    elif isinstance(raw_exam_dates, list):
        for item in raw_exam_dates:
            if isinstance(item, ExamDateEntrySchema):
                candidates.append({"subject": item.subject, "exam_date": item.exam_date})
            elif isinstance(item, dict):
                subj = str(item.get("subject") or "").strip()
                dt_str = str(item.get("exam_date") or item.get("date") or "").strip()
                if subj and dt_str:
                    candidates.append({"subject": subj, "exam_date": dt_str})

    normalized: List[Dict[str, str]] = []
    seen = set()
    for entry in candidates:
        validated = ExamDateEntrySchema(**entry)
        dedup_key = (validated.subject.lower(), validated.exam_date)
        if dedup_key not in seen:
            seen.add(dedup_key)
            normalized.append({"subject": validated.subject, "exam_date": validated.exam_date})

    normalized.sort(key=lambda x: (x["exam_date"], x["subject"].lower()))
    return normalized


def merge_notification_preferences(
    raw_prefs: Any,
    existing_prefs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Merges notification preference updates against existing stored preferences
    and canonical default flags.
    """
    merged: Dict[str, Any] = dict(DEFAULT_NOTIFICATION_PREFERENCES)
    if isinstance(existing_prefs, dict):
        for key, val in existing_prefs.items():
            if val is not None:
                merged[key] = val

    if isinstance(raw_prefs, BaseModel):
        raw_prefs = raw_prefs.model_dump(exclude_none=True)

    if isinstance(raw_prefs, dict):
        for key in DEFAULT_NOTIFICATION_PREFERENCES:
            if key in raw_prefs and raw_prefs[key] is not None:
                merged[key] = bool(raw_prefs[key])
        for opt_key in ("daily_digest", "missed_session_alerts", "email_notifications"):
            if opt_key in raw_prefs and raw_prefs[opt_key] is not None:
                merged[opt_key] = bool(raw_prefs[opt_key])
        if "lead_time_minutes" in raw_prefs and raw_prefs["lead_time_minutes"] is not None:
            merged["lead_time_minutes"] = int(raw_prefs["lead_time_minutes"])

    return merged


# Common weak or trivially guessed passwords to reject
COMMON_WEAK_PASSWORDS = {
    "password",
    "password123",
    "12345678",
    "123456789",
    "qwerty123",
    "admin123",
    "skit1234",
    "letmein123",
}


# ===========================================================================
# 1. Study Hours & Schedule Constraints Schema
# ===========================================================================

class StudyHoursUpdateSchema(BaseModel):
    """
    Validates daily study hours capacity, session pacing, and time window constraints.
    """
    study_hours_per_day: float = Field(
        ...,
        ge=0.5,
        le=16.0,
        description="Daily available study hours (must be between 0.5h and 16.0h)"
    )
    max_consecutive_hours: Optional[float] = Field(
        2.0,
        ge=0.5,
        le=6.0,
        description="Maximum continuous study duration before mandatory rest interval"
    )
    preferred_time_slots: Optional[List[str]] = Field(
        default_factory=lambda: ["Morning (06:00 - 09:00)", "Evening (18:00 - 21:00)"],
        description="Preferred time windows for study blocks (e.g., Morning, Afternoon, Evening, Night)"
    )
    session_pacing: Optional[str] = Field(
        "Deep Work (50m study / 10m break)",
        description="Session pacing style (e.g., Pomodoro, Deep Work, Standard Blocks)"
    )
    enforce_strict_ceiling: Optional[bool] = Field(
        True,
        description="Invariant: Prevents schedule total hours from overflowing daily limit"
    )
    forward_only_catchup: Optional[bool] = Field(
        True,
        description="Invariant: Catch-up tasks only allocated to current or future calendar days"
    )

    @field_validator("study_hours_per_day")
    @classmethod
    def round_hours(cls, value: float) -> float:
        return round(value, 2)

    @field_validator("preferred_time_slots", mode="before")
    @classmethod
    def normalize_time_slots(cls, value: Any) -> List[str]:
        if isinstance(value, str):
            return [s.strip() for s in value.split(",") if s.strip()]
        if isinstance(value, list):
            return [str(s).strip() for s in value if str(s).strip()]
        return []

    @model_validator(mode="after")
    def validate_consecutive_hours_not_exceeding_daily(self) -> "StudyHoursUpdateSchema":
        if self.max_consecutive_hours and self.max_consecutive_hours > self.study_hours_per_day:
            raise ValueError(
                f"max_consecutive_hours ({self.max_consecutive_hours}h) cannot exceed total study_hours_per_day ({self.study_hours_per_day}h)"
            )
        return self


# ===========================================================================
# 2. Academic Goals & Curricular Preferences Schema
# ===========================================================================

class AcademicGoalsUpdateSchema(BaseModel):
    """
    Validates updates to student academic objectives, target scores, CGPA, and subjects.
    """
    goals: List[str] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="List of academic and career objectives (1-10 goals)"
    )
    target_goal_summary: Optional[str] = Field(
        None,
        max_length=500,
        description="High-level target summary (e.g., 'Targeting 8.5+ CGPA and strong GATE CSE core foundation')"
    )
    primary_focus: Optional[str] = Field(
        None,
        max_length=120,
        description="Primary focus subject or core academic domain"
    )
    semester: Optional[int] = Field(
        None,
        ge=1,
        le=8,
        description="Current engineering semester (1 to 8)"
    )
    target_cgpa: Optional[float] = Field(
        None,
        ge=0.0,
        le=10.0,
        description="Target cumulative grade point average (0.0 to 10.0 scale)"
    )
    subjects: Optional[List[str]] = Field(
        default_factory=list,
        description="List of currently enrolled subjects"
    )
    goal_status: Optional[str] = Field(
        None,
        description="Goal progression status: 'ahead', 'on_track', 'behind', 'completed', 'paused'"
    )

    @field_validator("goals", mode="before")
    @classmethod
    def normalize_goals(cls, value: Any) -> List[str]:
        if isinstance(value, str):
            cleaned = [g.strip() for g in value.split(",") if g.strip()]
            if not cleaned:
                raise ValueError("At least one non-empty goal is required")
            return cleaned
        if isinstance(value, list):
            cleaned = [str(g).strip() for g in value if str(g).strip()]
            if not cleaned:
                raise ValueError("Goals list cannot be empty or contain only whitespace")
            return cleaned
        raise ValueError("Goals must be provided as a non-empty string or list of strings")

    @field_validator("subjects", mode="before")
    @classmethod
    def normalize_subjects(cls, value: Any) -> List[str]:
        if isinstance(value, list):
            return [str(s).strip() for s in value if str(s).strip()]
        if isinstance(value, str):
            return [s.strip() for s in value.split(",") if s.strip()]
        return []

    @field_validator("target_cgpa")
    @classmethod
    def validate_target_cgpa(cls, value: Optional[float]) -> Optional[float]:
        if value is not None:
            return round(value, 2)
        return value


# ===========================================================================
# 3. Password & Security Verification Schema
# ===========================================================================

class PasswordUpdateSchema(BaseModel):
    """
    Enforces enterprise-grade security rules for user password updates:
    - Minimum 8 characters, maximum 128 characters.
    - Requires at least 1 uppercase letter (A-Z).
    - Requires at least 1 lowercase letter (a-z).
    - Requires at least 1 numeric digit (0-9).
    - Requires at least 1 special character (!@#$%^&*()_+-=[]{}|;:,.<>?).
    - Rejects common weak passwords.
    - Prevents reusing the current password.
    - Requires exact confirmation match.
    """
    current_password: str = Field(
        ...,
        min_length=1,
        description="Current active password for identity verification"
    )
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="New secure password"
    )
    confirm_password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Confirmation of the new password"
    )

    @field_validator("new_password")
    @classmethod
    def validate_password_complexity(cls, password: str) -> str:
        # Check against common weak passwords
        if password.lower() in COMMON_WEAK_PASSWORDS:
            raise ValueError("The proposed password is too common or easily guessable. Please choose a stronger password.")

        # Length check
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if len(password) > 128:
            raise ValueError("Password cannot exceed 128 characters")

        # Uppercase letter check
        if not re.search(r"[A-Z]", password):
            raise ValueError("Password must contain at least one uppercase letter (A-Z)")

        # Lowercase letter check
        if not re.search(r"[a-z]", password):
            raise ValueError("Password must contain at least one lowercase letter (a-z)")

        # Digit check
        if not re.search(r"\d", password):
            raise ValueError("Password must contain at least one numeric digit (0-9)")

        # Special character check
        if not re.search(r"[!@#$%^&*()_+\-=\[\]{}|;:,.<>?/~`]", password):
            raise ValueError("Password must contain at least one special character (e.g. !@#$%^&*)")

        return password

    @model_validator(mode="after")
    def validate_password_confirmation_and_difference(self) -> "PasswordUpdateSchema":
        # Check matching confirmation
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirm password do not match")

        # Check difference from current password
        if self.current_password == self.new_password:
            raise ValueError("New password cannot be the same as your current password")

        return self


# ===========================================================================
# 4. Exam Dates & Assessment Schedule Schemas
# ===========================================================================

ExamType = Literal["midterm", "final", "quiz", "practical", "competitive"]


class ExamDateItemSchema(BaseModel):
    """
    Validates a single upcoming exam entry for a subject.
    """
    subject_name: str = Field(
        ...,
        min_length=2,
        max_length=120,
        description="Name of the subject or course for the exam",
    )
    exam_date: date = Field(
        ...,
        description="Scheduled calendar date of the exam (YYYY-MM-DD)",
    )
    exam_type: ExamType = Field(
        "final",
        description="Assessment category: midterm, final, quiz, practical, or competitive",
    )
    weightage_percentage: Optional[float] = Field(
        None,
        ge=0.0,
        le=100.0,
        description="Percentage weight of this exam in the overall course grade",
    )
    target_score: Optional[str] = Field(
        None,
        max_length=32,
        description="Target grade or percentage (e.g., 'A+', '90%')",
    )
    syllabus_topics: List[str] = Field(
        default_factory=list,
        description="Key syllabus topics covered in this exam",
    )
    reminder_days_before: int = Field(
        7,
        ge=0,
        le=30,
        description="Days prior to exam_date to begin countdown reminders",
    )

    @field_validator("subject_name")
    @classmethod
    def validate_subject_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("subject_name must contain at least 2 non-whitespace characters")
        return cleaned

    @field_validator("syllabus_topics", mode="before")
    @classmethod
    def normalize_syllabus_topics(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [t.strip() for t in value.split(",") if t.strip()]
        if isinstance(value, list):
            return [str(t).strip() for t in value if str(t).strip()]
        raise ValueError("syllabus_topics must be a list of strings or comma-separated string")


class ExamDatesUpdateSchema(BaseModel):
    """
    Validates a batch update of student exam dates and crunch-mode preferences.
    """
    exams: List[ExamDateItemSchema] = Field(
        ...,
        min_length=1,
        max_length=25,
        description="List of scheduled exams (1 to 25 entries)",
    )
    auto_prioritize_upcoming: bool = Field(
        True,
        description="Automatically boost study plan priority for subjects with imminent exams",
    )
    exam_crunch_mode_days: int = Field(
        14,
        ge=1,
        le=60,
        description="Number of days before an exam to activate intensive revision mode",
    )

    @model_validator(mode="after")
    def validate_no_duplicate_exams(self) -> "ExamDatesUpdateSchema":
        seen = set()
        for exam in self.exams:
            key = (exam.subject_name.lower(), exam.exam_date, exam.exam_type)
            if key in seen:
                raise ValueError(
                    f"Duplicate exam entry for '{exam.subject_name}' ({exam.exam_type}) on {exam.exam_date}"
                )
            seen.add(key)
        return self


# ===========================================================================
# 5. Notifications & Preferences Schemas
# ===========================================================================

_HH_MM_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _validate_hh_mm(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not _HH_MM_PATTERN.match(cleaned):
        raise ValueError(f"{field_name} must be in 24-hour HH:MM format (e.g. '22:30')")
    return cleaned


class NotificationPreferencesSchema(BaseModel):
    """
    Validates student notification channel preferences, alert triggers, and quiet hours.
    """
    upcoming_exam_reminders: bool = Field(
        True,
        description="Receive proactive alerts ahead of scheduled exam dates and revision milestones",
    )
    task_deadline_alerts: bool = Field(
        True,
        description="Get notified when daily study blocks or scheduled tasks are due soon",
    )
    weak_topic_revision_nudges: bool = Field(
        True,
        description="Receive targeted revision nudges whenever diagnostics flag a study deficit",
    )
    adaptive_schedule_updates: bool = Field(
        True,
        description="Stay informed when missed sessions are automatically re-balanced into future days",
    )
    daily_digest: bool = Field(True, description="Receive daily morning study agenda digest")
    missed_session_alerts: bool = Field(True, description="Immediate alerts when a scheduled session is missed")
    email_notifications: bool = Field(False, description="Send periodic progress updates via email")
    in_app_notifications: bool = Field(True, description="Display real-time alerts in the dashboard inbox")
    push_notifications: bool = Field(False, description="Deliver browser/device push notifications")
    exam_countdown_alerts: bool = Field(True, description="Notify as scheduled exam dates approach")
    streak_risk_alerts: bool = Field(True, description="Alert when daily study streak is at risk of breaking")
    leaderboard_rank_alerts: bool = Field(False, description="Notify on significant leaderboard rank changes")
    lead_time_minutes: int = Field(15, ge=0, le=120, description="Minutes before session start to trigger reminder")
    digest_time: str = Field("08:00", description="Preferred daily digest delivery time (24h HH:MM)")
    quiet_hours_start: Optional[str] = Field(None, description="Start of do-not-disturb window (24h HH:MM)")
    quiet_hours_end: Optional[str] = Field(None, description="End of do-not-disturb window (24h HH:MM)")

    @field_validator("digest_time")
    @classmethod
    def validate_digest_time(cls, value: str) -> str:
        validated = _validate_hh_mm(value, "digest_time")
        assert validated is not None
        return validated

    @field_validator("quiet_hours_start")
    @classmethod
    def validate_quiet_start(cls, value: Optional[str]) -> Optional[str]:
        return _validate_hh_mm(value, "quiet_hours_start")

    @field_validator("quiet_hours_end")
    @classmethod
    def validate_quiet_end(cls, value: Optional[str]) -> Optional[str]:
        return _validate_hh_mm(value, "quiet_hours_end")

    @model_validator(mode="after")
    def validate_quiet_hours_pair(self) -> "NotificationPreferencesSchema":
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("Both quiet_hours_start and quiet_hours_end must be provided together")
        if self.quiet_hours_start is not None and self.quiet_hours_start == self.quiet_hours_end:
            raise ValueError("quiet_hours_start and quiet_hours_end cannot be identical")
        return self


class NotificationSettingsSchema(NotificationPreferencesSchema):
    """
    Backward-compatible alias for student notification preferences and reminder intervals.
    """


class NotificationPreferencesUpdateSchema(BaseModel):
    """
    Partial update schema allowing students to toggle individual notification preferences.
    """
    daily_digest: Optional[bool] = None
    missed_session_alerts: Optional[bool] = None
    email_notifications: Optional[bool] = None
    in_app_notifications: Optional[bool] = None
    push_notifications: Optional[bool] = None
    exam_countdown_alerts: Optional[bool] = None
    streak_risk_alerts: Optional[bool] = None
    leaderboard_rank_alerts: Optional[bool] = None
    lead_time_minutes: Optional[int] = Field(None, ge=0, le=120)
    digest_time: Optional[str] = None
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None

    @field_validator("digest_time")
    @classmethod
    def validate_digest_time(cls, value: Optional[str]) -> Optional[str]:
        return _validate_hh_mm(value, "digest_time")

    @field_validator("quiet_hours_start")
    @classmethod
    def validate_quiet_start(cls, value: Optional[str]) -> Optional[str]:
        return _validate_hh_mm(value, "quiet_hours_start")

    @field_validator("quiet_hours_end")
    @classmethod
    def validate_quiet_end(cls, value: Optional[str]) -> Optional[str]:
        return _validate_hh_mm(value, "quiet_hours_end")

    @model_validator(mode="after")
    def validate_update_payload(self) -> "NotificationPreferencesUpdateSchema":
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("Both quiet_hours_start and quiet_hours_end must be provided together")
        if self.quiet_hours_start is not None and self.quiet_hours_start == self.quiet_hours_end:
            raise ValueError("quiet_hours_start and quiet_hours_end cannot be identical")
        if all(getattr(self, field_name) is None for field_name in self.__class__.model_fields):
            raise ValueError("At least one notification preference field must be provided")
        return self


# ===========================================================================
# 6. Unified Settings Update Request & Response Schemas
# ===========================================================================

class SettingsUpdateRequest(BaseModel):
    """
    Consolidated request model allowing partial or combined updates across all settings domains.
    """
    study_hours: Optional[StudyHoursUpdateSchema] = Field(
        None,
        description="Updated study capacity, time slots, and schedule limits"
    )
    academic_goals: Optional[AcademicGoalsUpdateSchema] = Field(
        None,
        description="Updated academic goals, focus subjects, and target CGPA"
    )
    security: Optional[PasswordUpdateSchema] = Field(
        None,
        description="Password change request with verification"
    )
    notifications: Optional[NotificationSettingsSchema] = Field(
        None,
        description="Updated notification and reminder preferences"
    )
    exam_dates: Optional[ExamDatesUpdateSchema] = Field(
        None,
        description="Updated upcoming exam dates and revision crunch settings"
    )

    @model_validator(mode="after")
    def validate_at_least_one_field_provided(self) -> "SettingsUpdateRequest":
        if (
            self.study_hours is None
            and self.academic_goals is None
            and self.security is None
            and self.notifications is None
            and self.exam_dates is None
        ):
            raise ValueError(
                "At least one settings category (study_hours, academic_goals, security, notifications, or exam_dates) must be provided for update"
            )
        return self


class SettingsResponseSchema(BaseModel):
    """
    Standardized API response for settings operations.
    """
    success: bool = True
    message: str = "Settings updated successfully"
    updated_fields: List[str] = Field(default_factory=list)
    data: Optional[Dict[str, Any]] = None
