

import logging
from typing import Any, Dict, List, Optional
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from database import get_db

logger = logging.getLogger(__name__)


def _parse_task_duration(task: Dict[str, Any]) -> float:
    """Read estimated task duration from the existing description format."""
    description = task.get("description") or ""

    if "Duration:" in description:
        try:
            value = description.split("Duration:", 1)[1]
            value = value.split("hours", 1)[0].strip()
            return max(0.0, float(value))
        except (ValueError, IndexError):
            pass

    return 1.0


def _parse_scheduled_date(task: Dict[str, Any]) -> Optional[date]:
    """Parse a task's scheduled date safely."""
    scheduled_date = task.get("scheduled_date")

    if not scheduled_date:
        return None

    try:
        return date.fromisoformat(str(scheduled_date)[:10])
    except (ValueError, TypeError):
        return None


def _build_monthly_trends(
    tasks: List[Dict[str, Any]],
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Build month-to-date performance and compare it with the same
    elapsed period of the previous month.

    Task attribution is based on scheduled_date.
    Completed-task hours are estimates from task descriptions,
    not measured study time.
    """
    if today is None:
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()

    current_start = today.replace(day=1)

    previous_month_end = current_start - timedelta(days=1)
    previous_start = previous_month_end.replace(day=1)

    comparison_day = min(today.day, previous_month_end.day)

    current_end = today
    previous_end = previous_start.replace(day=comparison_day)

    def aggregate(start: date, end: date) -> Dict[str, Any]:
        total = 0
        completed = 0
        missed = 0
        planned_hours = 0.0
        completed_task_hours = 0.0
        subjects: Dict[str, Dict[str, Any]] = {}

        for task in tasks:
            scheduled = _parse_scheduled_date(task)

            if scheduled is None or not (start <= scheduled <= end):
                continue

            total += 1

            title = task.get("title") or "General Study"
            subject = (
                title.split(":", 1)[0].strip()
                if ":" in title
                else "General Study"
            )

            duration = _parse_task_duration(task)
            is_completed = bool(task.get("is_completed"))

            planned_hours += duration

            if subject not in subjects:
                subjects[subject] = {
                    "total_tasks": 0,
                    "completed_tasks": 0,
                    "planned_hours": 0.0,
                    "completed_task_hours": 0.0,
                }

            subjects[subject]["total_tasks"] += 1
            subjects[subject]["planned_hours"] += duration

            if is_completed:
                completed += 1
                completed_task_hours += duration

                subjects[subject]["completed_tasks"] += 1
                subjects[subject]["completed_task_hours"] += duration

            elif scheduled < today:
                missed += 1

        completion_rate = (
            round((completed / total) * 100, 1)
            if total else 0.0
        )

        subject_performance = []

        for name, data in subjects.items():
            subject_total = data["total_tasks"]
            subject_completed = data["completed_tasks"]

            subject_performance.append({
                "subject": name,
                "total_tasks": subject_total,
                "completed_tasks": subject_completed,
                "completion_rate": round(
                    (subject_completed / subject_total) * 100,
                    1,
                ) if subject_total else 0.0,
                "planned_hours": round(data["planned_hours"], 1),
                "completed_task_hours": round(
                    data["completed_task_hours"], 1
                ),
            })

        subject_performance.sort(
            key=lambda item: item["completion_rate"],
            reverse=True,
        )

        return {
            "total_tasks": total,
            "completed_tasks": completed,
            "pending_tasks": total - completed,
            "missed_tasks": missed,
            "completion_rate": completion_rate,
            "planned_hours": round(planned_hours, 1),
            "completed_task_hours": round(completed_task_hours, 1),
            "subject_performance": subject_performance,
        }

    current = aggregate(current_start, current_end)
    previous = aggregate(previous_start, previous_end)

    return {
        "current_month": {
            "label": current_start.strftime("%B %Y"),
            "period": {
                "start": current_start.isoformat(),
                "end": current_end.isoformat(),
            },
            **current,
        },
        "previous_month": {
            "label": previous_start.strftime("%B %Y"),
            "period": {
                "start": previous_start.isoformat(),
                "end": previous_end.isoformat(),
            },
            **previous,
        },
        "comparison": {
            "completion_rate_change": round(
                current["completion_rate"] - previous["completion_rate"],
                1,
            ),
            "completed_tasks_change": (
                current["completed_tasks"] - previous["completed_tasks"]
            ),
            "completed_task_hours_change": round(
                current["completed_task_hours"]
                - previous["completed_task_hours"],
                1,
            ),
        },
        "comparison_basis": "month_to_date_vs_same_days_previous_month",
    }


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
        "monthly_trends": None,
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
            .select("title, description, scheduled_date, is_completed")
            .eq("user_id", user_id)
            .execute()
        )


        today = date.today()
        tasks = task_result.data or []

        study_dates = set()
        parsed_tasks = []

        for task in tasks:
            scheduled_date = task.get("scheduled_date")

            if not scheduled_date:
                continue

            try:
                study_date = date.fromisoformat(
                    str(scheduled_date)[:10]
                )

                parsed_tasks.append((task, study_date))

                # Preserve existing streak logic:
                # only completed tasks count towards streak.
                if task.get("is_completed") and study_date <= today:
                    study_dates.add(study_date)

            except (ValueError, TypeError):
                logger.warning(
                    "Skipping invalid task scheduled_date: %s",
                    scheduled_date,
                )

        # Existing study streak calculation.
        last_study_date = (
            max(study_dates) if study_dates else None
        )

        studied_today = today in study_dates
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

        # Monthly performance aggregation.
        current_month_start = today.replace(day=1)
        previous_month_end = current_month_start - timedelta(days=1)
        previous_month_start = previous_month_end.replace(day=1)

        comparison_day = min(today.day, previous_month_end.day)
        previous_comparison_end = previous_month_start.replace(
            day=comparison_day
        )

        def calculate_month_stats(start_date, end_date):
            total_tasks = 0
            completed_tasks = 0
            missed_tasks = 0
            planned_hours = 0.0
            completed_task_hours = 0.0
            subjects = {}

            for task, scheduled in parsed_tasks:
                if not start_date <= scheduled <= end_date:
                    continue

                total_tasks += 1

                title = task.get("title") or "General Study"
                subject = (
                    title.split(":", 1)[0].strip()
                    if ":" in title
                    else "General Study"
                )

                description = task.get("description") or ""
                duration = 1.0

                if "Duration:" in description:
                    try:
                        duration_text = (
                            description.split("Duration:", 1)[1]
                            .split("hours", 1)[0]
                            .strip()
                        )
                        duration = max(0.0, float(duration_text))
                    except (ValueError, IndexError):
                        pass

                is_completed = bool(task.get("is_completed"))

                planned_hours += duration

                if subject not in subjects:
                    subjects[subject] = {
                        "total_tasks": 0,
                        "completed_tasks": 0,
                        "planned_hours": 0.0,
                        "completed_task_hours": 0.0,
                    }

                subject_data = subjects[subject]
                subject_data["total_tasks"] += 1
                subject_data["planned_hours"] += duration

                if is_completed:
                    completed_tasks += 1
                    completed_task_hours += duration

                    subject_data["completed_tasks"] += 1
                    subject_data["completed_task_hours"] += duration

                elif scheduled < today:
                    missed_tasks += 1

            completion_rate = (
                round(completed_tasks / total_tasks * 100, 1)
                if total_tasks else 0.0
            )

            subject_performance = []

            for subject, data in subjects.items():
                subject_total = data["total_tasks"]
                subject_completed = data["completed_tasks"]

                subject_performance.append({
                    "subject": subject,
                    "total_tasks": subject_total,
                    "completed_tasks": subject_completed,
                    "completion_rate": round(
                        subject_completed / subject_total * 100, 1
                    ) if subject_total else 0.0,
                    "planned_hours": round(data["planned_hours"], 1),
                    "completed_task_hours": round(
                        data["completed_task_hours"], 1
                    ),
                })

            subject_performance.sort(
                key=lambda item: item["completion_rate"],
                reverse=True,
            )

            return {
                "total_tasks": total_tasks,
                "completed_tasks": completed_tasks,
                "pending_tasks": total_tasks - completed_tasks,
                "missed_tasks": missed_tasks,
                "completion_rate": completion_rate,
                "planned_hours": round(planned_hours, 1),
                "completed_task_hours": round(
                    completed_task_hours, 1
                ),
                "subject_performance": subject_performance,
            }

        current_stats = calculate_month_stats(
            current_month_start,
            today,
        )

        previous_stats = calculate_month_stats(
            previous_month_start,
            previous_comparison_end,
        )

        context["monthly_trends"] = {
            "current_month": {
                "label": current_month_start.strftime("%B %Y"),
                **current_stats,
            },
            "previous_month": {
                "label": previous_month_start.strftime("%B %Y"),
                **previous_stats,
            },
            "comparison": {
                "completion_rate_change": round(
                    current_stats["completion_rate"]
                    - previous_stats["completion_rate"],
                    1,
                ),
                "completed_tasks_change": (
                    current_stats["completed_tasks"]
                    - previous_stats["completed_tasks"]
                ),
                "completed_task_hours_change": round(
                    current_stats["completed_task_hours"]
                    - previous_stats["completed_task_hours"],
                    1,
                ),
            },
            "comparison_basis": (
                "month_to_date_vs_same_days_previous_month"
            ),
        }

    except Exception:
        logger.exception(
            "Could not fetch student personalization context."
        )

    return context
