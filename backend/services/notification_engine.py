"""
Automated Notification Engine.

Evaluates student study plans, pending tasks, and execution metrics to push
real-time and daily automated alerts into the notifications table:
1. "Unresolved Weak Topics": Flagged via deterministic WeakTopicsService
   (sessions with study deficits, low completion rates, or high severity).
2. "Upcoming Exams": Detected from monthly milestones, scheduled review quizzes,
   and upcoming assessment tasks.

Enforces strict idempotency and deduplication to prevent alert fatigue.
"""

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set
from uuid import UUID

from schemas.settings import merge_notification_preferences, normalize_exam_dates
from services.weak_topics import compute_weak_topics

logger = logging.getLogger(__name__)

EXAM_KEYWORDS = (
    "exam",
    "midterm",
    "test",
    "quiz",
    "assessment",
    "gate",
    "final",
    "revision benchmark",
    "evaluation",
)


class NotificationEngine:
    """
    Automated notification engine for generating deterministic study alerts.
    """

    @staticmethod
    def is_duplicate(
        existing_notifications: List[Dict[str, Any]],
        alert_type: str,
        title: str,
        lookback_hours: int = 24,
    ) -> bool:
        """
        Returns True if a notification with matching type and title was dispatched
        recently (within lookback_hours) or is currently unread.
        """
        now = datetime.now(timezone.utc)
        normalized_title = title.strip().lower()

        for notif in existing_notifications:
            if notif.get("type") != alert_type:
                continue

            existing_title = (notif.get("title") or "").strip().lower()
            if existing_title != normalized_title:
                continue

            # If student has not read the prior notification, do not spam with duplicates
            if not notif.get("is_read", False):
                return True

            # Check timestamp window
            created_at_raw = notif.get("created_at")
            if created_at_raw:
                try:
                    if isinstance(created_at_raw, str):
                        # Support ISO formats with or without Z
                        clean_iso = created_at_raw.replace("Z", "+00:00")
                        created_dt = datetime.fromisoformat(clean_iso)
                    elif isinstance(created_at_raw, datetime):
                        created_dt = created_at_raw
                    else:
                        created_dt = now

                    if created_dt.tzinfo is None:
                        created_dt = created_dt.replace(tzinfo=timezone.utc)

                    if (now - created_dt).total_seconds() < (lookback_hours * 3600):
                        return True
                except Exception:
                    # On parse error, assume duplicate if unread
                    pass

        return False

    @classmethod
    def detect_unresolved_weak_topics(
        cls,
        user_id: str,
        plan_data: Dict[str, Any],
        existing_notifications: Optional[List[Dict[str, Any]]] = None,
        max_alerts: int = 2,
    ) -> List[Dict[str, Any]]:
        """
        Evaluates active study plan for unresolved weak topics requiring intervention.
        """
        if not plan_data:
            return []

        existing = existing_notifications or []
        try:
            weak_topics = compute_weak_topics(plan_data=plan_data)
        except Exception:
            logger.warning("Could not compute weak topics for student %s", user_id)
            return []

        alerts: List[Dict[str, Any]] = []

        for item in weak_topics:
            if item.get("status") != "Needs Revision":
                continue

            subject = item.get("subject", "General Subject")
            topic = item.get("topic", "Core Topic")
            deficit = item.get("missed_minutes", 0)
            severity = item.get("severity", "medium").upper()

            title = f"Unresolved Weak Topic: {subject}"
            if cls.is_duplicate(existing, "weak_topic", title):
                continue

            message = (
                f"[{severity} PRIORITY] You have a {deficit}m study deficit in '{topic}'. "
                f"Review your study schedule or initiate an adaptive plan rebalance."
            )

            alerts.append({
                "user_id": user_id,
                "type": "weak_topic",
                "title": title,
                "message": message,
                "is_read": False,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })

            if len(alerts) >= max_alerts:
                break

        return alerts

    @classmethod
    def detect_upcoming_exams(
        cls,
        user_id: str,
        plan_data: Dict[str, Any],
        tasks: Optional[List[Dict[str, Any]]] = None,
        existing_notifications: Optional[List[Dict[str, Any]]] = None,
        max_alerts: int = 5,
        exam_dates: Optional[Any] = None,
        exam_window_days: int = 7,
        reference_date: Optional[date] = None,
    ) -> List[Dict[str, Any]]:
        """
        Detects upcoming exams from persisted student_profiles.exam_dates,
        monthly plan milestones, and upcoming scheduled assessment tasks.
        """
        existing = existing_notifications or []
        alerts: List[Dict[str, Any]] = []
        today = reference_date or date.today()

        # 0. Inspect Persisted Exam Dates from student_profiles (highest priority)
        raw_exam_dates = exam_dates if exam_dates is not None else (plan_data or {}).get("exam_dates")
        parsed_exam_dates: List[Dict[str, str]] = []
        if raw_exam_dates:
            try:
                parsed_exam_dates = normalize_exam_dates(raw_exam_dates)
            except Exception:
                # Gracefully skip malformed rows without interrupting batch cron
                parsed_exam_dates = []

        for exam_entry in parsed_exam_dates:
            subject = exam_entry.get("subject", "Course Exam").strip()
            exam_date_str = exam_entry.get("exam_date", "")
            if not subject or not exam_date_str:
                continue

            try:
                exam_dt = date.fromisoformat(exam_date_str)
            except ValueError:
                continue

            days_until = (exam_dt - today).days
            if 0 <= days_until <= exam_window_days:
                if days_until == 0:
                    title = f"Exam Today: {subject}"
                    message = (
                        f"Your {subject} exam is scheduled for today ({exam_dt.isoformat()}). "
                        f"Focus on key formulas, core concepts, and calm revision."
                    )
                elif days_until == 1:
                    title = f"Upcoming Exam Tomorrow: {subject}"
                    message = (
                        f"Your {subject} exam is tomorrow ({exam_dt.isoformat()}). "
                        f"Complete final topic reviews and practice tests."
                    )
                else:
                    title = f"Upcoming Exam in {days_until} Days: {subject}"
                    message = (
                        f"Your {subject} exam is scheduled for {exam_dt.isoformat()} ({days_until} days remaining). "
                        f"Prioritize revision sessions and unresolved weak topics."
                    )

                if not cls.is_duplicate(existing, "exam", title):
                    alerts.append({
                        "user_id": user_id,
                        "type": "exam",
                        "title": title,
                        "message": message,
                        "is_read": False,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    })
                    if len(alerts) >= max_alerts:
                        return alerts

        # 1. Inspect Monthly Milestones
        milestones = (plan_data or {}).get("monthly_milestones", [])
        for m in milestones:
            milestone_desc = (m.get("milestone") or "").strip()
            deliverable = (m.get("key_deliverable") or "").strip()
            text_to_check = f"{milestone_desc} {deliverable}".lower()

            if any(k in text_to_check for k in EXAM_KEYWORDS):
                week_num = m.get("week", 1)
                title = f"Upcoming Exam Milestone: Week {week_num}"

                if not cls.is_duplicate(existing, "exam", title):
                    message = (
                        f"Milestone: '{milestone_desc}'. "
                        f"Target deliverable: '{deliverable}'. Review prerequisite revision sessions."
                    )
                    alerts.append({
                        "user_id": user_id,
                        "type": "exam",
                        "title": title,
                        "message": message,
                        "is_read": False,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    })

                    if len(alerts) >= max_alerts:
                        return alerts

        # 2. Inspect Tasks Scheduled in the next exam_window_days
        for task in (tasks or []):
            if task.get("is_completed", False):
                continue

            scheduled_date_raw = task.get("scheduled_date")
            if not scheduled_date_raw:
                continue

            try:
                if isinstance(scheduled_date_raw, str):
                    task_date = date.fromisoformat(scheduled_date_raw)
                elif isinstance(scheduled_date_raw, date):
                    task_date = scheduled_date_raw
                else:
                    continue
            except Exception:
                continue

            days_until = (task_date - today).days
            if 0 <= days_until <= exam_window_days:
                task_title = task.get("title", "")
                task_desc = task.get("description", "")
                combined = f"{task_title} {task_desc}".lower()

                if any(k in combined for k in EXAM_KEYWORDS):
                    title = f"Upcoming Assessment in {days_until} Day{'s' if days_until != 1 else ''}"
                    if not cls.is_duplicate(existing, "exam", title):
                        message = (
                            f"Assessment '{task_title}' is scheduled for {task_date.isoformat()}. "
                            "Ensure your topic reviews and practice sets are completed."
                        )
                        alerts.append({
                            "user_id": user_id,
                            "type": "exam",
                            "title": title,
                            "message": message,
                            "is_read": False,
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        })

                        if len(alerts) >= max_alerts:
                            break

        return alerts

    @classmethod
    def dispatch_for_student(
        cls,
        user_id: str,
        db: Any,
        dry_run: bool = False,
        exam_dates_override: Optional[Any] = None,
        exam_window_days: int = 7,
        reference_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """
        Dispatches all candidate notifications for a single student,
        honoring persisted student_profiles.exam_dates and notification_preferences.
        """
        # 1. Fetch student's existing recent notifications for deduplication
        existing_res = (
            db.table("notifications")
            .select("id, user_id, type, title, message, is_read, created_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(30)
            .execute()
        )
        existing_notifications = existing_res.data or []

        # 2. Fetch student's persisted exam_dates and notification_preferences
        profile_row: Dict[str, Any] = {}
        try:
            prof_res = (
                db.table("student_profiles")
                .select("exam_dates, notification_preferences")
                .eq("user_id", user_id)
                .limit(1)
                .execute()
            )
            prof_data = getattr(prof_res, "data", None)
            if isinstance(prof_data, list) and prof_data and isinstance(prof_data[0], dict):
                profile_row = prof_data[0]
        except Exception as prof_err:
            logger.debug("Could not load profile preferences for user %s: %s", user_id, prof_err)

        prefs = merge_notification_preferences(profile_row.get("notification_preferences"))
        student_exam_dates = (
            exam_dates_override
            if exam_dates_override is not None
            else profile_row.get("exam_dates")
        )

        # 3. Fetch student's active study plan
        plan_res = (
            db.table("study_plans")
            .select("id, plan_data")
            .eq("user_id", user_id)
            .eq("is_active", True)
            .limit(1)
            .execute()
        )
        plan_data = plan_res.data[0]["plan_data"] if plan_res.data else {}

        # 4. Fetch student's uncompleted tasks
        tasks_res = (
            db.table("tasks")
            .select("id, title, description, scheduled_date, is_completed")
            .eq("user_id", user_id)
            .eq("is_completed", False)
            .execute()
        )
        tasks = tasks_res.data or []

        # 5. Generate candidate alerts honoring notification_preferences
        weak_topic_alerts: List[Dict[str, Any]] = []
        if prefs.get("weak_topic_revision_nudges", True):
            weak_topic_alerts = cls.detect_unresolved_weak_topics(
                user_id=user_id,
                plan_data=plan_data,
                existing_notifications=existing_notifications,
            )

        exam_alerts: List[Dict[str, Any]] = []
        if prefs.get("upcoming_exam_reminders", True):
            exam_alerts = cls.detect_upcoming_exams(
                user_id=user_id,
                plan_data=plan_data,
                tasks=tasks,
                existing_notifications=existing_notifications,
                exam_dates=student_exam_dates,
                exam_window_days=exam_window_days,
                reference_date=reference_date,
            )

        all_new_alerts = weak_topic_alerts + exam_alerts

        # 6. Insert newly generated alerts
        created_records = []
        if all_new_alerts and not dry_run:
            insert_res = (
                db.table("notifications")
                .insert(all_new_alerts)
                .execute()
            )
            created_records = insert_res.data or []
        elif dry_run:
            created_records = all_new_alerts

        return {
            "user_id": user_id,
            "weak_topic_alerts_count": len(weak_topic_alerts),
            "exam_alerts_count": len(exam_alerts),
            "exam_dates_evaluated": len(student_exam_dates) if isinstance(student_exam_dates, (list, dict)) else 0,
            "preferences_applied": prefs,
            "total_created": len(created_records),
            "alerts": created_records,
        }

    @classmethod
    def run_daily_notification_dispatch(
        cls,
        db: Optional[Any] = None,
        dry_run: bool = False,
        exam_window_days: int = 7,
        reference_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """
        Executes daily automated notification dispatch across all registered students.
        """
        if db is None:
            from database import get_db
            db = get_db()

        start_time = datetime.now(timezone.utc)
        logger.info(
            "Starting Daily Automated Notification Dispatch (dry_run=%s, exam_window_days=%d)",
            dry_run,
            exam_window_days,
        )

        # Retrieve all student user IDs
        users_res = (
            db.table("users")
            .select("id, email, clerk_id, role")
            .execute()
        )
        users = users_res.data or []

        total_alerts_pushed = 0
        total_exam_alerts = 0
        total_weak_topic_alerts = 0
        student_results = []

        for u in users:
            uid = str(u["id"])
            try:
                res = cls.dispatch_for_student(
                    user_id=uid,
                    db=db,
                    dry_run=dry_run,
                    exam_window_days=exam_window_days,
                    reference_date=reference_date,
                )
                total_alerts_pushed += res["total_created"]
                total_exam_alerts += res.get("exam_alerts_count", 0)
                total_weak_topic_alerts += res.get("weak_topic_alerts_count", 0)
                if res["total_created"] > 0:
                    student_results.append(res)
            except Exception:
                logger.exception("Failed to dispatch daily notifications for user: %s", uid)

        duration = (datetime.now(timezone.utc) - start_time).total_seconds()
        logger.info(
            "Daily Notification Dispatch finished in %.2fs. Evaluated %d students, dispatched %d alerts (%d exam, %d weak_topic).",
            duration,
            len(users),
            total_alerts_pushed,
            total_exam_alerts,
            total_weak_topic_alerts,
        )

        return {
            "success": True,
            "dry_run": dry_run,
            "students_evaluated": len(users),
            "students_with_alerts": len(student_results),
            "total_notifications_dispatched": total_alerts_pushed,
            "total_exam_alerts": total_exam_alerts,
            "total_weak_topic_alerts": total_weak_topic_alerts,
            "execution_duration_seconds": round(duration, 3),
            "timestamp": start_time.isoformat(),
            "details": student_results,
        }


# Singleton instance
notification_engine = NotificationEngine()

