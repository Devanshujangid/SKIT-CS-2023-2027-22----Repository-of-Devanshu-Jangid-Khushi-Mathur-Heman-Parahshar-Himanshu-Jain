"""
Pydantic Schemas for Learning Resources Catalog and Admin Management.
"""

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, HttpUrl, field_validator


VALID_CATEGORIES = {"course", "video", "book", "documentation", "tool", "article"}
VALID_DIFFICULTIES = {"beginner", "intermediate", "advanced", "all_levels"}
VALID_PROGRESS_STATUSES = {"not_started", "in_progress", "completed", "bookmarked"}


class ResourceCreateRequest(BaseModel):
    """
    Schema for creating a new learning resource by an administrator.
    """
    title: str = Field(..., min_length=2, max_length=255, description="Resource title")
    description: Optional[str] = Field(None, max_length=2000, description="Detailed resource summary")
    url: str = Field(..., min_length=5, max_length=1000, description="Direct URL to resource")
    category: str = Field("course", description="Category: 'course', 'video', 'book', 'documentation', 'tool', 'article'")
    subject: Optional[str] = Field(None, max_length=150, description="Academic subject area (e.g. Operating Systems)")
    provider: Optional[str] = Field(None, max_length=150, description="Provider/Platform (e.g. Coursera, NPTEL, YouTube)")
    difficulty: Optional[str] = Field("intermediate", description="Difficulty level ('beginner', 'intermediate', 'advanced')")
    rating: Optional[float] = Field(None, ge=0.0, le=5.0, description="Quality rating on 5.0 scale")
    tags: List[str] = Field(default_factory=list, description="Searchable keyword tags")
    is_active: bool = Field(True, description="Whether resource is visible to students")

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category '{value}'. Allowed: {sorted(VALID_CATEGORIES)}")
        return cleaned

    @field_validator("difficulty")
    @classmethod
    def validate_difficulty(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return "intermediate"
        cleaned = value.strip().lower()
        if cleaned not in VALID_DIFFICULTIES:
            raise ValueError(f"Invalid difficulty '{value}'. Allowed: {sorted(VALID_DIFFICULTIES)}")
        return cleaned

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("URL must start with http:// or https://")
        return cleaned


class ResourceUpdateRequest(BaseModel):
    """
    Schema for updating an existing learning resource. All fields optional.
    """
    title: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    url: Optional[str] = Field(None, min_length=5, max_length=1000)
    category: Optional[str] = None
    subject: Optional[str] = Field(None, max_length=150)
    provider: Optional[str] = Field(None, max_length=150)
    difficulty: Optional[str] = None
    rating: Optional[float] = Field(None, ge=0.0, le=5.0)
    tags: Optional[List[str]] = None
    is_active: Optional[bool] = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category '{value}'. Allowed: {sorted(VALID_CATEGORIES)}")
        return cleaned

    @field_validator("difficulty")
    @classmethod
    def validate_difficulty(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in VALID_DIFFICULTIES:
            raise ValueError(f"Invalid difficulty '{value}'. Allowed: {sorted(VALID_DIFFICULTIES)}")
        return cleaned

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("URL must start with http:// or https://")
        return cleaned


class ResourceResponse(BaseModel):
    """
    Structured learning resource output schema.
    """
    id: str
    title: str
    description: Optional[str] = None
    url: str
    category: str
    subject: Optional[str] = None
    provider: Optional[str] = None
    difficulty: Optional[str] = "intermediate"
    rating: Optional[float] = None
    tags: List[str] = Field(default_factory=list)
    is_active: bool = True
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ResourceListResponse(BaseModel):
    """
    Paginated list of learning resources.
    """
    success: bool = True
    total: int
    count: int
    resources: List[ResourceResponse]


class ResourceProgressUpdateRequest(BaseModel):
    """
    Payload for logging or updating student progress on a learning resource.
    """
    status: Optional[str] = Field(
        None,
        description="Progress status: 'not_started', 'in_progress', 'completed', or 'bookmarked'",
    )
    progress_percentage: Optional[float] = Field(
        None,
        ge=0.0,
        le=100.0,
        description="Completion percentage (0.0 to 100.0)",
    )
    time_spent_minutes: Optional[float] = Field(
        None,
        ge=0.0,
        le=100000.0,
        description="Cumulative minutes spent on this resource",
    )
    increment_minutes: Optional[float] = Field(
        None,
        ge=0.0,
        le=1440.0,
        description="Additional study minutes to add to existing time_spent_minutes",
    )
    is_bookmarked: Optional[bool] = Field(
        None,
        description="Whether the student bookmarked this resource",
    )
    notes: Optional[str] = Field(
        None,
        max_length=2000,
        description="Personal study notes for this resource",
    )
    resource_title: Optional[str] = Field(
        None,
        max_length=255,
        description="Optional resource title for external/recommended resources",
    )
    resource_url: Optional[str] = Field(
        None,
        max_length=1000,
        description="Optional resource URL for external/recommended resources",
    )
    subject: Optional[str] = Field(
        None,
        max_length=150,
        description="Optional subject area",
    )

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if cleaned not in VALID_PROGRESS_STATUSES:
            raise ValueError(
                f"Invalid status '{value}'. Allowed: {sorted(VALID_PROGRESS_STATUSES)}"
            )
        return cleaned

    @field_validator("progress_percentage", "time_spent_minutes", "increment_minutes")
    @classmethod
    def round_numeric_metrics(cls, value: Optional[float]) -> Optional[float]:
        if value is not None:
            return round(float(value), 2)
        return None


class ResourceProgressItem(BaseModel):
    """
    Persisted student progress record for a learning resource.
    """
    id: Optional[str] = None
    user_id: str
    resource_id: str
    learning_resource_id: Optional[str] = None
    resource_title: Optional[str] = None
    resource_url: Optional[str] = None
    subject: Optional[str] = None
    status: str = "in_progress"
    progress_percentage: float = 0.0
    time_spent_minutes: float = 0.0
    is_bookmarked: bool = False
    notes: Optional[str] = None
    completed_at: Optional[str] = None
    last_accessed_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ResourceProgressSummary(BaseModel):
    """
    Aggregate learning progress telemetry for a student.
    """
    total_tracked: int = 0
    completed_count: int = 0
    in_progress_count: int = 0
    bookmarked_count: int = 0
    total_time_spent_minutes: float = 0.0
    average_progress_percentage: float = 0.0


class ResourceProgressResponse(BaseModel):
    """
    Response acknowledging creation or update of resource progress.
    """
    success: bool = True
    message: str = "Resource progress saved successfully"
    progress: ResourceProgressItem


class ResourceProgressListResponse(BaseModel):
    """
    Paginated list and summary of student resource progress records.
    """
    success: bool = True
    user_id: str
    total_count: int
    summary: ResourceProgressSummary
    progress: List[ResourceProgressItem]

