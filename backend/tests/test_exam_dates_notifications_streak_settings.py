"""
Unit tests for:
1. Exam Dates & Notification Preferences Pydantic Schemas.
2. Deterministic Study Streak Calculation Service.
3. Settings Updates (consolidated payloads & profile hours re-evaluation).
"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pydantic import ValidationError

from schemas.settings import (
    AcademicGoalsUpdateSchema,
    ExamDateItemSchema,
    ExamDatesUpdateSchema,
    NotificationPreferencesSchema,
    NotificationPreferencesUpdateSchema,
    NotificationSettingsSchema,
    SettingsResponseSchema,
    SettingsUpdateRequest,
    StudyHoursUpdateSchema,
)
from services.profile_service import (
    evaluate_profile_hours_update,
    update_student_profile_with_reevaluation,
)
from services.streak_service import (
    DailyStudyLog,
    StreakCalculationResult,
    calculate_study_streak,
)


# ==============================================================================
# 1. Exam Dates Pydantic Schema Tests
# ==============================================================================


class TestExamDatesSchemas(unittest.TestCase):
    def test_valid_exam_date_item_and_topic_normalization(self):
        item = ExamDateItemSchema(
            subject_name="  Operating Systems  ",
            exam_date=date(2026, 12, 18),
            exam_type="final",
            weightage_percentage=60.0,
            target_score="A+",
            syllabus_topics="Deadlocks, Virtual Memory, File Systems",
            reminder_days_before=10,
        )
        self.assertEqual(item.subject_name, "Operating Systems")
        self.assertEqual(item.exam_type, "final")
        self.assertEqual(
            item.syllabus_topics,
            ["Deadlocks", "Virtual Memory", "File Systems"],
        )
        self.assertEqual(item.reminder_days_before, 10)

    def test_invalid_exam_type_or_weightage_fails(self):
        with self.assertRaises(ValidationError):
            ExamDateItemSchema(
                subject_name="Computer Networks",
                exam_date=date(2026, 12, 20),
                exam_type="oral_viva",
            )
        with self.assertRaises(ValidationError):
            ExamDateItemSchema(
                subject_name="Computer Networks",
                exam_date=date(2026, 12, 20),
                weightage_percentage=120.0,
            )

    def test_exam_dates_update_rejects_duplicates(self):
        with self.assertRaises(ValidationError) as ctx:
            ExamDatesUpdateSchema(
                exams=[
                    ExamDateItemSchema(
                        subject_name="Operating Systems",
                        exam_date=date(2026, 12, 18),
                        exam_type="final",
                    ),
                    ExamDateItemSchema(
                        subject_name="operating systems",
                        exam_date=date(2026, 12, 18),
                        exam_type="final",
                    ),
                ]
            )
        self.assertIn("Duplicate exam entry", str(ctx.exception))

    def test_exam_dates_allows_different_exam_types_same_day(self):
        batch = ExamDatesUpdateSchema(
            exams=[
                ExamDateItemSchema(
                    subject_name="Database Systems",
                    exam_date=date(2026, 12, 18),
                    exam_type="quiz",
                ),
                ExamDateItemSchema(
                    subject_name="Database Systems",
                    exam_date=date(2026, 12, 18),
                    exam_type="practical",
                ),
            ],
            auto_prioritize_upcoming=True,
            exam_crunch_mode_days=14,
        )
        self.assertEqual(len(batch.exams), 2)
        self.assertTrue(batch.auto_prioritize_upcoming)


# ==============================================================================
# 2. Notification Preferences Pydantic Schema Tests
# ==============================================================================


class TestNotificationPreferencesSchemas(unittest.TestCase):
    def test_valid_notification_preferences_with_quiet_hours(self):
        prefs = NotificationPreferencesSchema(
            daily_digest=True,
            missed_session_alerts=True,
            email_notifications=True,
            in_app_notifications=True,
            push_notifications=True,
            exam_countdown_alerts=True,
            streak_risk_alerts=True,
            leaderboard_rank_alerts=True,
            lead_time_minutes=30,
            digest_time="07:30",
            quiet_hours_start="22:30",
            quiet_hours_end="06:30",
        )
        self.assertEqual(prefs.digest_time, "07:30")
        self.assertEqual(prefs.quiet_hours_start, "22:30")
        self.assertEqual(prefs.quiet_hours_end, "06:30")
        self.assertTrue(prefs.streak_risk_alerts)

    def test_quiet_hours_must_be_paired_and_distinct(self):
        with self.assertRaises(ValidationError):
            NotificationPreferencesSchema(quiet_hours_start="22:00")

        with self.assertRaises(ValidationError) as ctx:
            NotificationPreferencesSchema(
                quiet_hours_start="23:00",
                quiet_hours_end="23:00",
            )
        self.assertIn("cannot be identical", str(ctx.exception))

    def test_invalid_time_format_or_lead_time_rejected(self):
        with self.assertRaises(ValidationError):
            NotificationPreferencesSchema(digest_time="25:00")
        with self.assertRaises(ValidationError):
            NotificationPreferencesSchema(lead_time_minutes=180)

    def test_partial_notification_preferences_update(self):
        partial = NotificationPreferencesUpdateSchema(
            streak_risk_alerts=False,
            lead_time_minutes=20,
        )
        self.assertFalse(partial.streak_risk_alerts)
        self.assertEqual(partial.lead_time_minutes, 20)
        self.assertIsNone(partial.daily_digest)

        with self.assertRaises(ValidationError):
            NotificationPreferencesUpdateSchema()


# ==============================================================================
# 3. Streak Calculation Unit Tests
# ==============================================================================


class TestStreakCalculation(unittest.TestCase):
    def setUp(self):
        self.ref_date = date(2026, 12, 8)

    def test_empty_logs_return_zero_streak(self):
        result = calculate_study_streak([], reference_date=self.ref_date)
        self.assertIsInstance(result, StreakCalculationResult)
        self.assertEqual(result.current_streak, 0)
        self.assertEqual(result.longest_streak, 0)
        self.assertFalse(result.streak_active_today)
        self.assertFalse(result.at_risk)
        self.assertIsNone(result.last_active_date)

    def test_consecutive_days_ending_today(self):
        logs = [
            DailyStudyLog(self.ref_date - timedelta(days=3), studied_hours=1.5, completed_tasks=2),
            DailyStudyLog(self.ref_date - timedelta(days=2), studied_hours=2.0, completed_tasks=1),
            DailyStudyLog(self.ref_date - timedelta(days=1), studied_hours=1.0, completed_tasks=1),
            DailyStudyLog(self.ref_date, studied_hours=0.75, completed_tasks=1),
        ]
        result = calculate_study_streak(logs, reference_date=self.ref_date, min_daily_hours=0.5)
        self.assertEqual(result.current_streak, 4)
        self.assertEqual(result.longest_streak, 4)
        self.assertTrue(result.streak_active_today)
        self.assertFalse(result.at_risk)
        self.assertEqual(result.last_active_date, "2026-12-08")

    def test_grace_window_when_today_not_logged_yet_marks_at_risk(self):
        logs = [
            {"activity_date": "2026-12-05T18:00:00Z", "studied_hours": 1.0, "completed_tasks": 1},
            {"activity_date": "2026-12-06T19:00:00Z", "studied_hours": 1.5, "completed_tasks": 2},
            {"activity_date": "2026-12-07T20:00:00Z", "studied_hours": 2.0, "completed_tasks": 1},
        ]
        result = calculate_study_streak(logs, reference_date=self.ref_date)
        self.assertEqual(result.current_streak, 3)
        self.assertEqual(result.longest_streak, 3)
        self.assertFalse(result.streak_active_today)
        self.assertTrue(result.at_risk)

    def test_gap_breaks_current_streak_but_preserves_longest_streak(self):
        logs = [
            # Earlier 5-day streak: Nov 25..29
            DailyStudyLog(date(2026, 11, 25), 1.0),
            DailyStudyLog(date(2026, 11, 26), 1.0),
            DailyStudyLog(date(2026, 11, 27), 1.0),
            DailyStudyLog(date(2026, 11, 28), 1.0),
            DailyStudyLog(date(2026, 11, 29), 1.0),
            # Gap, then 2-day current streak: Dec 7..8
            DailyStudyLog(date(2026, 12, 7), 1.0),
            DailyStudyLog(date(2026, 12, 8), 1.0),
        ]
        result = calculate_study_streak(logs, reference_date=self.ref_date)
        self.assertEqual(result.current_streak, 2)
        self.assertEqual(result.longest_streak, 5)
        self.assertEqual(result.total_qualifying_days, 7)

    def test_same_day_sessions_aggregate_and_future_logs_ignored(self):
        logs = [
            # Two 0.3h sessions on Dec 7 sum to 0.6h >= 0.5h threshold
            {"date": "2026-12-07", "hours": 0.3, "completed_tasks": 0},
            {"date": "2026-12-07", "hours": 0.3, "completed_tasks": 1},
            # Insufficient 0.25h on Dec 8 -> does not qualify
            {"date": "2026-12-08", "hours": 0.25, "completed_tasks": 1},
            # Future log should be ignored
            {"date": "2026-12-10", "hours": 3.0, "completed_tasks": 3},
        ]
        result = calculate_study_streak(
            logs,
            reference_date=self.ref_date,
            min_daily_hours=0.5,
            require_completed_task=True,
        )
        self.assertEqual(result.current_streak, 1)
        self.assertEqual(result.qualifying_dates, ["2026-12-07"])
        self.assertTrue(result.at_risk)

    def test_negative_min_daily_hours_raises_value_error(self):
        with self.assertRaises(ValueError):
            calculate_study_streak([], reference_date=self.ref_date, min_daily_hours=-0.5)


# ==============================================================================
# 4. Settings Updates Unit Tests
# ==============================================================================


class TestSettingsUpdates(unittest.TestCase):
    def test_consolidated_settings_update_with_exam_dates_and_notifications(self):
        req = SettingsUpdateRequest(
            study_hours=StudyHoursUpdateSchema(
                study_hours_per_day=5.0,
                max_consecutive_hours=2.5,
            ),
            academic_goals=AcademicGoalsUpdateSchema(
                goals=["Score 9.0+ CGPA", "Crack GATE CS"],
                semester=7,
                target_cgpa=9.1,
            ),
            notifications=NotificationSettingsSchema(
                daily_digest=True,
                exam_countdown_alerts=True,
                streak_risk_alerts=True,
                lead_time_minutes=20,
                quiet_hours_start="23:00",
                quiet_hours_end="06:00",
            ),
            exam_dates=ExamDatesUpdateSchema(
                exams=[
                    ExamDateItemSchema(
                        subject_name="Compiler Design",
                        exam_date=date(2026, 12, 22),
                        exam_type="final",
                    )
                ]
            ),
        )
        self.assertEqual(req.study_hours.study_hours_per_day, 5.0)
        self.assertEqual(req.exam_dates.exams[0].subject_name, "Compiler Design")
        self.assertEqual(req.notifications.quiet_hours_start, "23:00")

        resp = SettingsResponseSchema(
            success=True,
            updated_fields=["study_hours", "academic_goals", "notifications", "exam_dates"],
            data={"exam_count": len(req.exam_dates.exams)},
        )
        self.assertTrue(resp.success)
        self.assertIn("exam_dates", resp.updated_fields)

    def test_profile_hours_reduction_triggers_reevaluation_and_persists(self):
        mock_db = MagicMock()

        # Existing profile had 6.0h/day; active plan has 5.5h on Monday
        existing_profile_res = MagicMock()
        existing_profile_res.data = [{"study_hours_per_day": 6.0}]

        active_plan_res = MagicMock()
        active_plan_res.data = [
            {
                "id": "plan-uuid-101",
                "plan_data": {
                    "weekly_schedule": [
                        {
                            "day": "Monday",
                            "total_hours": 5.5,
                            "sessions": [
                                {"subject": "Operating Systems", "duration_hours": 3.0},
                                {"subject": "Computer Networks", "duration_hours": 2.5},
                            ],
                        },
                        {
                            "day": "Tuesday",
                            "total_hours": 3.0,
                            "sessions": [
                                {"subject": "DBMS", "duration_hours": 3.0},
                            ],
                        },
                    ]
                },
            }
        ]

        upsert_profile_res = MagicMock()
        upsert_profile_res.data = [{"user_id": "user-1", "study_hours_per_day": 4.0}]

        update_plan_res = MagicMock()
        update_plan_res.data = [{"id": "plan-uuid-101"}]

        profiles_table = MagicMock()
        profiles_table.select.return_value.eq.return_value.limit.return_value.execute.return_value = existing_profile_res
        profiles_table.upsert.return_value.execute.return_value = upsert_profile_res

        plans_table = MagicMock()
        plans_table.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value = active_plan_res
        plans_table.update.return_value.eq.return_value.execute.return_value = update_plan_res

        mock_db.table.side_effect = lambda name: (
            profiles_table if name == "student_profiles" else plans_table
        )

        outcome = update_student_profile_with_reevaluation(
            db=mock_db,
            user_id="user-1",
            new_study_hours=4.0,
            semester=7,
            goals=["GATE CS 2027"],
            subjects=["Operating Systems", "Computer Networks", "DBMS"],
        )

        reeval = outcome["schedule_reevaluation"]
        self.assertTrue(reeval["schedule_reevaluation_required"])
        self.assertTrue(reeval["hours_reduced"])
        self.assertEqual(reeval["previous_hours"], 6.0)
        self.assertEqual(reeval["new_hours"], 4.0)
        self.assertEqual(reeval["reduction_hours"], 2.0)
        self.assertEqual(len(reeval["overloaded_days"]), 1)
        self.assertEqual(reeval["overloaded_days"][0]["day"], "Monday")
        self.assertEqual(reeval["overloaded_days"][0]["overflow_hours"], 1.5)
        plans_table.update.assert_called_once()

    def test_profile_hours_increase_does_not_flag_reevaluation(self):
        reeval = evaluate_profile_hours_update(
            new_hours=6.0,
            previous_hours=4.0,
            weekly_schedule=[
                {"day": "Monday", "total_hours": 4.0, "sessions": []},
            ],
        )
        self.assertFalse(reeval.schedule_reevaluation_required)
        self.assertFalse(reeval.hours_reduced)
        self.assertEqual(reeval.overloaded_days, [])


if __name__ == "__main__":
    unittest.main()
