"""
Integration Tests for Resource Search & Student Progress Tracking.

Tests end-to-end FastAPI router behavior via TestClient for:
1. Resource Search & Discovery:
   - GET /api/v1/resources/search (TF-IDF ranked search, whitespace validation, auth guard)
   - GET /api/v1/resources (category/subject filtering on active learning_resources)
   - GET /api/v1/recommendations (personalized course recommendations)
2. Progress Tracking:
   - PATCH /api/v1/tasks/{id}/status (task completion & ownership isolation)
   - POST /api/v1/tasks/{id}/session (study session duration & timezone validation)
   - GET /api/v1/analytics/summary (aggregated hours, adherence rate, subject breakdown)
   - PATCH /api/v1/analytics/goal-status (persisting student goal status)
"""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from auth import require_student, verify_clerk_token
from main import app


class TestResourceSearchIntegration(unittest.TestCase):
    """Integration tests for /api/v1/resources and /api/v1/recommendations."""

    def setUp(self):
        app.dependency_overrides[verify_clerk_token] = lambda: {
            "sub": "clerk_student_res_01",
            "email": "student@skit.ac.in",
            "role": "student",
        }
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    @patch("routes.resources.recommendation_service.recommend_courses")
    def test_search_resources_returns_ranked_results(self, mock_recommend):
        mock_recommend.return_value = [
            {
                "title": "Operating Systems: Three Easy Pieces",
                "url": "https://pages.cs.wisc.edu/~remzi/OSTEP/",
                "subject": "Operating Systems",
                "similarity_score": 0.94,
                "source": "admin_curated",
            },
            {
                "title": "Operating Systems and You",
                "url": "https://www.coursera.org/learn/operating-systems",
                "subject": "Operating Systems",
                "similarity_score": 0.87,
                "source": "coursera",
            },
        ]

        res = self.client.get(
            "/api/v1/resources/search",
            params={"query": "operating systems deadlocks", "top_n": 2},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["count"], 2)
        self.assertEqual(body["query"], "operating systems deadlocks")
        self.assertEqual(len(body["resources"]), 2)
        mock_recommend.assert_called_once_with(
            query="operating systems deadlocks",
            top_n=2,
        )

    def test_search_resources_rejects_whitespace_query(self):
        res = self.client.get("/api/v1/resources/search", params={"query": "   "})
        self.assertEqual(res.status_code, 422)

    def test_search_resources_requires_authenticated_subject(self):
        app.dependency_overrides[verify_clerk_token] = lambda: {"email": "anon@skit.ac.in"}
        res = self.client.get("/api/v1/resources/search", params={"query": "algorithms"})
        self.assertEqual(res.status_code, 401)

    @patch("routes.resources.get_db")
    def test_list_resources_filters_by_category_and_subject(self, mock_get_db):
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_query.eq.return_value = mock_query
        mock_query.order.return_value.range.return_value.execute.return_value.data = [
            {
                "id": "res-os-01",
                "title": "OSTEP",
                "category": "book",
                "subject": "Operating Systems",
                "is_active": True,
            }
        ]
        mock_db.table.return_value.select.return_value = mock_query
        mock_get_db.return_value = mock_db

        res = self.client.get(
            "/api/v1/resources",
            params={"category": "BOOK", "subject": "Operating Systems", "limit": 10},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["resources"][0]["title"], "OSTEP")


class TestProgressTrackingIntegration(unittest.TestCase):
    """Integration tests for task completion, study sessions, analytics, and goal status."""

    def setUp(self):
        self.clerk_id = "clerk_student_prog_01"
        self.user_uuid = "11111111-1111-1111-1111-111111111111"
        self.task_uuid = str(uuid4())
        user_payload = {
            "sub": self.clerk_id,
            "email": "student@skit.ac.in",
            "role": "student",
        }
        app.dependency_overrides[verify_clerk_token] = lambda: user_payload
        app.dependency_overrides[require_student] = lambda: user_payload
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()

    @patch("routes.tasks.get_or_create_user")
    @patch("routes.tasks.get_db")
    def test_update_task_status_marks_completed_and_checks_ownership(
        self, mock_get_db, mock_get_user
    ):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_tasks_table = MagicMock()
        mock_tasks_table.update.return_value.eq.return_value.eq.return_value.select.return_value.execute.return_value.data = [
            {
                "id": self.task_uuid,
                "user_id": self.user_uuid,
                "title": "Review Banker's Algorithm",
                "is_completed": True,
                "completed_at": "2026-12-08T12:00:00+00:00",
            }
        ]
        mock_db.table.return_value = mock_tasks_table
        mock_get_db.return_value = mock_db

        res = self.client.patch(
            f"/api/v1/tasks/{self.task_uuid}/status",
            json={"status": "completed"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertTrue(body["task"]["is_completed"])

        # Non-existent or unowned task UUID returns 404
        mock_tasks_table.update.return_value.eq.return_value.eq.return_value.select.return_value.execute.return_value.data = []
        res_missing = self.client.patch(
            f"/api/v1/tasks/{uuid4()}/status",
            json={"status": "completed"},
        )
        self.assertEqual(res_missing.status_code, 404)

    @patch("routes.tasks.get_or_create_user")
    @patch("routes.tasks.get_db")
    def test_record_study_session_computes_duration_and_validates_timestamps(
        self, mock_get_db, mock_get_user
    ):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()

        tasks_table = MagicMock()
        tasks_table.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
            {"id": self.task_uuid}
        ]

        sessions_table = MagicMock()
        sessions_table.insert.return_value.execute.return_value.data = [
            {
                "id": "sess-uuid-1",
                "task_id": self.task_uuid,
                "duration_minutes": 90.0,
                "focus_rating": 5,
            }
        ]

        mock_db.table.side_effect = lambda name: (
            tasks_table if name == "tasks" else sessions_table
        )
        mock_get_db.return_value = mock_db

        res = self.client.post(
            f"/api/v1/tasks/{self.task_uuid}/session",
            json={
                "started_at": "2026-12-08T10:00:00Z",
                "ended_at": "2026-12-08T11:30:00Z",
                "focus_rating": 5,
                "notes": "Completed deadlock avoidance exercises",
            },
        )
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["session"]["duration_minutes"], 90.0)

        # Reject naive timestamp without timezone
        res_naive = self.client.post(
            f"/api/v1/tasks/{self.task_uuid}/session",
            json={
                "started_at": "2026-12-08T10:00:00",
                "ended_at": "2026-12-08T11:00:00",
                "focus_rating": 4,
            },
        )
        self.assertEqual(res_naive.status_code, 422)

    @patch("routes.analytics.get_db")
    def test_analytics_summary_aggregates_progress_metrics(self, mock_get_db):
        mock_db = MagicMock()

        users_table = MagicMock()
        users_table.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
            {"id": self.user_uuid, "email": "student@skit.ac.in", "clerk_id": self.clerk_id, "role": "student"}
        ]

        tasks_table = MagicMock()
        tasks_table.select.return_value.eq.return_value.execute.return_value.data = [
            {
                "id": "t1",
                "title": "Operating Systems: Deadlocks",
                "description": "Subject: Operating Systems | Duration: 2.0 hours",
                "scheduled_date": "2026-12-07",
                "is_completed": True,
                "completed_at": "2026-12-07T18:00:00Z",
            },
            {
                "id": "t2",
                "title": "Computer Networks: TCP",
                "description": "Subject: Computer Networks | Duration: 1.0 hours",
                "scheduled_date": "2026-12-08",
                "is_completed": False,
                "completed_at": None,
            },
        ]

        plans_table = MagicMock()
        plans_table.select.return_value.eq.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value.data = [
            {"id": "plan-1", "plan_data": {"weekly_schedule": []}}
        ]

        def table_router(name):
            if name == "users":
                return users_table
            if name == "tasks":
                return tasks_table
            return plans_table

        mock_db.table.side_effect = table_router
        mock_get_db.return_value = mock_db

        res = self.client.get("/api/v1/analytics/summary")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        overview = body["overview"]
        self.assertEqual(overview["total_tasks_count"], 2)
        self.assertEqual(overview["completed_tasks_count"], 1)
        self.assertEqual(overview["completion_percentage"], 50)
        self.assertGreater(overview["total_scheduled_hours"], 0.0)

    @patch("routes.analytics.get_db")
    def test_update_goal_status_persists_progress_state(self, mock_get_db):
        mock_db = MagicMock()

        users_table = MagicMock()
        users_table.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
            {"id": self.user_uuid}
        ]

        profiles_table = MagicMock()
        profiles_table.update.return_value.eq.return_value.execute.return_value.data = [
            {"user_id": self.user_uuid, "goal_status": "ahead"}
        ]

        mock_db.table.side_effect = lambda name: (
            users_table if name == "users" else profiles_table
        )
        mock_get_db.return_value = mock_db

        res = self.client.patch(
            "/api/v1/analytics/goal-status",
            json={"goal_status": "ahead"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["goal_status"], "ahead")


if __name__ == "__main__":
    unittest.main()

