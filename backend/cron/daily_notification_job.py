"""
Standalone Daily Notification Engine Cron Job.

Executes daily to evaluate all active students for:
- "Upcoming Exams" (persisted student_profiles.exam_dates, plan milestones, & assessment tasks in next N days)
- "Unresolved Weak Topics" (sessions with study deficits and low completion rates)

Respects each student's persisted `notification_preferences` and pushes deduplicated
alerts directly into the Supabase `public.notifications` table.

Usage:
    python backend/cron/daily_notification_job.py [--dry-run] [--user-id <uuid>] [--exam-window-days 7]
"""

import argparse
from datetime import date
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional

# Add backend directory to path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import get_db
from services.notification_engine import notification_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("DailyNotificationCron")


def fetch_student_exam_dates(db: Any, user_id: str) -> Any:
    """Fetches persisted exam_dates from public.student_profiles for a given student."""
    try:
        res = (
            db.table("student_profiles")
            .select("exam_dates")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        rows = getattr(res, "data", None)
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0].get("exam_dates") or []
    except Exception as exc:
        logger.warning("Could not fetch persisted exam_dates for %s: %s", user_id, exc)
    return []


def run_daily_notification_job(
    db: Optional[Any] = None,
    dry_run: bool = False,
    user_id: Optional[str] = None,
    exam_window_days: int = 7,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Executes the daily notification cron job, explicitly wiring persisted
    student_profiles.exam_dates and notification_preferences into NotificationEngine.
    """
    client = db or get_db()

    if user_id:
        persisted_exam_dates = fetch_student_exam_dates(client, user_id)
        logger.info(
            "Running targeted dispatch for student %s (%d persisted exam date(s), window=%dd)",
            user_id,
            len(persisted_exam_dates) if isinstance(persisted_exam_dates, (list, dict)) else 0,
            exam_window_days,
        )
        result = notification_engine.dispatch_for_student(
            user_id=user_id,
            db=client,
            dry_run=dry_run,
            exam_dates_override=persisted_exam_dates,
            exam_window_days=exam_window_days,
            reference_date=reference_date,
        )
        logger.info(
            "Student %s dispatch complete: %d weak topic alerts, %d exam alerts (%d exam_dates evaluated), %d total pushed.",
            user_id,
            result.get("weak_topic_alerts_count", 0),
            result.get("exam_alerts_count", 0),
            result.get("exam_dates_evaluated", 0),
            result.get("total_created", 0),
        )
        return result

    logger.info("Running full batch dispatch (including persisted student_profiles.exam_dates)...")
    result = notification_engine.run_daily_notification_dispatch(
        db=client,
        dry_run=dry_run,
        exam_window_days=exam_window_days,
        reference_date=reference_date,
    )
    logger.info("=" * 60)
    logger.info("DAILY NOTIFICATION DISPATCH SUMMARY")
    logger.info("Students Evaluated:           %d", result["students_evaluated"])
    logger.info("Students With New Alerts:     %d", result["students_with_alerts"])
    logger.info("Exam Alerts Dispatched:       %d", result.get("total_exam_alerts", 0))
    logger.info("Weak Topic Alerts Dispatched: %d", result.get("total_weak_topic_alerts", 0))
    logger.info("Total Notifications Pushed:   %d", result["total_notifications_dispatched"])
    logger.info("Execution Duration:           %.3fs", result["execution_duration_seconds"])
    logger.info("=" * 60)
    return result


def main():
    parser = argparse.ArgumentParser(description="Automated Daily Notification Engine Dispatch")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate evaluation without inserting records into the database",
    )
    parser.add_argument(
        "--user-id",
        type=str,
        default=None,
        help="Optional specific student UUID to evaluate instead of all users",
    )
    parser.add_argument(
        "--exam-window-days",
        type=int,
        default=7,
        help="Number of days ahead to trigger upcoming exam reminders (default: 7)",
    )
    args = parser.parse_args()

    logger.info(
        "Initializing Notification Engine cron job (dry_run=%s, exam_window_days=%d)",
        args.dry_run,
        args.exam_window_days,
    )

    try:
        db = get_db()
    except Exception as exc:
        logger.error("Failed to initialize database client: %s", exc)
        sys.exit(1)

    run_daily_notification_job(
        db=db,
        dry_run=args.dry_run,
        user_id=args.user_id,
        exam_window_days=max(1, args.exam_window_days),
    )


if __name__ == "__main__":
    main()
