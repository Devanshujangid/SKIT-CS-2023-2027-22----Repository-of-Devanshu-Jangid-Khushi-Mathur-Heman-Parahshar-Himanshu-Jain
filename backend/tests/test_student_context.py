
from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from services import student_context


@pytest.fixture
def mock_db(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(student_context, "get_db", lambda: db)
    return db


def setup_context_queries(
    db,
    user_data,
    profile_data,
    task_data=None,
):
    query = db.table.return_value

    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query

    query.execute.side_effect = [
        MagicMock(data=user_data),
        MagicMock(data=profile_data),
        MagicMock(data=task_data or []),
    ]


def test_student_context_returns_profile_goals(mock_db):
    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": ["Complete DBMS", "Improve DSA"]}],
    )

    result = student_context.get_student_context("clerk-123")

    assert result["goals"] == ["Complete DBMS", "Improve DSA"]
    assert result["leaderboard_rank"] is None
    assert result["goal_status"] == "unknown"
    assert result["upcoming_exams"] is None
    assert result["study_streak"]["current_streak"] == 0


def test_missing_user_returns_safe_defaults(mock_db):
    setup_context_queries(mock_db, [], [])

    result = student_context.get_student_context("clerk-123")

    assert result == {
        "goals": [],
        "leaderboard_rank": None,
        "goal_status": "unknown",
        "upcoming_exams": None,
        "study_streak": None,
        "monthly_trends": None,
    }


def test_database_unavailable_returns_safe_defaults(monkeypatch):
    monkeypatch.setattr(student_context, "get_db", lambda: None)

    result = student_context.get_student_context("clerk-123")

    assert result["goals"] == []
    assert result["leaderboard_rank"] is None
    assert result["goal_status"] == "unknown"
    assert result["upcoming_exams"] is None
    assert result["study_streak"] is None


def test_empty_clerk_id_returns_safe_defaults():
    result = student_context.get_student_context("")

    assert result["goals"] == []
    assert result["leaderboard_rank"] is None
    assert result["goal_status"] == "unknown"
    assert result["upcoming_exams"] is None
    assert result["study_streak"] is None


def test_database_error_returns_safe_defaults(monkeypatch):
    db = MagicMock()
    db.table.side_effect = Exception("Database unavailable")

    monkeypatch.setattr(student_context, "get_db", lambda: db)

    result = student_context.get_student_context("clerk-123")

    assert result["goals"] == []
    assert result["leaderboard_rank"] is None
    assert result["goal_status"] == "unknown"
    assert result["upcoming_exams"] is None
    assert result["study_streak"] is None


def test_calculates_consecutive_study_streak(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": (today - timedelta(days=2)).isoformat(), "is_completed": True},
        {"scheduled_date": (today - timedelta(days=1)).isoformat(), "is_completed": True},
        {"scheduled_date": today.isoformat(), "is_completed": True},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"] == {
        "current_streak": 3,
        "studied_today": True,
        "last_study_date": today.isoformat(),
    }


def test_yesterday_streak_continues_if_not_studied_today(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": (today - timedelta(days=2)).isoformat(), "is_completed": True},
        {"scheduled_date": (today - timedelta(days=1)).isoformat(), "is_completed": True},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"]["current_streak"] == 2
    assert result["study_streak"]["studied_today"] is False


def test_old_streak_resets_to_zero(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": (today - timedelta(days=3)).isoformat()},
        {"scheduled_date": (today - timedelta(days=2)).isoformat()},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"]["current_streak"] == 0
    assert result["study_streak"]["studied_today"] is False


def test_future_tasks_are_ignored(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": today.isoformat(), "is_completed": True},
        {"scheduled_date": (today + timedelta(days=1)).isoformat(), "is_completed": True},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"]["current_streak"] == 1
    assert result["study_streak"]["last_study_date"] == today.isoformat()


def test_duplicate_study_dates_count_once(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": today.isoformat(), "is_completed": True},
        {"scheduled_date": today.isoformat(), "is_completed": True},
        {"scheduled_date": today.isoformat(), "is_completed": True},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"]["current_streak"] == 1


def test_invalid_and_missing_dates_are_ignored(mock_db):
    today = student_context.date.today()

    tasks = [
        {"scheduled_date": today.isoformat(), "is_completed": True},
        {"scheduled_date": "invalid-date", "is_completed": True},
        {"scheduled_date": None, "is_completed": True},
    ]

    setup_context_queries(
        mock_db,
        [{"id": "user-123"}],
        [{"goals": []}],
        tasks,
    )

    result = student_context.get_student_context("clerk-123")

    assert result["study_streak"]["current_streak"] == 1
    assert result["study_streak"]["studied_today"] is True
