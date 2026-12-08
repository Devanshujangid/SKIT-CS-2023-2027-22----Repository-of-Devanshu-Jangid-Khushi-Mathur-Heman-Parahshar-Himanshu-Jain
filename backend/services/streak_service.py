"""
Deterministic Study Streak Calculation Service.

Computes current and longest consecutive study streaks from daily study
activity logs with same-day session aggregation, grace-window handling
for today, and streak-at-risk detection.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Union


@dataclass(frozen=True)
class DailyStudyLog:
    """Represents a single logged study session or daily summary."""

    activity_date: Union[date, datetime, str]
    studied_hours: float = 0.0
    completed_tasks: int = 0


@dataclass
class StreakCalculationResult:
    """Deterministic output of the study streak calculation engine."""

    current_streak: int
    longest_streak: int
    streak_active_today: bool
    at_risk: bool
    last_active_date: Optional[str] = None
    total_qualifying_days: int = 0
    qualifying_dates: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _parse_calendar_date(raw_value: Union[date, datetime, str]) -> date:
    """Normalizes date, datetime, or ISO-8601 string into a calendar date."""
    if isinstance(raw_value, datetime):
        return raw_value.date()
    if isinstance(raw_value, date):
        return raw_value
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            raise ValueError("Empty date string cannot be parsed")
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            return datetime.fromisoformat(cleaned).date()
        except ValueError:
            return date.fromisoformat(cleaned[:10])
    raise ValueError(f"Unsupported date type: {type(raw_value).__name__}")


def calculate_study_streak(
    activity_logs: Sequence[Union[DailyStudyLog, Dict[str, Any]]],
    reference_date: Optional[date] = None,
    min_daily_hours: float = 0.5,
    require_completed_task: bool = False,
) -> StreakCalculationResult:
    """
    Computes current and longest consecutive study streaks.

    Rules:
    1. Multiple logs on the same calendar date are summed before threshold checks.
    2. A day qualifies if summed `studied_hours >= min_daily_hours` (and
       `completed_tasks >= 1` when `require_completed_task` is True).
    3. `current_streak` counts backwards from `reference_date` if today
       qualifies, or from `reference_date - 1 day` (grace period before day end).
       If neither today nor yesterday qualifies, `current_streak` is 0.
    4. `at_risk` is True when `current_streak >= 1` and `reference_date` has
       not qualified yet.
    """
    if min_daily_hours < 0:
        raise ValueError("min_daily_hours must be non-negative")

    today = reference_date or datetime.now(timezone.utc).date()

    daily_totals: Dict[date, Dict[str, float]] = {}
    for entry in activity_logs:
        if isinstance(entry, DailyStudyLog):
            raw_date = entry.activity_date
            hours = entry.studied_hours
            tasks = entry.completed_tasks
        elif isinstance(entry, dict):
            raw_date = (
                entry.get("activity_date")
                or entry.get("date")
                or entry.get("completed_at")
            )
            if raw_date is None:
                continue
            hours = entry.get("studied_hours", entry.get("hours", 0.0))
            tasks = entry.get("completed_tasks", 0)
        else:
            continue

        day = _parse_calendar_date(raw_date)
        if day > today:
            # Ignore future-dated logs when calculating historical streaks.
            continue

        safe_hours = max(0.0, float(hours or 0.0))
        safe_tasks = max(0, int(tasks or 0))

        bucket = daily_totals.setdefault(day, {"hours": 0.0, "tasks": 0})
        bucket["hours"] += safe_hours
        bucket["tasks"] += safe_tasks

    qualifying_dates = sorted(
        day
        for day, totals in daily_totals.items()
        if totals["hours"] >= min_daily_hours
        and (not require_completed_task or totals["tasks"] >= 1)
    )

    if not qualifying_dates:
        return StreakCalculationResult(
            current_streak=0,
            longest_streak=0,
            streak_active_today=False,
            at_risk=False,
            last_active_date=None,
            total_qualifying_days=0,
            qualifying_dates=[],
        )

    qualifying_set = set(qualifying_dates)

    # Calculate longest consecutive streak across all qualifying dates
    longest_streak = 1
    running_streak = 1
    for idx in range(1, len(qualifying_dates)):
        if (qualifying_dates[idx] - qualifying_dates[idx - 1]).days == 1:
            running_streak += 1
            if running_streak > longest_streak:
                longest_streak = running_streak
        else:
            running_streak = 1

    # Calculate current active streak with 1-day grace window if today isn't logged yet
    streak_active_today = today in qualifying_set
    yesterday = today - timedelta(days=1)

    if streak_active_today:
        cursor = today
    elif yesterday in qualifying_set:
        cursor = yesterday
    else:
        cursor = None

    current_streak = 0
    while cursor is not None and cursor in qualifying_set:
        current_streak += 1
        cursor -= timedelta(days=1)

    at_risk = (not streak_active_today) and (current_streak > 0)

    return StreakCalculationResult(
        current_streak=current_streak,
        longest_streak=longest_streak,
        streak_active_today=streak_active_today,
        at_risk=at_risk,
        last_active_date=qualifying_dates[-1].isoformat(),
        total_qualifying_days=len(qualifying_dates),
        qualifying_dates=[d.isoformat() for d in qualifying_dates],
    )

