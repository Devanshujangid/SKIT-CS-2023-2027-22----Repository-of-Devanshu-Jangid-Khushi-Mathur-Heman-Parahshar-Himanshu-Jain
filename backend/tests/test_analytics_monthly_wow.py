"""
Unit Tests for Monthly Study Rollups & Week-over-Week (WoW) Trend Deltas:
- services/analytics_service.py (`compute_monthly_rollups`, `compute_week_over_week_trends`, RPC + fallback)
- GET /api/v1/analytics/summary (`monthly_rollups`, `week_over_week_trends`, overview WoW deltas)
"""

from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from routes.analytics import get_student_analytics_summary
from services.analytics_service import (
    compute_monthly_rollups,
    compute_week_over_week_trends,
    get_monthly_rollups,
    get_week_over_week_trends,
)


def run_async(coroutine):
    """Executes a non-suspending FastAPI coroutine synchronously."""
    try:
        coroutine.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not finish synchronously")


class TestMonthlyRollupsAndWoWTrends(unittest.TestCase):
    def setUp(self):
        # Reference date: Thursday Dec 17, 2026
        # Current ISO week: Mon 2026-12-14 .. Sun 2026-12-20
        # Previous ISO week: Mon 2026-12-07 .. Sun 2026-12-13
        self.ref_date = date(2026, 12, 17)
        self.user_uuid = "11111111-1111-1111-1111-111111111111"
        self.student_payload = {
            "sub": "clerk_student_analytics",
            "email": "heman@skit.ac.in",
            "role": "student",
        }

    # =========================================================================
    # 1. Monthly Rollups Tests
    # =========================================================================

    def test_compute_monthly_rollups_across_months_and_sessions(self):
        tasks = [
            # November 2026: 2 tasks (1 completed 2.0h, 1 missed 1.0h) -> 3.0h planned, 2.0h actual
            {
                "id": "t-nov-1",
                "description": "Duration: 2.0 hours",
                "scheduled_date": "2026-11-10",
                "is_completed": True,
            },
            {
                "id": "t-nov-2",
                "description": "Duration: 1.0 hours",
                "scheduled_date": "2026-11-12",
                "is_completed": False,
            },
            # December 2026: 2 tasks (both completed: 1.5h + 2.5h = 4.0h)
            {
                "id": "t-dec-1",
                "description": "Duration: 1.5 hours",
                "scheduled_date": "2026-12-08",
                "is_completed": True,
            },
            {
                "id": "t-dec-2",
                "description": "Duration: 2.5 hours",
                "scheduled_date": "2026-12-15",
                "completed_at": "2026-12-15T18:00:00Z",
                "is_completed": False,  # completed via completed_at
            },
            # Old month outside 3-month window (should be excluded for months=3)
            {
                "id": "t-old",
                "description": "Duration: 2.0 hours",
                "scheduled_date": "2026-05-01",
                "is_completed": True,
            },
        ]

        sessions = [
            {"session_date": "2026-11-10", "duration_minutes": 90, "is_completed": True},
            {"session_date": "2026-12-15", "duration_minutes": 150, "ended_at": "2026-12-15T18:00:00+05:30"},
        ]

        rollups = compute_monthly_rollups(
            tasks=tasks,
            study_sessions=sessions,
            reference_date=self.ref_date,
            months=3,
        )

        self.assertEqual(len(rollups), 2)
        nov, dec = rollups[0], rollups[1]

        self.assertEqual(nov["month_key"], "2026-11")
        self.assertEqual(nov["month_label"], "Nov 2026")
        self.assertEqual(nov["total_tasks"], 2)
        self.assertEqual(nov["completed_tasks"], 1)
        self.assertEqual(nov["missed_tasks"], 1)
        self.assertEqual(nov["planned_hours"], 3.0)
        self.assertEqual(nov["actual_hours"], 2.0)
        self.assertEqual(nov["completion_rate"], 50.0)
        self.assertEqual(nov["adherence_rate"], 66.7)
        self.assertEqual(nov["study_session_hours"], 1.5)

        self.assertEqual(dec["month_key"], "2026-12")
        self.assertEqual(dec["total_tasks"], 2)
        self.assertEqual(dec["completed_tasks"], 2)
        self.assertEqual(dec["missed_tasks"], 0)
        self.assertEqual(dec["planned_hours"], 4.0)
        self.assertEqual(dec["actual_hours"], 4.0)
        self.assertEqual(dec["completion_rate"], 100.0)
        self.assertEqual(dec["study_session_hours"], 2.5)

    # =========================================================================
    # 2. Week-over-Week Trend Deltas Tests
    # =========================================================================

    def test_compute_wow_trends_upward_delta(self):
        tasks = [
            # Previous week (Dec 7 - Dec 13): 2 tasks, 1 completed (2.0h of 4.0h planned -> 50% comp/adh)
            {
                "id": "p1",
                "description": "Duration: 2.0 hours",
                "scheduled_date": "2026-12-08",
                "is_completed": True,
            },
            {
                "id": "p2",
                "description": "Duration: 2.0 hours",
                "scheduled_date": "2026-12-10",
                "is_completed": False,
            },
            # Current week (Dec 14 - Dec 20): 2 tasks, 2 completed (5.0h of 5.0h planned -> 100% comp/adh)
            {
                "id": "c1",
                "description": "Duration: 2.5 hours",
                "scheduled_date": "2026-12-14",
                "is_completed": True,
            },
            {
                "id": "c2",
                "description": "Duration: 2.5 hours",
                "scheduled_date": "2026-12-16",
                "is_completed": True,
            },
        ]

        wow = compute_week_over_week_trends(tasks=tasks, reference_date=self.ref_date)
        self.assertEqual(wow["current_week"]["week_start"], "2026-12-14")
        self.assertEqual(wow["current_week"]["week_end"], "2026-12-20")
        self.assertEqual(wow["previous_week"]["week_start"], "2026-12-07")
        self.assertEqual(wow["previous_week"]["week_end"], "2026-12-13")

        deltas = wow["deltas"]
        self.assertEqual(deltas["actual_hours_delta"], 3.0)
        self.assertEqual(deltas["actual_hours_pct_change"], 150.0)
        self.assertEqual(deltas["planned_hours_delta"], 1.0)
        self.assertEqual(deltas["completed_tasks_delta"], 1)
        self.assertEqual(deltas["completion_rate_delta"], 50.0)
        self.assertEqual(deltas["adherence_rate_delta"], 50.0)
        self.assertEqual(deltas["direction"], "up")

    def test_compute_wow_trends_downward_and_zero_baseline(self):
        # Downward trend
        down_tasks = [
            {"description": "Duration: 4.0 hours", "scheduled_date": "2026-12-09", "is_completed": True},
            {"description": "Duration: 2.0 hours", "scheduled_date": "2026-12-15", "is_completed": True},
        ]
        wow_down = compute_week_over_week_trends(tasks=down_tasks, reference_date=self.ref_date)
        self.assertEqual(wow_down["deltas"]["actual_hours_delta"], -2.0)
        self.assertEqual(wow_down["deltas"]["actual_hours_pct_change"], -50.0)
        self.assertEqual(wow_down["deltas"]["direction"], "down")

        # Zero previous week baseline with current week activity
        cold_start_tasks = [
            {"description": "Duration: 3.0 hours", "scheduled_date": "2026-12-16", "is_completed": True},
        ]
        wow_cold = compute_week_over_week_trends(tasks=cold_start_tasks, reference_date=self.ref_date)
        self.assertEqual(wow_cold["deltas"]["actual_hours_delta"], 3.0)
        self.assertEqual(wow_cold["deltas"]["actual_hours_pct_change"], 100.0)
        self.assertEqual(wow_cold["deltas"]["direction"], "up")

    # =========================================================================
    # 3. RPC Helpers & GET /api/v1/analytics/summary Integration Tests
    # =========================================================================

    def test_rpc_helpers_prefer_valid_rpc_and_fallback_cleanly(self):
        mock_db = MagicMock()
        mock_db.rpc.return_value.execute.return_value.data = [
            {"month_key": "2026-12", "month_label": "Dec 2026", "actual_hours": 12.0}
        ]
        res_monthly = get_monthly_rollups(mock_db, self.user_uuid, tasks=[], months=6)
        self.assertEqual(len(res_monthly), 1)
        self.assertEqual(res_monthly[0]["month_key"], "2026-12")

        mock_db.rpc.return_value.execute.return_value.data = {
            "current_week": {"actual_hours": 8.0},
            "previous_week": {"actual_hours": 4.0},
            "deltas": {"actual_hours_delta": 4.0, "direction": "up"},
        }
        res_wow = get_week_over_week_trends(mock_db, self.user_uuid, tasks=[])
        self.assertEqual(res_wow["deltas"]["direction"], "up")

    @patch("routes.analytics.get_db")
    def test_analytics_summary_endpoint_includes_monthly_and_wow(self, mock_get_db):
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db
        mock_db.rpc.side_effect = Exception("Use Python fallback")

        today = date.today()
        prev_week_day = date.fromordinal(today.toordinal() - today.weekday() - 3)
        curr_week_day = date.fromordinal(today.toordinal() - today.weekday())

        sample_tasks = [
            {
                "id": "t-prev",
                "title": "Operating Systems: Threads",
                "description": "Duration: 1.5 hours",
                "scheduled_date": prev_week_day.isoformat(),
                "is_completed": True,
                "completed_at": f"{prev_week_day.isoformat()}T12:00:00Z",
                "created_at": f"{prev_week_day.isoformat()}T09:00:00Z",
            },
            {
                "id": "t-curr",
                "title": "DBMS: Indexing",
                "description": "Duration: 3.0 hours",
                "scheduled_date": curr_week_day.isoformat(),
                "is_completed": True,
                "completed_at": f"{curr_week_day.isoformat()}T14:00:00Z",
                "created_at": f"{curr_week_day.isoformat()}T09:00:00Z",
            },
        ]

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "users":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {"id": self.user_uuid, "email": "heman@skit.ac.in", "clerk_id": "clerk_student_analytics", "role": "student"}
                ]
            elif table_name == "tasks":
                t_mock.select.return_value.eq.return_value.execute.return_value.data = sample_tasks
            elif table_name == "study_sessions":
                t_mock.select.return_value.eq.return_value.execute.return_value.data = [
                    {"session_date": curr_week_day.isoformat(), "duration_minutes": 180, "is_completed": True}
                ]
            elif table_name == "study_plans":
                t_mock.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = []
            return t_mock

        mock_db.table.side_effect = table_side_effect

        res = run_async(get_student_analytics_summary(months=6, user_payload=self.student_payload))
        self.assertTrue(res["success"])
        self.assertIn("monthly_rollups", res)
        self.assertIn("week_over_week_trends", res)
        self.assertGreaterEqual(len(res["monthly_rollups"]), 1)

        wow = res["week_over_week_trends"]
        self.assertEqual(wow["previous_week"]["actual_hours"], 1.5)
        self.assertEqual(wow["current_week"]["actual_hours"], 3.0)
        self.assertEqual(wow["deltas"]["actual_hours_delta"], 1.5)
        self.assertEqual(wow["deltas"]["direction"], "up")

        self.assertEqual(res["overview"]["wow_actual_hours_delta"], 1.5)
        self.assertEqual(res["overview"]["wow_trend_direction"], "up")

    @patch("routes.analytics.get_db")
    def test_analytics_summary_unknown_user_returns_empty_rollups(self, mock_get_db):
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db
        mock_db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

        res = run_async(get_student_analytics_summary(months=6, user_payload=self.student_payload))
        self.assertTrue(res["success"])
        self.assertEqual(res["monthly_rollups"], [])
        self.assertEqual(res["week_over_week_trends"]["deltas"]["direction"], "flat")
        self.assertEqual(res["overview"]["wow_actual_hours_delta"], 0.0)


if __name__ == "__main__":
    unittest.main()
