"""
Study Streak Calculation Service.

Calculates consecutive study day streaks, longest streaks, and active telemetry
from the Supabase `public.study_sessions` table, using the `get_student_study_streak`
PostgreSQL RPC with a deterministic Python fallback.
"""

from datetime import date, datetime, timedelta
import logging
from typing import Any, Dict, List, Optional, Set
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Kolkata"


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
        # Plain YYYY-MM-DD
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

    # Compute current streak anchored at today or yesterday
    current_streak = 0
    if last_study >= today - timedelta(days=1):
        cursor = last_study
        while cursor in study_dates:
            current_streak += 1
            cursor -= timedelta(days=1)

    # Compute longest historical streak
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

    # 1. Try optimized PostgreSQL RPC when no custom reference_date is forced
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

    # 2. Fallback: Query study_sessions directly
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
