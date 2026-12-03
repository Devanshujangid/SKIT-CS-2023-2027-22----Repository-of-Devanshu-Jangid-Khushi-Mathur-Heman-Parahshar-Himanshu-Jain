"""
Unit Tests for:
1. Persisting `exam_dates` and `notification_preferences` in `student_profiles` (POST/PATCH/GET /api/v1/profile).
2. Calculating study streaks from `study_sessions` (`streak_service`, RPC & fallback, `/api/v1/analytics/streak`).
3. Wiring persisted `exam_dates` & `notification_preferences` into `NotificationEngine` and `daily_notification_job.py`.
"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from cron.daily_notification_job import run_daily_notification_job
from main import (
    ProfileCreateRequest,
    ProfilePatchRequest,
    create_or_update_profile,
    get_student_profile,
    patch_student_profile,
)
from routes.analytics import get_student_streak_endpoint
from schemas.settings import (
    DEFAULT_NOTIFICATION_PREFERENCES,
    ExamDateEntrySchema,
    merge_notification_preferences,
    normalize_exam_dates,
)
from services.notification_engine import NotificationEngine
from services.profile_service import update_student_profile_with_reevaluation
from services.streak_service import calculate_streak_from_sessions, get_student_study_streak


def run_async(coroutine):
    """Executes a non-suspending FastAPI coroutine synchronously."""
    try:
        coroutine.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not finish synchronously")


class TestExamDatesAndNotificationPreferences(unittest.TestCase):
    def test_normalize_exam_dates_list_and_dict(self):
        # List format (from onboarding frontend)
        res_list = normalize_exam_dates([
            {"subject": "Computer Networks", "exam_date": "2026-12-15"},
            {"subject": "Operating Systems", "exam_date": "2026-12-10"},
            {"subject": "Operating Systems", "exam_date": "2026-12-10"},  # duplicate
        ])
        self.assertEqual(
            res_list,
            [
                {"subject": "Operating Systems", "exam_date": "2026-12-10"},
                {"subject": "Computer Networks", "exam_date": "2026-12-15"},
            ],
        )

        # Dict format
        res_dict = normalize_exam_dates({"DBMS": "2026-12-12"})
        self.assertEqual(res_dict, [{"subject": "DBMS", "exam_date": "2026-12-12"}])

    def test_invalid_exam_date_raises_validation_error(self):
        with self.assertRaises(ValidationError):
            ExamDateEntrySchema(subject="Operating Systems", exam_date="15-12-2026")

    def test_merge_notification_preferences_preserves_existing_and_defaults(self):
        merged = merge_notification_preferences(
            {"upcoming_exam_reminders": False},
            existing_prefs={"weak_topic_revision_nudges": False},
        )
        self.assertFalse(merged["upcoming_exam_reminders"])
        self.assertFalse(merged["weak_topic_revision_nudges"])
        self.assertTrue(merged["task_deadline_alerts"])
        self.assertTrue(merged["adaptive_schedule_updates"])

    def test_profile_service_persists_exam_dates_and_notification_preferences(self):
        mock_db = MagicMock()

        captured_upsert = {}

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "student_profiles":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "user_id": "uuid-1",
                        "semester": 5,
                        "study_hours_per_day": 4.0,
                        "goals": ["GATE 2027"],
                        "subjects": ["Operating Systems"],
                    }
                ]

                def capture_upsert(payload, on_conflict=None):
                    captured_upsert.update(payload)
                    res = MagicMock()
                    res.execute.return_value.data = [payload]
                    return res

                t_mock.upsert.side_effect = capture_upsert
            elif table_name == "study_plans":
                t_mock.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = []
            return t_mock

        mock_db.table.side_effect = table_side_effect

        res = update_student_profile_with_reevaluation(
            db=mock_db,
            user_id="uuid-1",
            new_study_hours=4.0,
            exam_dates=[{"subject": "Operating Systems", "exam_date": "2026-12-10"}],
            notification_preferences={"upcoming_exam_reminders": False, "task_deadline_alerts": True},
        )

        self.assertTrue(res["success"])
        self.assertEqual(
            captured_upsert["exam_dates"],
            [{"subject": "Operating Systems", "exam_date": "2026-12-10"}],
        )
        self.assertFalse(captured_upsert["notification_preferences"]["upcoming_exam_reminders"])
        self.assertTrue(captured_upsert["notification_preferences"]["task_deadline_alerts"])
        self.assertTrue(captured_upsert["notification_preferences"]["weak_topic_revision_nudges"])

    def test_patch_and_get_profile_endpoints_persist_and_return_streak(self):
        user_claims = {
            "sub": "clerk_user_abc",
            "email": "heman@skit.ac.in",
        }

        stored_profile = {
            "user_id": "uuid-heman",
            "semester": 5,
            "study_hours_per_day": 4.0,
            "goals": ["Crack GATE"],
            "subjects": ["Operating Systems", "DBMS"],
            "goal_status": "on_track",
            "exam_dates": [],
            "notification_preferences": dict(DEFAULT_NOTIFICATION_PREFERENCES),
        }

        mock_db = MagicMock()

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "users":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {"id": "uuid-heman", "email": "heman@skit.ac.in", "role": "student"}
                ]
            elif table_name == "student_profiles":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    dict(stored_profile)
                ]

                def do_upsert(payload, on_conflict=None):
                    stored_profile.update(payload)
                    exec_mock = MagicMock()
                    exec_mock.execute.return_value.data = [dict(stored_profile)]
                    return exec_mock

                t_mock.upsert.side_effect = do_upsert
            elif table_name == "study_plans":
                t_mock.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = []
            elif table_name == "study_sessions":
                today = date.today()
                t_mock.select.return_value.eq.return_value.execute.return_value.data = [
                    {"session_date": today.isoformat(), "duration_minutes": 60, "is_completed": True},
                    {"session_date": (today - timedelta(days=1)).isoformat(), "duration_minutes": 45, "is_completed": True},
                ]
            return t_mock

        mock_db.table.side_effect = table_side_effect
        mock_db.rpc.side_effect = Exception("RPC unavailable in unit test")

        with patch("main.get_db", return_value=mock_db):
            # 1. Test POST /api/v1/profile with onboarding exam_dates
            post_payload = ProfileCreateRequest(
                email="heman@skit.ac.in",
                semester=5,
                study_hours_per_day=4.0,
                goals=["Crack GATE"],
                subjects=["Operating Systems", "DBMS"],
                exam_dates=[{"subject": "Operating Systems", "exam_date": "2026-12-10"}],
            )
            post_body = run_async(create_or_update_profile(payload=post_payload, user_data=user_claims))
            self.assertTrue(post_body["success"])
            self.assertEqual(
                post_body["data"]["exam_dates"],
                [{"subject": "Operating Systems", "exam_date": "2026-12-10"}],
            )

            # 2. Test PATCH /api/v1/profile updating exam_dates & notification_preferences
            patch_payload = ProfilePatchRequest(
                exam_dates=[{"subject": "DBMS", "exam_date": "2026-12-08"}],
                notification_preferences={"weak_topic_revision_nudges": False},
            )
            patch_body = run_async(patch_student_profile(payload=patch_payload, user_data=user_claims))
            self.assertTrue(patch_body["success"])
            self.assertEqual(patch_body["data"]["exam_dates"], [{"subject": "DBMS", "exam_date": "2026-12-08"}])
            self.assertFalse(patch_body["data"]["notification_preferences"]["weak_topic_revision_nudges"])

            # 3. Test GET /api/v1/profile returns persisted exam_dates, prefs, and streak_days
            get_body = run_async(get_student_profile(user_data=user_claims))
            self.assertTrue(get_body["success"])
            self.assertEqual(get_body["data"]["streak_days"], 2)
            self.assertEqual(get_body["data"]["exam_dates"], [{"subject": "DBMS", "exam_date": "2026-12-08"}])


class TestStudyStreakCalculation(unittest.TestCase):
    def test_consecutive_streak_ending_today_with_duplicate_days(self):
        ref = date(2026, 12, 3)
        sessions = [
            {"session_date": "2026-12-03", "duration_minutes": 60, "is_completed": True},
            {"session_date": "2026-12-03", "duration_minutes": 30, "is_completed": True},  # same day
            {"session_date": "2026-12-02", "duration_minutes": 45, "ended_at": "2026-12-02T14:00:00+00:00"},
            {"session_date": "2026-12-01", "duration_minutes": 90, "is_completed": True},
            # gap on Nov 30
            {"session_date": "2026-11-29", "duration_minutes": 50, "is_completed": True},
            {"session_date": "2026-11-28", "duration_minutes": 50, "is_completed": True},
        ]

        streak = calculate_streak_from_sessions(sessions, reference_date=ref)
        self.assertEqual(streak["current_streak"], 3)
        self.assertEqual(streak["longest_streak"], 3)
        self.assertEqual(streak["total_study_days"], 5)
        self.assertTrue(streak["studied_today"])
        self.assertEqual(streak["last_study_date"], "2026-12-03")
        self.assertEqual(streak["total_sessions"], 6)
        self.assertEqual(streak["total_study_minutes"], 325.0)

    def test_streak_active_when_last_session_was_yesterday(self):
        ref = date(2026, 12, 3)
        sessions = [
            {"session_date": "2026-12-02", "duration_minutes": 60},
            {"session_date": "2026-12-01", "duration_minutes": 60},
        ]
        streak = calculate_streak_from_sessions(sessions, reference_date=ref)
        self.assertEqual(streak["current_streak"], 2)
        self.assertFalse(streak["studied_today"])

    def test_broken_streak_returns_zero_current_and_keeps_longest(self):
        ref = date(2026, 12, 3)
        sessions = [
            {"session_date": "2026-11-30", "duration_minutes": 60},
            {"session_date": "2026-11-29", "duration_minutes": 60},
            {"session_date": "2026-11-28", "duration_minutes": 60},
            {"session_date": "2026-11-27", "duration_minutes": 60},
        ]
        streak = calculate_streak_from_sessions(sessions, reference_date=ref)
        self.assertEqual(streak["current_streak"], 0)
        self.assertEqual(streak["longest_streak"], 4)
        self.assertFalse(streak["studied_today"])

    def test_analytics_streak_endpoint_uses_rpc_and_fallback(self):
        student_claims = {
            "sub": "clerk_streak_1",
            "role": "student",
        }

        mock_db = MagicMock()
        mock_db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
            {"id": "uuid-streak-1"}
        ]
        mock_db.rpc.return_value.execute.return_value.data = {
            "current_streak": 5,
            "longest_streak": 9,
            "total_study_days": 14,
            "studied_today": True,
            "last_study_date": "2026-12-03",
            "total_sessions": 20,
            "total_study_minutes": 1100.0,
        }

        with patch("routes.analytics.get_db", return_value=mock_db):
            body = run_async(get_student_streak_endpoint(user_payload=student_claims))

        self.assertTrue(body["success"])
        self.assertEqual(body["current_streak"], 5)
        self.assertEqual(body["streak_days"], 5)
        self.assertEqual(body["longest_streak"], 9)
        self.assertTrue(body["studied_today"])


class TestExamDatesNotificationJobWiring(unittest.TestCase):
    def test_detect_upcoming_exams_from_persisted_exam_dates(self):
        ref = date(2026, 12, 3)
        exam_dates = [
            {"subject": "Operating Systems", "exam_date": "2026-12-03"},  # today (0d)
            {"subject": "Computer Networks", "exam_date": "2026-12-04"},  # tomorrow (1d)
            {"subject": "DBMS", "exam_date": "2026-12-08"},  # in 5 days
            {"subject": "Algorithms", "exam_date": "2026-12-20"},  # outside 7-day window
        ]

        alerts = NotificationEngine.detect_upcoming_exams(
            user_id="uuid-1",
            plan_data={},
            tasks=[],
            exam_dates=exam_dates,
            exam_window_days=7,
            reference_date=ref,
        )

        self.assertEqual(len(alerts), 3)
        self.assertEqual(alerts[0]["title"], "Exam Today: Operating Systems")
        self.assertEqual(alerts[1]["title"], "Upcoming Exam Tomorrow: Computer Networks")
        self.assertEqual(alerts[2]["title"], "Upcoming Exam in 5 Days: DBMS")

    def test_dispatch_for_student_respects_notification_preferences(self):
        ref = date(2026, 12, 3)
        mock_db = MagicMock()

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "notifications":
                t_mock.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = []
                t_mock.insert.return_value.execute.return_value.data = []
            elif table_name == "student_profiles":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "exam_dates": [{"subject": "Operating Systems", "exam_date": "2026-12-05"}],
                        "notification_preferences": {
                            "upcoming_exam_reminders": False,
                            "weak_topic_revision_nudges": False,
                        },
                    }
                ]
            elif table_name == "study_plans":
                t_mock.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
            elif table_name == "tasks":
                t_mock.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            return t_mock

        mock_db.table.side_effect = table_side_effect

        res = NotificationEngine.dispatch_for_student(
            user_id="uuid-1",
            db=mock_db,
            dry_run=True,
            reference_date=ref,
        )
        self.assertEqual(res["exam_alerts_count"], 0)
        self.assertEqual(res["weak_topic_alerts_count"], 0)
        self.assertEqual(res["total_created"], 0)

    def test_daily_notification_job_wires_persisted_exam_dates(self):
        ref = date(2026, 12, 3)
        mock_db = MagicMock()
        inserted_batches = []

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "notifications":
                t_mock.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = []

                def capture_insert(rows):
                    inserted_batches.extend(rows)
                    exec_mock = MagicMock()
                    exec_mock.execute.return_value.data = rows
                    return exec_mock

                t_mock.insert.side_effect = capture_insert
            elif table_name == "student_profiles":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "exam_dates": [{"subject": "Software Engineering", "exam_date": "2026-12-06"}],
                        "notification_preferences": dict(DEFAULT_NOTIFICATION_PREFERENCES),
                    }
                ]
            elif table_name == "study_plans":
                t_mock.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
            elif table_name == "tasks":
                t_mock.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
            return t_mock

        mock_db.table.side_effect = table_side_effect

        res = run_daily_notification_job(
            db=mock_db,
            dry_run=False,
            user_id="uuid-student-42",
            exam_window_days=7,
            reference_date=ref,
        )

        self.assertEqual(res["exam_dates_evaluated"], 1)
        self.assertEqual(res["exam_alerts_count"], 1)
        self.assertEqual(len(inserted_batches), 1)
        self.assertEqual(inserted_batches[0]["type"], "exam")
        self.assertIn("Software Engineering", inserted_batches[0]["title"])


if __name__ == "__main__":
    unittest.main()
