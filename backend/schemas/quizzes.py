"""
Pydantic Schemas for Diagnostic Quiz Submission and Attempt History.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


VALID_QUIZ_DIFFICULTIES = {"beginner", "intermediate", "advanced", "exam_level"}


class QuizAnswerSubmissionItem(BaseModel):
    """
    Represents a student's answer to an individual diagnostic quiz question.
    """
    question_id: str = Field(..., min_length=1, max_length=100, description="Question identifier (e.g., 'q1')")
    question_text: Optional[str] = Field(None, max_length=2000)
    selected_option_index: int = Field(..., ge=0, le=3, description="Student selected index (0=A, 1=B, 2=C, 3=D)")
    correct_option_index: Optional[int] = Field(None, ge=0, le=3, description="Correct option index for server grading")
    is_correct: Optional[bool] = Field(None, description="Optional pre-evaluated correctness flag if index omitted")
    tested_concept: Optional[str] = Field(None, max_length=255, description="Sub-concept evaluated by this question")
    explanation: Optional[str] = Field(None, max_length=2000)

    @model_validator(mode="after")
    def evaluate_correctness(self) -> "QuizAnswerSubmissionItem":
        if self.correct_option_index is not None:
            self.is_correct = self.selected_option_index == self.correct_option_index
        elif self.is_correct is None:
            raise ValueError(
                "Each answer must provide either 'correct_option_index' or 'is_correct'."
            )
        return self


class QuizSubmitRequest(BaseModel):
    """
    Payload for POST /api/v1/quizzes/submit.
    Supports submitting detailed per-question `answers` (server-graded)
    or aggregate counts (`total_questions` + `correct_answers`).
    Also accepts `target_subject` / `target_topic` aliases matching QuizOutputSchema.
    """
    quiz_title: str = Field(..., min_length=2, max_length=255, description="Descriptive title of the quiz")
    subject: Optional[str] = Field(None, min_length=1, max_length=150, description="Target academic subject")
    target_subject: Optional[str] = Field(None, min_length=1, max_length=150, description="Alias for subject")
    topic: Optional[str] = Field(None, max_length=255, description="Specific topic covered")
    target_topic: Optional[str] = Field(None, max_length=255, description="Alias for topic")
    difficulty: str = Field("intermediate", description="Difficulty: beginner, intermediate, advanced, exam_level")
    pass_threshold_percentage: int = Field(70, ge=1, le=100, description="Passing score percentage (default 70)")
    time_taken_seconds: int = Field(0, ge=0, le=86400, description="Elapsed quiz duration in seconds")
    answers: List[QuizAnswerSubmissionItem] = Field(
        default_factory=list,
        description="Per-question student answers for deterministic grading",
    )
    total_questions: Optional[int] = Field(None, ge=1, le=200, description="Total questions (optional if answers given)")
    correct_answers: Optional[int] = Field(None, ge=0, le=200, description="Correct answers (optional if answers given)")
    weak_concepts: Optional[List[str]] = Field(default=None, description="Optional explicit weak concepts identified")

    @field_validator("quiz_title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("quiz_title must be at least 2 non-whitespace characters")
        return cleaned

    @field_validator("difficulty")
    @classmethod
    def validate_difficulty(cls, value: str) -> str:
        cleaned = (value or "intermediate").strip().lower()
        if cleaned not in VALID_QUIZ_DIFFICULTIES:
            raise ValueError(
                f"Invalid difficulty '{value}'. Allowed: {sorted(VALID_QUIZ_DIFFICULTIES)}"
            )
        return cleaned

    @model_validator(mode="after")
    def resolve_subject_and_counts(self) -> "QuizSubmitRequest":
        resolved_subject = (self.subject or self.target_subject or "").strip()
        if not resolved_subject:
            raise ValueError("Either 'subject' or 'target_subject' must be provided.")
        self.subject = resolved_subject

        if not self.topic and self.target_topic:
            self.topic = self.target_topic.strip() or None
        elif self.topic:
            self.topic = self.topic.strip() or None

        if self.answers:
            computed_total = len(self.answers)
            computed_correct = sum(1 for a in self.answers if bool(a.is_correct))
            self.total_questions = computed_total
            self.correct_answers = computed_correct
        else:
            if self.total_questions is None or self.correct_answers is None:
                raise ValueError(
                    "Provide either non-empty 'answers' or both 'total_questions' and 'correct_answers'."
                )
            if self.correct_answers > self.total_questions:
                raise ValueError("correct_answers cannot exceed total_questions.")

        return self


class QuizAttemptItem(BaseModel):
    """Persisted quiz attempt record."""
    id: Optional[str] = None
    user_id: str
    quiz_title: str
    subject: str
    topic: Optional[str] = None
    difficulty: str = "intermediate"
    total_questions: int
    correct_answers: int
    score_percentage: float
    pass_threshold_percentage: int = 70
    passed: bool
    time_taken_seconds: int = 0
    answers: List[Dict[str, Any]] = Field(default_factory=list)
    weak_concepts: List[str] = Field(default_factory=list)
    created_at: Optional[str] = None


class QuizSubmitResponse(BaseModel):
    """Response returned by POST /api/v1/quizzes/submit."""
    success: bool = True
    message: str
    attempt: QuizAttemptItem
    feedback: str


class QuizHistorySummary(BaseModel):
    """Aggregate quiz performance summary across a student's attempts."""
    total_attempts: int = 0
    passed_count: int = 0
    failed_count: int = 0
    pass_rate_percentage: float = 0.0
    average_score_percentage: float = 0.0
    best_score_percentage: float = 0.0
    total_questions_answered: int = 0
    subjects_attempted: List[str] = Field(default_factory=list)
    recent_weak_concepts: List[str] = Field(default_factory=list)


class QuizHistoryResponse(BaseModel):
    """Response returned by GET /api/v1/quizzes/history."""
    success: bool = True
    user_id: str
    total_count: int
    summary: QuizHistorySummary
    attempts: List[QuizAttemptItem]
