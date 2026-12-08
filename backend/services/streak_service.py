"""
Study Streak Calculation Service.

Provides:
1. Supabase `public.study_sessions` & `get_student_study_streak` RPC integration
   (`calculate_streak_from_sessions`, `get_student_study_streak`).
2. Deterministic daily study-log streak evaluation with same-day session
   aggregation and at-risk detection (`DailyStudyLog`, `StreakCalculationResult`,
   `calculate_study_streak`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional, Sequence, Set, Union
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Kolkata"


# ==============================================================================
# 1. Daily Study-Log Streak Models & Engine
# ==============================================================================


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
    Computes current and longest consecutive study streaks from daily logs.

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

    longest_streak = 1
    running_streak = 1
    for idx in range(1, len(qualifying_dates)):
        if (qualifying_dates[idx] - qualifying_dates[idx - 1]).days == 1:
            running_streak += 1
            if running_streak > longest_streak:
                longest_streak = running_streak
        else:
            running_streak = 1

    streak_active_today = today in qualifying_set
    yesterday = today - timedelta(days=1)

    if streak_active_today:
        cursor: Optional[date] = today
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


# ==============================================================================
# 2. Supabase `study_sessions` & RPC Streak Integration
# ==============================================================================


def _empty_streak_summary() -> Dict[str, Any]:
    return {
        "current_streak": 0,
        "streak_days": 0,
        "longest_streak": 0,
        "total_study_days": 0,
        "studied_today": False,
        "last_study_date": None,
        "total_sessions": 0,
        "total_study_minutes": 0.0,
    }


def _parse_session_date(value: Any, tz: ZoneInfo) -> Optional[date]:
    """Parses a date or ISO timestamp string into a local calendar `date`."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(tz).date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            try:
                return date.fromisoformat(raw)
            except ValueError:
                return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("UTC"))
            return dt.astimezone(tz).date()
        except ValueError:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                return None
    return None


def _is_valid_study_session(row: Dict[str, Any]) -> bool:
    """Returns True if a study_sessions row represents completed or logged study work."""
    if not isinstance(row, dict):
        return False
    if row.get("ended_at") is not None or row.get("completed_at") is not None:
        return True
    if bool(row.get("is_completed")):
        return True
    try:
        duration = float(row.get("duration_minutes") or 0)
        if duration > 0:
            return True
    except (TypeError, ValueError):
        pass
    return False


def calculate_streak_from_sessions(
    sessions: List[Dict[str, Any]],
    reference_date: Optional[date] = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> Dict[str, Any]:
    """
    Pure deterministic streak calculation over study_sessions rows.

    A streak stays active if the student studied today (`reference_date`) or
    yesterday (`reference_date - 1 day`), counting backwards day-by-day until a gap.
    """
    if not isinstance(sessions, list) or not sessions:
        return _empty_streak_summary()

    tz = ZoneInfo(tz_name)
    today = reference_date or datetime.now(tz).date()

    study_dates: Set[date] = set()
    total_sessions = 0
    total_minutes = 0.0

    for row in sessions:
        if not _is_valid_study_session(row):
            continue

        session_day = (
            _parse_session_date(row.get("ended_at"), tz)
            or _parse_session_date(row.get("completed_at"), tz)
            or _parse_session_date(row.get("session_date"), tz)
            or _parse_session_date(row.get("started_at"), tz)
            or _parse_session_date(row.get("created_at"), tz)
        )
        if session_day is None or session_day > today:
            continue

        study_dates.add(session_day)
        total_sessions += 1
        try:
            dur = float(row.get("duration_minutes") or 0)
            if dur > 0:
                total_minutes += dur
        except (TypeError, ValueError):
            pass

    if not study_dates:
        return _empty_streak_summary()

    sorted_asc = sorted(study_dates)
    last_study = sorted_asc[-1]
    studied_today = today in study_dates

    current_streak = 0
    if last_study >= today - timedelta(days=1):
        cursor = last_study
        while cursor in study_dates:
            current_streak += 1
            cursor -= timedelta(days=1)

    longest_streak = 0
    running = 0
    prev_day: Optional[date] = None
    for d in sorted_asc:
        if prev_day is not None and (d - prev_day).days == 1:
            running += 1
        else:
            running = 1
        if running > longest_streak:
            longest_streak = running
        prev_day = d

    return {
        "current_streak": current_streak,
        "streak_days": current_streak,
        "longest_streak": longest_streak,
        "total_study_days": len(study_dates),
        "studied_today": studied_today,
        "last_study_date": last_study.isoformat(),
        "total_sessions": total_sessions,
        "total_study_minutes": round(total_minutes, 1),
    }


def get_student_study_streak(
    db: Any,
    user_id: str,
    reference_date: Optional[date] = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> Dict[str, Any]:
    """
    Retrieves a student's study streak from Supabase via RPC `get_student_study_streak`,
    falling back cleanly to querying `public.study_sessions`.
    """
    if not db or not user_id:
        return _empty_streak_summary()

    if reference_date is None:
        try:
            rpc_res = db.rpc(
                "get_student_study_streak",
                {"p_user_id": str(user_id)},
            ).execute()
            rpc_data = getattr(rpc_res, "data", None)
            if isinstance(rpc_data, list) and rpc_data and isinstance(rpc_data[0], dict):
                rpc_data = rpc_data[0]
            if isinstance(rpc_data, dict) and "current_streak" in rpc_data:
                current = max(0, int(rpc_data.get("current_streak") or 0))
                return {
                    "current_streak": current,
                    "streak_days": current,
                    "longest_streak": max(current, int(rpc_data.get("longest_streak") or 0)),
                    "total_study_days": max(0, int(rpc_data.get("total_study_days") or 0)),
                    "studied_today": bool(rpc_data.get("studied_today", False)),
                    "last_study_date": rpc_data.get("last_study_date"),
                    "total_sessions": max(0, int(rpc_data.get("total_sessions") or 0)),
                    "total_study_minutes": round(float(rpc_data.get("total_study_minutes") or 0.0), 1),
                }
        except Exception as rpc_err:
            logger.debug("Study streak RPC unavailable, using table fallback: %s", rpc_err)

    try:
        res = (
            db.table("study_sessions")
            .select("id, session_date, started_at, ended_at, completed_at, is_completed, duration_minutes, created_at")
            .eq("user_id", str(user_id))
            .execute()
        )
        rows = getattr(res, "data", None)
        if not isinstance(rows, list):
            return _empty_streak_summary()
        return calculate_streak_from_sessions(
            sessions=rows,
            reference_date=reference_date,
            tz_name=tz_name,
        )
    except Exception as exc:
        logger.warning("Failed to compute study streak for user %s: %s", user_id, exc)
        return _empty_streak_summary()
