"""
Analytics Aggregation Service.

Provides deterministic computation and Supabase RPC integration for:
1. Monthly study rollups (`compute_monthly_rollups`, `get_monthly_rollups`).
2. Week-over-week (WoW) trend deltas (`compute_week_over_week_trends`, `get_week_over_week_trends`).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
import logging
import re
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Kolkata"
_DURATION_PATTERN = re.compile(r"Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?", re.IGNORECASE)


def parse_task_duration_hours(description: Optional[str], default: float = 1.0) -> float:
    """Extracts `Duration: <float> hours` from a task description, defaulting to 1.0h."""
    if not description:
        return default
    match = _DURATION_PATTERN.search(description)
    if match:
        try:
            hours = float(match.group(1))
            if hours > 0:
                return hours
        except (TypeError, ValueError):
            pass
    return default


def parse_task_date(raw_value: Any, tz: ZoneInfo) -> Optional[date]:
    """Parses a date or ISO-8601 timestamp into a local calendar `date`."""
    if raw_value is None:
        return None
    if isinstance(raw_value, datetime):
        dt = raw_value if raw_value.tzinfo else raw_value.replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(tz).date()
    if isinstance(raw_value, date):
        return raw_value
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            return None
        if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
            try:
                return date.fromisoformat(cleaned)
            except ValueError:
                return None
        try:
            dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("UTC"))
            return dt.astimezone(tz).date()
        except ValueError:
            try:
                return date.fromisoformat(cleaned[:10])
            except ValueError:
                return None
    return None


def _is_task_done(task: Dict[str, Any]) -> bool:
    return bool(task.get("is_completed")) or (task.get("completed_at") is not None)


def _subtract_months(month_start: date, offset: int) -> date:
    """Returns the 1st of the month `offset` months before `month_start`."""
    total_months = (month_start.year * 12 + (month_start.month - 1)) - offset
    year, zero_month = divmod(total_months, 12)
    return date(year, zero_month + 1, 1)


def _week_bucket_summary(
    week_start: date,
    week_end: date,
    total_tasks: int,
    completed_tasks: int,
    planned_hours: float,
    actual_hours: float,
) -> Dict[str, Any]:
    planned_r = round(planned_hours, 1)
    actual_r = round(actual_hours, 1)
    comp_rate = round((completed_tasks / total_tasks) * 100, 1) if total_tasks > 0 else 0.0
    adh_rate = round((actual_r / planned_r) * 100, 1) if planned_r > 0 else 0.0
    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "planned_hours": planned_r,
        "actual_hours": actual_r,
        "completion_rate": comp_rate,
        "adherence_rate": adh_rate,
    }


def empty_week_over_week_trends(
    reference_date: Optional[date] = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> Dict[str, Any]:
    """Returns a zeroed week-over-week trend structure anchored to ISO Monday-Sunday weeks."""
    tz = ZoneInfo(tz_name)
    today = reference_date or datetime.now(tz).date()
    curr_start = today - timedelta(days=today.weekday())
    curr_end = curr_start + timedelta(days=6)
    prev_start = curr_start - timedelta(days=7)
    prev_end = curr_start - timedelta(days=1)
    return {
        "current_week": _week_bucket_summary(curr_start, curr_end, 0, 0, 0.0, 0.0),
        "previous_week": _week_bucket_summary(prev_start, prev_end, 0, 0, 0.0, 0.0),
        "deltas": {
            "actual_hours_delta": 0.0,
            "actual_hours_pct_change": 0.0,
            "planned_hours_delta": 0.0,
            "completed_tasks_delta": 0,
            "completion_rate_delta": 0.0,
            "adherence_rate_delta": 0.0,
            "direction": "flat",
        },
    }


def compute_monthly_rollups(
    tasks: List[Dict[str, Any]],
    study_sessions: Optional[List[Dict[str, Any]]] = None,
    reference_date: Optional[date] = None,
    months: int = 6,
    tz_name: str = DEFAULT_TIMEZONE,
) -> List[Dict[str, Any]]:
    """
    Aggregates tasks and optional study_sessions into chronological monthly rollups
    covering the trailing `months` window up to `reference_date`.
    """
    tz = ZoneInfo(tz_name)
    today = reference_date or datetime.now(tz).date()
    clamped_months = max(1, min(int(months), 24))
    current_month_start = today.replace(day=1)
    min_month_start = _subtract_months(current_month_start, clamped_months - 1)

    buckets: Dict[date, Dict[str, Any]] = defaultdict(
        lambda: {
            "total_tasks": 0,
            "completed_tasks": 0,
            "missed_tasks": 0,
            "planned_hours": 0.0,
            "actual_hours": 0.0,
            "session_minutes": 0.0,
        }
    )

    for task in (tasks or []):
        if not isinstance(task, dict):
            continue
        eff_date = (
            parse_task_date(task.get("scheduled_date"), tz)
            or parse_task_date(task.get("completed_at"), tz)
            or parse_task_date(task.get("created_at"), tz)
        )
        if eff_date is None:
            continue

        m_start = eff_date.replace(day=1)
        if m_start < min_month_start or m_start > current_month_start:
            continue

        duration = parse_task_duration_hours(task.get("description"))
        is_done = _is_task_done(task)

        buckets[m_start]["total_tasks"] += 1
        buckets[m_start]["planned_hours"] += duration
        if is_done:
            buckets[m_start]["completed_tasks"] += 1
            buckets[m_start]["actual_hours"] += duration
        elif eff_date < today:
            buckets[m_start]["missed_tasks"] += 1

    if isinstance(study_sessions, list):
        for sess in study_sessions:
            if not isinstance(sess, dict):
                continue
            has_activity = (
                sess.get("ended_at") is not None
                or sess.get("completed_at") is not None
                or bool(sess.get("is_completed"))
                or float(sess.get("duration_minutes") or 0) > 0
            )
            if not has_activity:
                continue

            s_date = (
                parse_task_date(sess.get("ended_at"), tz)
                or parse_task_date(sess.get("completed_at"), tz)
                or parse_task_date(sess.get("session_date"), tz)
                or parse_task_date(sess.get("started_at"), tz)
                or parse_task_date(sess.get("created_at"), tz)
            )
            if s_date is None:
                continue

            m_start = s_date.replace(day=1)
            if m_start < min_month_start or m_start > current_month_start:
                continue

            try:
                mins = float(sess.get("duration_minutes") or 0.0)
                if mins > 0:
                    buckets[m_start]["session_minutes"] += mins
            except (TypeError, ValueError):
                pass

    rollups: List[Dict[str, Any]] = []
    for m_start in sorted(buckets.keys()):
        b = buckets[m_start]
        tot = int(b["total_tasks"])
        comp = int(b["completed_tasks"])
        planned = round(float(b["planned_hours"]), 1)
        actual = round(float(b["actual_hours"]), 1)
        comp_rate = round((comp / tot) * 100, 1) if tot > 0 else 0.0
        adh_rate = round((actual / planned) * 100, 1) if planned > 0 else 0.0
        sess_hours = round(float(b["session_minutes"]) / 60.0, 1)

        rollups.append({
            "month_key": m_start.strftime("%Y-%m"),
            "month_label": m_start.strftime("%b %Y"),
            "total_tasks": tot,
            "completed_tasks": comp,
            "missed_tasks": int(b["missed_tasks"]),
            "planned_hours": planned,
            "actual_hours": actual,
            "completion_rate": comp_rate,
            "adherence_rate": adh_rate,
            "study_session_hours": sess_hours,
        })

    return rollups


def compute_week_over_week_trends(
    tasks: List[Dict[str, Any]],
    reference_date: Optional[date] = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> Dict[str, Any]:
    """
    Computes current ISO week (Mon-Sun) vs previous ISO week study totals
    and deterministic week-over-week trend deltas.
    """
    tz = ZoneInfo(tz_name)
    today = reference_date or datetime.now(tz).date()
    curr_start = today - timedelta(days=today.weekday())
    curr_end = curr_start + timedelta(days=6)
    prev_start = curr_start - timedelta(days=7)
    prev_end = curr_start - timedelta(days=1)

    curr = {"total": 0, "completed": 0, "planned": 0.0, "actual": 0.0}
    prev = {"total": 0, "completed": 0, "planned": 0.0, "actual": 0.0}

    for task in (tasks or []):
        if not isinstance(task, dict):
            continue
        sched_date = parse_task_date(task.get("scheduled_date"), tz)
        if sched_date is None:
            continue

        if curr_start <= sched_date <= curr_end:
            target = curr
        elif prev_start <= sched_date <= prev_end:
            target = prev
        else:
            continue

        duration = parse_task_duration_hours(task.get("description"))
        target["total"] += 1
        target["planned"] += duration
        if _is_task_done(task):
            target["completed"] += 1
            target["actual"] += duration

    curr_summary = _week_bucket_summary(
        curr_start, curr_end, curr["total"], curr["completed"], curr["planned"], curr["actual"]
    )
    prev_summary = _week_bucket_summary(
        prev_start, prev_end, prev["total"], prev["completed"], prev["planned"], prev["actual"]
    )

    actual_delta = round(curr_summary["actual_hours"] - prev_summary["actual_hours"], 1)
    if prev_summary["actual_hours"] > 0:
        actual_pct_change = round((actual_delta / prev_summary["actual_hours"]) * 100, 1)
    elif curr_summary["actual_hours"] > 0:
        actual_pct_change = 100.0
    else:
        actual_pct_change = 0.0

    planned_delta = round(curr_summary["planned_hours"] - prev_summary["planned_hours"], 1)
    completed_delta = curr_summary["completed_tasks"] - prev_summary["completed_tasks"]
    comp_rate_delta = round(curr_summary["completion_rate"] - prev_summary["completion_rate"], 1)
    adh_rate_delta = round(curr_summary["adherence_rate"] - prev_summary["adherence_rate"], 1)

    if actual_delta > 0:
        direction = "up"
    elif actual_delta < 0:
        direction = "down"
    else:
        direction = "flat"

    return {
        "current_week": curr_summary,
        "previous_week": prev_summary,
        "deltas": {
            "actual_hours_delta": actual_delta,
            "actual_hours_pct_change": actual_pct_change,
            "planned_hours_delta": planned_delta,
            "completed_tasks_delta": completed_delta,
            "completion_rate_delta": comp_rate_delta,
            "adherence_rate_delta": adh_rate_delta,
            "direction": direction,
        },
    }


def get_monthly_rollups(
    db: Any,
    user_id: str,
    tasks: List[Dict[str, Any]],
    study_sessions: Optional[List[Dict[str, Any]]] = None,
    reference_date: Optional[date] = None,
    months: int = 6,
) -> List[Dict[str, Any]]:
    """
    Retrieves monthly study rollups via Supabase RPC `get_monthly_study_rollups`,
    falling back seamlessly to Python aggregation when RPC is unavailable.
    """
    if db is not None and reference_date is None:
        try:
            rpc_res = db.rpc(
                "get_monthly_study_rollups",
                {"p_user_id": str(user_id), "p_months": int(months)},
            ).execute()
            rpc_data = getattr(rpc_res, "data", None)
            if isinstance(rpc_data, list):
                return rpc_data
        except Exception as exc:
            logger.debug("Monthly rollups RPC unavailable, using Python fallback: %s", exc)

    return compute_monthly_rollups(
        tasks=tasks,
        study_sessions=study_sessions,
        reference_date=reference_date,
        months=months,
    )


def get_week_over_week_trends(
    db: Any,
    user_id: str,
    tasks: List[Dict[str, Any]],
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Retrieves week-over-week trend deltas via Supabase RPC `get_week_over_week_trends`,
    falling back seamlessly to Python computation when RPC is unavailable.
    """
    if db is not None and reference_date is None:
        try:
            rpc_res = db.rpc(
                "get_week_over_week_trends",
                {"p_user_id": str(user_id)},
            ).execute()
            rpc_data = getattr(rpc_res, "data", None)
            if isinstance(rpc_data, list) and rpc_data and isinstance(rpc_data[0], dict):
                rpc_data = rpc_data[0]
            if isinstance(rpc_data, dict) and "deltas" in rpc_data:
                return rpc_data
        except Exception as exc:
            logger.debug("WoW trends RPC unavailable, using Python fallback: %s", exc)

    return compute_week_over_week_trends(
        tasks=tasks,
        reference_date=reference_date,
    )
