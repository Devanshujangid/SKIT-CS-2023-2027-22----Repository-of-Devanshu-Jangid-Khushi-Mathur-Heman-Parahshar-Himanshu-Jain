"""
Unit Tests for Quiz Attempts Table, Schemas, and Endpoints:
- POST /api/v1/quizzes/submit
- GET  /api/v1/quizzes/history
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
from routes.quizzes import (
    get_quiz_history,
    router as quizzes_router,
    submit_quiz_attempt,
)
from schemas.quizzes import QuizAnswerSubmissionItem, QuizSubmitRequest


def run_async(coroutine):
    """Executes a non-suspending FastAPI coroutine synchronously."""
    try:
        coroutine.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Coroutine did not finish synchronously")


class TestQuizAttempts(unittest.TestCase):
    def setUp(self):
        self.user_uuid = "11111111-1111-1111-1111-111111111111"
        self.student_claims = {
            "sub": "clerk_student_quiz",
            "email": "heman@skit.ac.in",
            "role": "student",
        }

    # =========================================================================
    # 1. Schema & Route Registration Tests
    # =========================================================================

    def test_quiz_submit_schema_server_grading_and_validation(self):
        req = QuizSubmitRequest(
            quiz_title="Operating Systems: Process Synchronization",
            target_subject="Operating Systems",
            target_topic="Semaphores",
            difficulty="INTERMEDIATE",
            pass_threshold_percentage=70,
            time_taken_seconds=185,
            answers=[
                QuizAnswerSubmissionItem(
                    question_id="q1",
                    selected_option_index=1,
                    correct_option_index=1,
                    tested_concept="Mutex Locks",
                ),
                QuizAnswerSubmissionItem(
                    question_id="q2",
                    selected_option_index=0,
                    correct_option_index=2,
                    tested_concept="Deadlock Prevention",
                ),
            ],
        )

        self.assertEqual(req.subject, "Operating Systems")
        self.assertEqual(req.topic, "Semaphores")
        self.assertEqual(req.difficulty, "intermediate")
        self.assertEqual(req.total_questions, 2)
        self.assertEqual(req.correct_answers, 1)
        self.assertTrue(req.answers[0].is_correct)
        self.assertFalse(req.answers[1].is_correct)

        # Invalid difficulty
        with self.assertRaises(ValidationError):
            QuizSubmitRequest(
                quiz_title="Bad Diff",
                subject="DBMS",
                difficulty="impossible",
                total_questions=5,
                correct_answers=3,
            )

        # correct_answers > total_questions
        with self.assertRaises(ValidationError):
            QuizSubmitRequest(
                quiz_title="Bad Counts",
                subject="DBMS",
                total_questions=3,
                correct_answers=5,
            )

        # Missing both answers and aggregate counts
        with self.assertRaises(ValidationError):
            QuizSubmitRequest(
                quiz_title="Missing Answers",
                subject="DBMS",
            )

    def test_quiz_routes_registered_on_fastapi_app(self):
        router_paths = {(r.path, tuple(sorted(r.methods or []))) for r in quizzes_router.routes}
        self.assertIn(("/api/v1/quizzes/submit", ("POST",)), router_paths)
        self.assertIn(("/api/v1/quizzes/history", ("GET",)), router_paths)

        openapi_paths = app.openapi().get("paths", {})
        self.assertIn("/api/v1/quizzes/submit", openapi_paths)
        self.assertIn("post", openapi_paths["/api/v1/quizzes/submit"])
        self.assertIn("/api/v1/quizzes/history", openapi_paths)
        self.assertIn("get", openapi_paths["/api/v1/quizzes/history"])

    # =========================================================================
    # 2. POST /api/v1/quizzes/submit Tests
    # =========================================================================

    @patch("routes.quizzes.get_or_create_user")
    @patch("routes.quizzes.get_db")
    def test_submit_quiz_attempt_grades_and_extracts_weak_concepts(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        captured_insert = {}

        def do_insert(record):
            captured_insert.update(record)
            exec_mock = MagicMock()
            exec_mock.execute.return_value.data = [{**record, "id": "attempt-uuid-1"}]
            return exec_mock

        mock_db.table.return_value.insert.side_effect = do_insert

        payload = QuizSubmitRequest(
            quiz_title="DBMS Normalization Diagnostic",
            subject="Database Management Systems",
            topic="BCNF & 3NF",
            difficulty="exam_level",
            pass_threshold_percentage=70,
            time_taken_seconds=240,
            answers=[
                QuizAnswerSubmissionItem(
                    question_id="q1",
                    selected_option_index=2,
                    correct_option_index=2,
                    tested_concept="1NF",
                ),
                QuizAnswerSubmissionItem(
                    question_id="q2",
                    selected_option_index=0,
                    correct_option_index=3,
                    tested_concept="BCNF Decomposition",
                ),
                QuizAnswerSubmissionItem(
                    question_id="q3",
                    selected_option_index=1,
                    correct_option_index=2,
                    tested_concept="Lossless Join",
                ),
                QuizAnswerSubmissionItem(
                    question_id="q4",
                    selected_option_index=0,
                    correct_option_index=0,
                    tested_concept="Candidate Keys",
                ),
            ],
        )

        res = run_async(submit_quiz_attempt(payload=payload, user_data=self.student_claims))

        self.assertTrue(res["success"])
        self.assertEqual(captured_insert["user_id"], self.user_uuid)
        self.assertEqual(captured_insert["total_questions"], 4)
        self.assertEqual(captured_insert["correct_answers"], 2)
        self.assertEqual(captured_insert["score_percentage"], 50.0)
        self.assertFalse(captured_insert["passed"])
        self.assertEqual(
            captured_insert["weak_concepts"],
            ["BCNF Decomposition", "Lossless Join"],
        )
        self.assertIn("Focus revision on: BCNF Decomposition, Lossless Join", res["feedback"])

    @patch("routes.quizzes.get_or_create_user")
    @patch("routes.quizzes.get_db")
    def test_submit_quiz_attempt_passed_summary(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        mock_db.table.return_value.insert.return_value.execute.return_value.data = [
            {
                "id": "attempt-uuid-2",
                "user_id": self.user_uuid,
                "quiz_title": "Computer Networks TCP Quiz",
                "subject": "Computer Networks",
                "topic": "TCP Congestion",
                "difficulty": "intermediate",
                "total_questions": 5,
                "correct_answers": 4,
                "score_percentage": 80.0,
                "pass_threshold_percentage": 70,
                "passed": True,
                "time_taken_seconds": 150,
                "answers": [],
                "weak_concepts": [],
            }
        ]

        payload = QuizSubmitRequest(
            quiz_title="Computer Networks TCP Quiz",
            subject="Computer Networks",
            topic="TCP Congestion",
            total_questions=5,
            correct_answers=4,
            time_taken_seconds=150,
        )
        res = run_async(submit_quiz_attempt(payload=payload, user_data=self.student_claims))

        self.assertTrue(res["success"])
        self.assertTrue(res["attempt"]["passed"])
        self.assertEqual(res["attempt"]["score_percentage"], 80.0)
        self.assertIn("80.0%", res["feedback"])

    # =========================================================================
    # 3. GET /api/v1/quizzes/history Tests
    # =========================================================================

    @patch("routes.quizzes.get_or_create_user")
    @patch("routes.quizzes.get_db")
    def test_get_quiz_history_summary_and_filters(self, mock_get_db, mock_get_user):
        mock_get_user.return_value = self.user_uuid
        mock_db = MagicMock()
        mock_get_db.return_value = mock_db

        sample_attempts = [
            {
                "id": "a1",
                "user_id": self.user_uuid,
                "quiz_title": "OS Memory Quiz",
                "subject": "Operating Systems",
                "difficulty": "intermediate",
                "total_questions": 5,
                "correct_answers": 4,
                "score_percentage": 80.0,
                "pass_threshold_percentage": 70,
                "passed": True,
                "time_taken_seconds": 200,
                "answers": [],
                "weak_concepts": ["Page Faults"],
                "created_at": "2026-12-24T12:00:00Z",
            },
            {
                "id": "a2",
                "user_id": self.user_uuid,
                "quiz_title": "DBMS Joins Quiz",
                "subject": "Database Management Systems",
                "difficulty": "exam_level",
                "total_questions": 4,
                "correct_answers": 2,
                "score_percentage": 50.0,
                "pass_threshold_percentage": 70,
                "passed": False,
                "time_taken_seconds": 180,
                "answers": [],
                "weak_concepts": ["BCNF Decomposition", "Page Faults"],
                "created_at": "2026-12-23T12:00:00Z",
            },
            {
                "id": "a3",
                "user_id": self.user_uuid,
                "quiz_title": "OS Deadlocks Quiz",
                "subject": "Operating Systems",
                "difficulty": "beginner",
                "total_questions": 5,
                "correct_answers": 5,
                "score_percentage": 100.0,
                "pass_threshold_percentage": 70,
                "passed": True,
                "time_taken_seconds": 120,
                "answers": [],
                "weak_concepts": [],
                "created_at": "2026-12-22T12:00:00Z",
            },
        ]

        mock_db.table.return_value.select.return_value.eq.return_value.order.return_value.execute.return_value.data = sample_attempts

        # 1. Unfiltered history + summary
        full_res = run_async(get_quiz_history(user_data=self.student_claims))
        self.assertTrue(full_res["success"])
        self.assertEqual(full_res["total_count"], 3)
        summary = full_res["summary"]
        self.assertEqual(summary["total_attempts"], 3)
        self.assertEqual(summary["passed_count"], 2)
        self.assertEqual(summary["failed_count"], 1)
        self.assertEqual(summary["pass_rate_percentage"], 66.7)
        self.assertEqual(summary["average_score_percentage"], 76.7)
        self.assertEqual(summary["best_score_percentage"], 100.0)
        self.assertEqual(summary["total_questions_answered"], 14)
        self.assertEqual(
            summary["subjects_attempted"],
            ["Operating Systems", "Database Management Systems"],
        )
        self.assertEqual(
            summary["recent_weak_concepts"],
            ["Page Faults", "BCNF Decomposition"],
        )

        # 2. Subject filter
        os_res = run_async(
            get_quiz_history(subject="operating systems", user_data=self.student_claims)
        )
        self.assertEqual(os_res["total_count"], 2)

        # 3. Passed-only + difficulty filter
        exam_passed = run_async(
            get_quiz_history(
                difficulty="exam_level",
                passed_only=True,
                user_data=self.student_claims,
            )
        )
        self.assertEqual(exam_passed["total_count"], 0)

        # 4. Invalid difficulty -> 422
        with self.assertRaises(HTTPException) as ctx422:
            run_async(get_quiz_history(difficulty="expert", user_data=self.student_claims))
        self.assertEqual(ctx422.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
