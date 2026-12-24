"""
Quiz Submission & Attempt History Routes.

Endpoints:
- POST /api/v1/quizzes/submit: Grades and persists a student's quiz attempt to `public.quiz_attempts`.
- GET  /api/v1/quizzes/history: Retrieves past attempts, filters, and performance summary telemetry.
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from auth import verify_clerk_token
from database import get_db, get_or_create_user
from schemas.quizzes import (
    QuizSubmitRequest,
    VALID_QUIZ_DIFFICULTIES,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/quizzes",
    tags=["Quizzes"],
)


def _extract_weak_concepts(payload: QuizSubmitRequest) -> List[str]:
    """Extracts unique weak concepts from incorrect answers or explicit payload hints."""
    concepts: List[str] = []
    seen = set()

    for ans in payload.answers:
        if not ans.is_correct and ans.tested_concept:
            cleaned = ans.tested_concept.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                concepts.append(cleaned)

    for extra in (payload.weak_concepts or []):
        cleaned = str(extra or "").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            concepts.append(cleaned)

    return concepts


def _build_attempt_feedback(
    subject: str,
    topic: Optional[str],
    score_pct: float,
    passed: bool,
    weak_concepts: List[str],
) -> str:
    focus = topic or subject
    if passed:
        return (
            f"Great work! You scored {score_pct:.1f}% on {focus} and cleared the mastery threshold."
        )
    if weak_concepts:
        preview = ", ".join(weak_concepts[:3])
        return (
            f"You scored {score_pct:.1f}% on {focus}. Focus revision on: {preview}."
        )
    return (
        f"You scored {score_pct:.1f}% on {focus}. Review core concepts and try another diagnostic quiz."
    )


@router.post(
    "/submit",
    status_code=status.HTTP_201_CREATED,
    summary="Submit and grade a diagnostic quiz attempt",
)
async def submit_quiz_attempt(
    payload: QuizSubmitRequest,
    user_data: dict = Depends(verify_clerk_token),
):
    """
    Deterministically grades submitted quiz answers (or validates aggregate scores),
    identifies weak concepts from missed questions, and persists the attempt in
    `public.quiz_attempts`.
    """
    clerk_id = user_data.get("sub")
    if not clerk_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user ID is missing",
        )

    try:
        db = get_db()
        user_id = get_or_create_user(db, clerk_id, email=user_data.get("email"))
        now_iso = datetime.now(timezone.utc).isoformat()

        total_q = int(payload.total_questions or 0)
        correct_q = int(payload.correct_answers or 0)
        score_pct = round((correct_q / total_q) * 100.0, 2) if total_q > 0 else 0.0
        passed = score_pct >= float(payload.pass_threshold_percentage)
        weak_concepts = _extract_weak_concepts(payload)
        graded_answers = [ans.model_dump() for ans in payload.answers]

        record: Dict[str, Any] = {
            "user_id": str(user_id),
            "quiz_title": payload.quiz_title,
            "subject": str(payload.subject),
            "topic": payload.topic,
            "difficulty": payload.difficulty,
            "total_questions": total_q,
            "correct_answers": correct_q,
            "score_percentage": score_pct,
            "pass_threshold_percentage": payload.pass_threshold_percentage,
            "passed": passed,
            "time_taken_seconds": payload.time_taken_seconds,
            "answers": graded_answers,
            "weak_concepts": weak_concepts,
            "created_at": now_iso,
        }

        insert_res = db.table("quiz_attempts").insert(record).execute()
        inserted_rows = getattr(insert_res, "data", None)
        saved_attempt = (
            inserted_rows[0]
            if isinstance(inserted_rows, list) and inserted_rows
            else record
        )

        feedback = _build_attempt_feedback(
            subject=str(payload.subject),
            topic=payload.topic,
            score_pct=score_pct,
            passed=passed,
            weak_concepts=weak_concepts,
        )

        logger.info(
            "Saved quiz attempt for user=%s subject='%s' score=%.1f%% passed=%s",
            user_id,
            payload.subject,
            score_pct,
            passed,
        )

        return {
            "success": True,
            "message": "Quiz attempt submitted successfully",
            "attempt": saved_attempt,
            "feedback": feedback,
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to submit quiz attempt")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist quiz attempt",
        ) from exc


@router.get(
    "/history",
    status_code=status.HTTP_200_OK,
    summary="Get authenticated student's quiz attempt history",
)
async def get_quiz_history(
    subject: Optional[str] = Query(None, description="Filter attempts by subject"),
    difficulty: Optional[str] = Query(None, description="Filter by difficulty: beginner, intermediate, advanced, exam_level"),
    passed_only: bool = Query(False, description="Only return passed attempts"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user_data: dict = Depends(verify_clerk_token),
):
    """
    Retrieves paginated quiz attempt history and aggregate mastery metrics from
    `public.quiz_attempts` for the authenticated student.
    """
    clerk_id = user_data.get("sub")
    if not clerk_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user ID is missing",
        )

    cleaned_difficulty: Optional[str] = None
    if isinstance(difficulty, str) and difficulty.strip():
        cleaned_difficulty = difficulty.strip().lower()
        if cleaned_difficulty not in VALID_QUIZ_DIFFICULTIES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid difficulty '{difficulty}'. Allowed: {sorted(VALID_QUIZ_DIFFICULTIES)}",
            )

    try:
        db = get_db()
        user_id = get_or_create_user(db, clerk_id, email=user_data.get("email"))

        limit_val = limit if isinstance(limit, int) else 50
        offset_val = offset if isinstance(offset, int) else 0

        res = (
            db.table("quiz_attempts")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        all_rows = res.data if isinstance(getattr(res, "data", None), list) else []

        # Compute aggregate summary across all attempts for the student
        total_attempts = len(all_rows)
        passed_count = sum(1 for r in all_rows if bool(r.get("passed")))
        failed_count = total_attempts - passed_count
        pass_rate = round((passed_count / total_attempts) * 100.0, 1) if total_attempts > 0 else 0.0
        scores = [float(r.get("score_percentage") or 0.0) for r in all_rows]
        avg_score = round(sum(scores) / total_attempts, 1) if total_attempts > 0 else 0.0
        best_score = round(max(scores), 1) if scores else 0.0
        total_q_answered = sum(int(r.get("total_questions") or 0) for r in all_rows)

        subjects_seen: List[str] = []
        subj_set = set()
        weak_concepts_recent: List[str] = []
        weak_set = set()
        for row in all_rows:
            subj = str(row.get("subject") or "").strip()
            if subj and subj.lower() not in subj_set:
                subj_set.add(subj.lower())
                subjects_seen.append(subj)
            for wc in (row.get("weak_concepts") or []):
                wc_clean = str(wc or "").strip()
                if wc_clean and wc_clean.lower() not in weak_set:
                    weak_set.add(wc_clean.lower())
                    weak_concepts_recent.append(wc_clean)

        # Apply query filters
        filtered = all_rows
        if isinstance(subject, str) and subject.strip():
            subj_target = subject.strip().lower()
            filtered = [
                r for r in filtered
                if str(r.get("subject") or "").strip().lower() == subj_target
            ]
        if cleaned_difficulty:
            filtered = [
                r for r in filtered
                if str(r.get("difficulty") or "").strip().lower() == cleaned_difficulty
            ]
        if isinstance(passed_only, bool) and passed_only:
            filtered = [r for r in filtered if bool(r.get("passed"))]

        paginated = filtered[offset_val : offset_val + limit_val]

        return {
            "success": True,
            "user_id": str(user_id),
            "total_count": len(filtered),
            "summary": {
                "total_attempts": total_attempts,
                "passed_count": passed_count,
                "failed_count": failed_count,
                "pass_rate_percentage": pass_rate,
                "average_score_percentage": avg_score,
                "best_score_percentage": best_score,
                "total_questions_answered": total_q_answered,
                "subjects_attempted": subjects_seen,
                "recent_weak_concepts": weak_concepts_recent[:10],
            },
            "attempts": paginated,
        }

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to fetch quiz history")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve quiz history",
        ) from exc
