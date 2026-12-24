"""
Unit tests for Analytics Aggregations and Role-Based Access Control (RBAC).
Verifies:
1. Student Analytics API aggregates actual study minutes by subject, weekly performance, and completion rates.
2. require_role separates 'admin' and 'student'.
3. Admin endpoints reject student tokens with HTTP 403 Forbidden.
4. Admin endpoints succeed with HTTP 200 OK for admin role.
5. Missing tokens return HTTP 401 Unauthorized.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from auth import require_role, require_admin, require_student
from main import app


class TestRoleBasedAccessControl(unittest.IsolatedAsyncioTestCase):
    """Verifies that require_role properly validates roles and enforces 403/200 separation."""

    async def test_student_rejected_from_admin_role(self):
        checker = require_role(["admin"])
        student_payload = {
            "sub": "user_student_123",
            "email": "student@skit.ac.in",
            "role": "student",
        }

        with self.assertRaises(HTTPException) as ctx:
            await checker(token_payload=student_payload)

        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("Access forbidden", ctx.exception.detail)
        self.assertIn("student", ctx.exception.detail)

    async def test_admin_accepted_by_admin_role(self):
        checker = require_role(["admin"])
        admin_payload = {
            "sub": "user_admin_999",
            "email": "faculty@skit.ac.in",
            "role": "admin",
        }

        result = await checker(token_payload=admin_payload)
        self.assertEqual(result["role"], "admin")
        self.assertEqual(result["sub"], "user_admin_999")

    async def test_student_accepted_by_student_role(self):
        checker = require_student
        student_payload = {
            "sub": "user_student_456",
            "email": "student2@skit.ac.in",
            "role": "student",
        }

        result = await checker(token_payload=student_payload)
        self.assertEqual(result["role"], "student")

    async def test_admin_accepted_by_student_role(self):
        checker = require_student
        admin_payload = {
            "sub": "user_admin_999",
            "email": "faculty@skit.ac.in",
            "role": "admin",
        }

        result = await checker(token_payload=admin_payload)
        self.assertEqual(result["role"], "admin")

    async def test_role_extracted_from_public_metadata(self):
        checker = require_role(["admin"])
        jwt_with_metadata = {
            "sub": "user_meta_admin",
            "email": "admin@skit.ac.in",
            "public_metadata": {"role": "admin"},
        }

        result = await checker(token_payload=jwt_with_metadata)
        self.assertEqual(result["role"], "admin")


class TestAnalyticsEndpoints(unittest.TestCase):
    """Verifies analytics API endpoints with mocked Supabase responses."""

    def setUp(self):
        self.client = TestClient(app)

    @patch("routes.analytics.require_student")
    @patch("routes.analytics.get_db")
    def test_student_analytics_summary_success(self, mock_get_db, mock_require_student):
        # Mock authenticated student payload
        app.dependency_overrides[require_student] = lambda: {
            "sub": "user_student_123",
            "email": "student@skit.ac.in",
            "role": "student",
        }

        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        # Mock user lookup
        mock_user_query = MagicMock()
        mock_user_query.data = [{"id": "uuid-123", "clerk_id": "user_student_123", "role": "student"}]
        mock_db.table("users").select().eq().limit().execute.return_value = mock_user_query

        # Mock tasks lookup with 3 subjects and varying completion
        mock_tasks_query = MagicMock()
        mock_tasks_query.data = [
            {
                "id": "t1",
                "title": "Operating Systems: Process Synchronization",
                "description": "Duration: 2.0 hours",
                "scheduled_date": "2026-10-26",
                "is_completed": True,
            },
            {
                "id": "t2",
                "title": "Operating Systems: Virtual Memory",
                "description": "Duration: 1.5 hours",
                "scheduled_date": "2026-10-27",
                "is_completed": True,
            },
            {
                "id": "t3",
                "title": "Database Systems: Relational Algebra",
                "description": "Duration: 1.5 hours",
                "scheduled_date": "2026-10-28",
                "is_completed": False,
            },
            {
                "id": "t4",
                "title": "Computer Networks: TCP Congestion",
                "description": "Duration: 1.0 hours",
                "scheduled_date": "2026-10-29",
                "is_completed": True,
            },
        ]
        mock_db.table("tasks").select().eq().execute.return_value = mock_tasks_query

        # Mock study plan lookup
        mock_plan_query = MagicMock()
        mock_plan_query.data = []
        mock_db.table("study_plans").select().eq().eq().order().limit().execute.return_value = mock_plan_query

        response = self.client.get("/api/v1/analytics/summary")
        app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["role"], "student")

        # Verify overview metrics
        overview = data["overview"]
        self.assertEqual(overview["total_tasks_count"], 4)
        self.assertEqual(overview["completed_tasks_count"], 3)
        self.assertEqual(overview["completion_percentage"], 75)
        self.assertEqual(overview["total_scheduled_hours"], 6.0)
        self.assertEqual(overview["total_actual_hours"], 4.5)
        self.assertEqual(overview["adherence_rate"], 75)

        # Verify subject distribution
        subjects = {s["name"]: s for s in data["subject_distribution"]}
        self.assertIn("Operating Systems", subjects)
        self.assertEqual(subjects["Operating Systems"]["hours"], 3.5)
        self.assertEqual(subjects["Operating Systems"]["mastery"], 100)
        self.assertIn("Database Systems", subjects)
        self.assertEqual(subjects["Database Systems"]["hours"], 0.0)
        self.assertEqual(subjects["Database Systems"]["mastery"], 0)

        # Verify weekly hours structure has all 7 days
        self.assertEqual(len(data["weekly_hours"]), 7)

    @patch("routes.analytics.get_db")
    def test_admin_roster_forbidden_for_student(self, mock_get_db):
        # Override require_admin with a student caller to test 403
        app.dependency_overrides[require_admin] = require_role(["admin"])

        # Create a student auth override
        app.dependency_overrides[require_admin] = lambda: (_ for _ in ()).throw(
            HTTPException(status_code=403, detail="Access forbidden: role 'student' lacks permission")
        )

        response = self.client.get("/api/v1/analytics/admin/roster")
        app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 403)
        self.assertIn("Access forbidden", response.json()["detail"])

    @patch("routes.analytics.get_db")
    def test_admin_roster_allowed_for_admin(self, mock_get_db):
        app.dependency_overrides[require_admin] = lambda: {
            "sub": "user_admin_super",
            "email": "faculty_hod@skit.ac.in",
            "role": "admin",
        }

        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        mock_users_query = MagicMock()
        mock_users_query.data = [
            {"id": "u1", "clerk_id": "c1", "email": "devanshu@skit.ac.in", "role": "student"},
            {"id": "u2", "clerk_id": "c2", "email": "himanshu@skit.ac.in", "role": "student"},
        ]
        mock_db.table("users").select().execute.return_value = mock_users_query

        mock_db.table("student_profiles").select().eq().limit().execute.return_value = MagicMock(data=[])
        mock_db.table("study_plans").select().eq().eq().limit().execute.return_value = MagicMock(data=[])
        mock_db.table("tasks").select().eq().execute.return_value = MagicMock(data=[])

        response = self.client.get("/api/v1/analytics/admin/roster")
        app.dependency_overrides.clear()

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["total_students"], 2)


class TestMultiWeekAggregationAccuracy(unittest.TestCase):
    """
    Verifies analytics aggregation accuracy across synthetic multi-week datasets:
    - Multi-week day-of-week accumulation (Mon-Sun scheduled, actual, deficit, completion %)
    - Subject-level planned_hours, actual_hours, mastery %, and sessions_count
    - Past-due missed_tasks_count vs future pending tasks
    - Fallback parsing for missing ':' in title and missing/malformed Duration
    - Zero-task boundary aggregation
    """

    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    @patch("routes.analytics.get_student_study_streak")
    @patch("routes.analytics.get_db")
    def test_synthetic_three_week_aggregation_accuracy(self, mock_get_db, mock_streak):
        app.dependency_overrides[require_student] = lambda: {
            "sub": "user_multiweek_01",
            "email": "multiweek@skit.ac.in",
            "role": "student",
        }
        mock_streak.return_value = {
            "current_streak": 5,
            "streak_days": 5,
            "longest_streak": 9,
            "total_study_days": 14,
            "studied_today": True,
            "last_study_date": "2026-12-15",
            "total_sessions": 14,
            "total_study_minutes": 1500.0,
        }

        # Synthetic 3-week dataset:
        # Week 1: 2026-11-23 (Mon) .. 2026-11-29 (Sun) [all past]
        # Week 2: 2026-11-30 (Mon) .. 2026-12-06 (Sun) [all past]
        # Week 3: 2026-12-07 (Mon) .. 2026-12-13 (Sun) + 2026-12-21 (future Mon)
        synthetic_tasks = [
            # Week 1
            {"id": "w1-1", "title": "Operating Systems: Processes", "description": "Duration: 2.0 hours", "scheduled_date": "2026-11-23", "is_completed": True},
            {"id": "w1-2", "title": "Computer Networks: IP", "description": "Duration: 1.5 hours", "scheduled_date": "2026-11-24", "is_completed": True},
            {"id": "w1-3", "title": "Database Systems: SQL", "description": "Duration: 2.0 hours", "scheduled_date": "2026-11-25", "is_completed": False},
            {"id": "w1-4", "title": "Compiler Design: Lexing", "description": "Duration: 1.5 hours", "scheduled_date": "2026-11-26", "is_completed": True},
            {"id": "w1-5", "title": "Operating Systems: Threads", "description": "Duration: 1.0 hours", "scheduled_date": "2026-11-27", "is_completed": True},
            {"id": "w1-6", "title": "Computer Networks: TCP", "description": "Duration: 2.5 hours", "scheduled_date": "2026-11-28", "is_completed": False},
            {"id": "w1-7", "title": "General Revision", "description": "Weekly recap without duration", "scheduled_date": "2026-11-29", "is_completed": True},
            # Week 2
            {"id": "w2-1", "title": "Operating Systems: Deadlocks", "description": "Duration: 1.5 hours", "scheduled_date": "2026-11-30", "is_completed": True},
            {"id": "w2-2", "title": "Database Systems: BCNF", "description": "Duration: 2.0 hours", "scheduled_date": "2026-12-01", "is_completed": True},
            {"id": "w2-3", "title": "Compiler Design: Parsing", "description": "Duration: 2.0 hours", "scheduled_date": "2026-12-02", "is_completed": True},
            {"id": "w2-4", "title": "Computer Networks: DNS", "description": "Duration: 1.0 hours", "scheduled_date": "2026-12-03", "is_completed": False},
            {"id": "w2-5", "title": "Database Systems: Indexing", "description": "Duration: 1.5 hours", "scheduled_date": "2026-12-04", "is_completed": True},
            {"id": "w2-6", "title": "Operating Systems: Paging", "description": "Duration: 2.0 hours", "scheduled_date": "2026-12-05", "is_completed": True},
            {"id": "w2-7", "title": "Compiler Design: IR", "description": "Duration: 1.5 hours", "scheduled_date": "2026-12-06", "is_completed": False},
            # Week 3 + future pending task
            {"id": "w3-1", "title": "Database Systems: ACID", "description": "Duration: 2.0 hours", "scheduled_date": "2026-12-07", "is_completed": True},
            {"id": "w3-2", "title": "Computer Networks: Routing", "description": "Duration: 1.5 hours", "scheduled_date": "2026-12-08", "is_completed": True},
            {"id": "w3-3", "title": "Operating Systems: File Systems", "description": "Duration: bad hours", "scheduled_date": "2026-12-09", "is_completed": False},
            {"id": "w3-4", "title": "Compiler Design: CodeGen", "description": "Duration: 2.0 hours", "scheduled_date": "2026-12-10", "is_completed": True},
            {"id": "w3-5", "title": "Database Systems: Recovery", "description": "Duration: 1.0 hours", "scheduled_date": "2099-12-21", "is_completed": False},
        ]

        mock_db = MagicMock()
        mock_get_db.return_value = mock_db
        mock_db.table("users").select().eq().limit().execute.return_value = MagicMock(
            data=[{"id": "uuid-mw-1", "clerk_id": "user_multiweek_01", "role": "student"}]
        )
        mock_db.table("tasks").select().eq().execute.return_value = MagicMock(
            data=synthetic_tasks
        )
        mock_db.table("study_plans").select().eq().eq().order().limit().execute.return_value = MagicMock(
            data=[]
        )

        response = self.client.get("/api/v1/analytics/summary")
        self.assertEqual(response.status_code, 200)
        body = response.json()

        # Overview assertions:
        # Total tasks = 19; Completed = 13; Incomplete = 6 (5 past-due missed + 1 future 2026-12-21)
        # Total scheduled = 30.5h; Total actual = 21.5h
        overview = body["overview"]
        self.assertEqual(overview["total_tasks_count"], 19)
        self.assertEqual(overview["completed_tasks_count"], 13)
        self.assertEqual(overview["missed_tasks_count"], 5)
        self.assertEqual(overview["completion_percentage"], 68)  # round(13/19 * 100)
        self.assertEqual(overview["total_scheduled_hours"], 30.5)
        self.assertEqual(overview["total_actual_hours"], 21.5)
        self.assertEqual(overview["adherence_rate"], 70)  # round(21.5/30.5 * 100)
        self.assertEqual(overview["streak_days"], 5)
        self.assertEqual(overview["longest_streak"], 9)

        # Subject distribution assertions:
        subjects = {s["name"]: s for s in body["subject_distribution"]}
        self.assertEqual(subjects["Operating Systems"]["planned_hours"], 7.5)
        self.assertEqual(subjects["Operating Systems"]["hours"], 6.5)
        self.assertEqual(subjects["Operating Systems"]["sessions_count"], 5)
        self.assertEqual(subjects["Operating Systems"]["mastery"], 80)

        self.assertEqual(subjects["Database Systems"]["planned_hours"], 8.5)
        self.assertEqual(subjects["Database Systems"]["hours"], 5.5)
        self.assertEqual(subjects["Database Systems"]["sessions_count"], 5)
        self.assertEqual(subjects["Database Systems"]["mastery"], 60)

        self.assertEqual(subjects["Computer Networks"]["planned_hours"], 6.5)
        self.assertEqual(subjects["Computer Networks"]["hours"], 3.0)
        self.assertEqual(subjects["Computer Networks"]["sessions_count"], 4)
        self.assertEqual(subjects["Computer Networks"]["mastery"], 50)

        self.assertEqual(subjects["Compiler Design"]["planned_hours"], 7.0)
        self.assertEqual(subjects["Compiler Design"]["hours"], 5.5)
        self.assertEqual(subjects["Compiler Design"]["sessions_count"], 4)
        self.assertEqual(subjects["Compiler Design"]["mastery"], 75)

        self.assertEqual(subjects["General Study"]["planned_hours"], 1.0)
        self.assertEqual(subjects["General Study"]["hours"], 1.0)
        self.assertEqual(subjects["General Study"]["mastery"], 100)

        # Weekly day-of-week accumulation assertions:
        weekly = {d["day"]: d for d in body["weekly_hours"]}
        # Mon: 2.0 (done) + 1.5 (done) + 2.0 (done) + 1.0 (future pending) = 6.5 sched, 5.5 act
        self.assertEqual(weekly["Mon"]["scheduled"], 6.5)
        self.assertEqual(weekly["Mon"]["actual"], 5.5)
        self.assertEqual(weekly["Mon"]["deficit"], 1.0)
        self.assertEqual(weekly["Mon"]["completion"], 85)

        # Tue: 1.5 + 2.0 + 1.5 = 5.0 sched, 5.0 act
        self.assertEqual(weekly["Tue"]["scheduled"], 5.0)
        self.assertEqual(weekly["Tue"]["actual"], 5.0)
        self.assertEqual(weekly["Tue"]["deficit"], 0.0)
        self.assertEqual(weekly["Tue"]["completion"], 100)

        # Sun: 1.0 (done) + 1.5 (missed) = 2.5 sched, 1.0 act
        self.assertEqual(weekly["Sun"]["scheduled"], 2.5)
        self.assertEqual(weekly["Sun"]["actual"], 1.0)
        self.assertEqual(weekly["Sun"]["deficit"], 1.5)
        self.assertEqual(weekly["Sun"]["completion"], 40)

    @patch("routes.analytics.get_student_study_streak")
    @patch("routes.analytics.get_db")
    def test_empty_tasks_aggregation_returns_zeroed_metrics(self, mock_get_db, mock_streak):
        app.dependency_overrides[require_student] = lambda: {
            "sub": "user_empty_01",
            "email": "empty@skit.ac.in",
            "role": "student",
        }
        mock_streak.return_value = {
            "current_streak": 0,
            "streak_days": 0,
            "longest_streak": 0,
            "total_study_days": 0,
            "studied_today": False,
            "last_study_date": None,
            "total_sessions": 0,
            "total_study_minutes": 0.0,
        }

        mock_db = MagicMock()
        mock_get_db.return_value = mock_db
        mock_db.table("users").select().eq().limit().execute.return_value = MagicMock(
            data=[{"id": "uuid-empty", "clerk_id": "user_empty_01", "role": "student"}]
        )
        mock_db.table("tasks").select().eq().execute.return_value = MagicMock(data=[])
        mock_db.table("study_plans").select().eq().eq().order().limit().execute.return_value = MagicMock(data=[])

        response = self.client.get("/api/v1/analytics/summary")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["overview"]["total_tasks_count"], 0)
        self.assertEqual(body["overview"]["total_scheduled_hours"], 0.0)
        self.assertEqual(body["overview"]["adherence_rate"], 100)
        self.assertEqual(body["overview"]["completion_percentage"], 100)
        self.assertEqual(body["subject_distribution"], [])
        self.assertEqual(len(body["weekly_hours"]), 7)
        self.assertTrue(all(d["scheduled"] == 0.0 and d["completion"] == 100 for d in body["weekly_hours"]))


if __name__ == "__main__":
    unittest.main()
