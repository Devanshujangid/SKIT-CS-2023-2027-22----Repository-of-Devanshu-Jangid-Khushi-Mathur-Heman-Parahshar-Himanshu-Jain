

import logging
from datetime import date, timedelta
from typing import Any, Dict

from database import get_db

logger = logging.getLogger(__name__)


def get_student_context(clerk_id: str) -> Dict[str, Any]:
    """
    Fetch verified student context for AI personalization.

    Study streak is calculated using completed tasks and their
    scheduled dates. Actual completion timestamps are not available.

    Missing leaderboard, goal-evaluation, and exam data is
    explicitly represented as unavailable.
    """
    context = {
        "goals": [],
        "leaderboard_rank": None,
        "goal_status": "unknown",
        "upcoming_exams": None,
        "study_streak": None,
    }

    if not clerk_id:
        return context

    try:
        db = get_db()

        if db is None:
            logger.warning(
                "Student context unavailable: database not configured."
            )
            return context

        user_result = (
            db.table("users")
            .select("id")
            .eq("clerk_id", clerk_id)
            .limit(1)
            .execute()
        )

        if not user_result.data:
            return context

        user_id = user_result.data[0]["id"]

        # Fetch student goals.
        profile_result = (
            db.table("student_profiles")
            .select("goals")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )

        if profile_result.data:
            goals = profile_result.data[0].get("goals") or []
            context["goals"] = (
                goals if isinstance(goals, list) else []
            )

        # Fetch completed study tasks.
        task_result = (
            db.table("tasks")
            .select("scheduled_date, is_completed")
            .eq("user_id", user_id)
            .eq("is_completed", True)
            .execute()
        )

        today = date.today()
        study_dates = set()

        for task in task_result.data or []:
            scheduled_date = task.get("scheduled_date")

            if not scheduled_date:
                continue

            try:
                study_date = date.fromisoformat(
                    str(scheduled_date)[:10]
                )

                # Ignore future scheduled dates.
                if study_date <= today:
                    study_dates.add(study_date)

            except (ValueError, TypeError):
                logger.warning(
                    "Skipping invalid task scheduled_date: %s",
                    scheduled_date,
                )

        last_study_date = (
            max(study_dates) if study_dates else None
        )

        studied_today = today in study_dates

        # A streak remains active if the latest study date
        # is today or yesterday.
        current_streak = 0

        if last_study_date and last_study_date >= today - timedelta(days=1):
            streak_date = last_study_date

            while streak_date in study_dates:
                current_streak += 1
                streak_date -= timedelta(days=1)

        context["study_streak"] = {
            "current_streak": current_streak,
            "studied_today": studied_today,
            "last_study_date": (
                last_study_date.isoformat()
                if last_study_date
                else None
            ),
        }

    except Exception:
        logger.exception(
            "Could not fetch student personalization context."
        )

    return context
