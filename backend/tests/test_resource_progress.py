"""
Unit Tests for User Resource Progress Table, Schemas, and API Endpoints:
- POST /api/v1/resources/{id}/progress
- GET /api/v1/resources/progress
"""

from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app
from routes.resources import (
    get_user_resource_progress,
    router as resources_router,
    upsert_user_resource_progress,
)
from schemas.resources import ResourceProgressUpdateRequest


def run_async(coroutine):
    """Executes a non-suspending FastAPI coroutine synchronously."""
    try:
        coroutine.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not finish synchronously")


class TestUserResourceProgress(unittest.TestCase):
    def setUp(self):
        self.user_uuid = "11111111-1111-1111-1111-111111111111"
        self.resource_uuid = "55555555-5555-5555-5555-555555555555"
        self.student_claims = {
            "sub": "clerk_student_111",
            "email": "student@skit.ac.in",
            "role": "student",
        }

    # =========================================================================
    # 1. Schema & Route Registration Tests
    # =========================================================================

    def test_progress_schema_validation(self):
        req = ResourceProgressUpdateRequest(
            status="IN_PROGRESS",
            progress_percentage=62.556,
            time_spent_minutes=45.5,
            is_bookmarked=True,
            notes="Covered Chapters 1-4",
        )
        self.assertEqual(req.status, "in_progress")
        self.assertEqual(req.progress_percentage, 62.56)

        with self.assertRaises(ValidationError):
            ResourceProgressUpdateRequest(status="invalid_status")

        with self.assertRaises(ValidationError):
            ResourceProgressUpdateRequest(progress_percentage=120.0)

        with self.assertRaises(ValidationError):
            ResourceProgressUpdateRequest(time_spent_minutes=-5.0)

    def test_routes_registered_on_fastapi_app(self):
        router_paths = [(r.path, tuple(sorted(r.methods or []))) for r in resources_router.routes]
        self.assertIn(("/api/v1/resources/progress", ("GET",)), router_paths)
        self.assertIn(("/api/v1/resources/{id}/progress", ("POST",)), router_paths)
        # Ensure /progress is registered before /{id}/progress
        progress_idx = next(i for i, item in enumerate(router_paths) if item[0] == "/api/v1/resources/progress")
        id_progress_idx = next(i for i, item in enumerate(router_paths) if item[0] == "/api/v1/resources/{id}/progress")
        self.assertLess(progress_idx, id_progress_idx)
        # Verify mounted in app OpenAPI schema
        openapi_paths = app.openapi().get("paths", {})
        self.assertIn("/api/v1/resources/progress", openapi_paths)
        self.assertIn("get", openapi_paths["/api/v1/resources/progress"])
        self.assertIn("/api/v1/resources/{id}/progress", openapi_paths)
        self.assertIn("post", openapi_paths["/api/v1/resources/{id}/progress"])

    # =========================================================================
    # 2. POST /api/v1/resources/{id}/progress Tests
    # =========================================================================

    @patch("routes.resources.get_or_create_user")
    @patch("routes.resources.get_db")
    def test_upsert_progress_for_learning_resource_uuid(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        captured = {}

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "user_resource_progress":
                t_mock.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

                def do_upsert(payload, on_conflict=None):
                    captured.update(payload)
                    captured["on_conflict"] = on_conflict
                    exec_mock = MagicMock()
                    exec_mock.execute.return_value.data = [{**payload, "id": "prog-uuid-1"}]
                    return exec_mock

                t_mock.upsert.side_effect = do_upsert
            elif table_name == "learning_resources":
                t_mock.select.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "id": self.resource_uuid,
                        "title": "Operating Systems: Three Easy Pieces",
                        "url": "https://pages.cs.wisc.edu/~remzi/OSTEP/",
                        "subject": "Operating Systems",
                    }
                ]
            return t_mock

        mock_db.table.side_effect = table_side_effect

        payload = ResourceProgressUpdateRequest(
            progress_percentage=65.0,
            time_spent_minutes=45.0,
            notes="Completed Virtualization section",
        )
        res = run_async(
            upsert_user_resource_progress(
                id=self.resource_uuid,
                payload=payload,
                user_data=self.student_claims,
            )
        )

        self.assertTrue(res["success"])
        self.assertEqual(captured["on_conflict"], "user_id,resource_id")
        self.assertEqual(captured["resource_id"], self.resource_uuid)
        self.assertEqual(captured["learning_resource_id"], self.resource_uuid)
        self.assertEqual(captured["resource_title"], "Operating Systems: Three Easy Pieces")
        self.assertEqual(captured["status"], "in_progress")
        self.assertEqual(captured["progress_percentage"], 65.0)
        self.assertIsNone(captured["completed_at"])

    @patch("routes.resources.get_or_create_user")
    @patch("routes.resources.get_db")
    def test_upsert_progress_incremental_minutes_and_auto_completion(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        captured = {}

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "user_resource_progress":
                t_mock.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
                    {
                        "user_id": self.user_uuid,
                        "resource_id": "res-1",
                        "resource_title": "Operating Systems and You: Becoming a Power User",
                        "status": "in_progress",
                        "progress_percentage": 65.0,
                        "time_spent_minutes": 45.0,
                        "is_bookmarked": True,
                    }
                ]

                def do_upsert(payload, on_conflict=None):
                    captured.update(payload)
                    exec_mock = MagicMock()
                    exec_mock.execute.return_value.data = [payload]
                    return exec_mock

                t_mock.upsert.side_effect = do_upsert
            return t_mock

        mock_db.table.side_effect = table_side_effect

        payload = ResourceProgressUpdateRequest(
            progress_percentage=100.0,
            increment_minutes=30.0,
        )
        res = run_async(
            upsert_user_resource_progress(
                id="res-1",
                payload=payload,
                user_data=self.student_claims,
            )
        )

        self.assertTrue(res["success"])
        self.assertEqual(captured["status"], "completed")
        self.assertEqual(captured["progress_percentage"], 100.0)
        self.assertEqual(captured["time_spent_minutes"], 75.0)
        self.assertTrue(captured["is_bookmarked"])  # preserved from existing row
        self.assertIsNotNone(captured["completed_at"])

    @patch("routes.resources.get_or_create_user")
    @patch("routes.resources.get_db")
    def test_bookmark_custom_resource_sets_is_bookmarked(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        captured = {}

        def table_side_effect(table_name):
            t_mock = MagicMock()
            if table_name == "user_resource_progress":
                t_mock.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

                def do_upsert(payload, on_conflict=None):
                    captured.update(payload)
                    exec_mock = MagicMock()
                    exec_mock.execute.return_value.data = [payload]
                    return exec_mock

                t_mock.upsert.side_effect = do_upsert
            return t_mock

        mock_db.table.side_effect = table_side_effect

        payload = ResourceProgressUpdateRequest(status="bookmarked")
        res = run_async(
            upsert_user_resource_progress(
                id="res-1",
                payload=payload,
                user_data=self.student_claims,
            )
        )

        self.assertTrue(res["success"])
        self.assertTrue(captured["is_bookmarked"])
        self.assertEqual(captured["status"], "bookmarked")
        self.assertEqual(captured["subject"], "Operating Systems")

    def test_empty_resource_id_or_missing_auth_rejected(self):
        with self.assertRaises(HTTPException) as ctx401:
            run_async(
                upsert_user_resource_progress(
                    id="res-1",
                    payload=ResourceProgressUpdateRequest(status="in_progress"),
                    user_data={},
                )
            )
        self.assertEqual(ctx401.exception.status_code, 401)

        with self.assertRaises(HTTPException) as ctx422:
            run_async(
                upsert_user_resource_progress(
                    id="   ",
                    payload=ResourceProgressUpdateRequest(status="in_progress"),
                    user_data=self.student_claims,
                )
            )
        self.assertEqual(ctx422.exception.status_code, 422)

    # =========================================================================
    # 3. GET /api/v1/resources/progress Tests
    # =========================================================================

    @patch("routes.resources.get_or_create_user")
    @patch("routes.resources.get_db")
    def test_get_user_resource_progress_with_summary_and_filters(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        sample_rows = [
            {
                "id": "p1",
                "user_id": self.user_uuid,
                "resource_id": self.resource_uuid,
                "resource_title": "OSTEP",
                "status": "completed",
                "progress_percentage": 100.0,
                "time_spent_minutes": 120.0,
                "is_bookmarked": True,
                "last_accessed_at": "2026-12-10T10:00:00Z",
            },
            {
                "id": "p2",
                "user_id": self.user_uuid,
                "resource_id": "res-2",
                "resource_title": "Computer Communications",
                "status": "in_progress",
                "progress_percentage": 40.0,
                "time_spent_minutes": 30.0,
                "is_bookmarked": False,
                "last_accessed_at": "2026-12-09T10:00:00Z",
            },
            {
                "id": "p3",
                "user_id": self.user_uuid,
                "resource_id": "res-3",
                "resource_title": "Database Management Essentials",
                "status": "bookmarked",
                "progress_percentage": 0.0,
                "time_spent_minutes": 0.0,
                "is_bookmarked": True,
                "last_accessed_at": "2026-12-08T10:00:00Z",
            },
        ]

        mock_db.table.return_value.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_rows

        # 1. Full progress list + summary
        full_res = run_async(get_user_resource_progress(user_data=self.student_claims))
        self.assertTrue(full_res["success"])
        self.assertEqual(full_res["total_count"], 3)
        self.assertEqual(full_res["summary"]["total_tracked"], 3)
        self.assertEqual(full_res["summary"]["completed_count"], 1)
        self.assertEqual(full_res["summary"]["in_progress_count"], 1)
        self.assertEqual(full_res["summary"]["bookmarked_count"], 2)
        self.assertEqual(full_res["summary"]["total_time_spent_minutes"], 150.0)
        self.assertEqual(full_res["summary"]["average_progress_percentage"], 46.7)

        # 2. Filter by status='completed'
        comp_res = run_async(
            get_user_resource_progress(status_filter="completed", user_data=self.student_claims)
        )
        self.assertEqual(comp_res["total_count"], 1)
        self.assertEqual(comp_res["progress"][0]["resource_id"], self.resource_uuid)

        # 3. Filter bookmarked_only=True
        bk_res = run_async(
            get_user_resource_progress(bookmarked_only=True, user_data=self.student_claims)
        )
        self.assertEqual(bk_res["total_count"], 2)

        # 4. Invalid status filter returns 422
        with self.assertRaises(HTTPException) as ctx422:
            run_async(
                get_user_resource_progress(status_filter="dropped", user_data=self.student_claims)
            )
        self.assertEqual(ctx422.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
