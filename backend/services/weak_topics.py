"""
Deterministic Weak Topics Service.

Flags academic subjects and topics requiring targeted revision based STRICTLY on
empirically observed execution deficits and assessment telemetry:
  1. Explicitly missed study sessions (exec_status == 'missed' or 0 minutes logged).
  2. Sub-50% study durations (actual_minutes < 0.50 * planned_minutes).
  3. Overdue incomplete sessions from previous days.
  4. Low quiz/assessment scores (< 60% passing threshold; < 40% critical).
  5. Insufficient revision frequency (< 2 revisions or > 7 days since last revision).

Avoids ungrounded, speculative, or hallucinated AI claims by evaluating only
quantifiable, audit-ready metrics (timestamps, planned vs. actual minutes,
completion states, quiz scores, and revision counts).
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Minimum threshold in minutes to consider a partial duration deficit significant
MIN_DEFICIT_THRESHOLD_MINUTES = 15

# Sub-50% duration ratio threshold
SUB_50_PERCENT_RATIO = 0.50

# Quiz score thresholds (percentage 0-100)
LOW_QUIZ_SCORE_THRESHOLD = 60.0
CRITICAL_QUIZ_SCORE_THRESHOLD = 40.0

# Revision frequency & recency thresholds
MIN_REVISION_FREQUENCY_TARGET = 2
MAX_REVISION_GAP_DAYS = 7


def is_sub50_duration(planned_minutes: int, actual_minutes: int) -> bool:
    """
    Returns True if the student completed strictly less than 50% of the planned study duration
    and the remaining deficit is at least MIN_DEFICIT_THRESHOLD_MINUTES.
    """
    if planned_minutes <= 0:
        return False
    ratio = actual_minutes / planned_minutes
    deficit = planned_minutes - actual_minutes
    return ratio < SUB_50_PERCENT_RATIO and deficit >= MIN_DEFICIT_THRESHOLD_MINUTES


def _lookup_topic_metric(
    mapping: Optional[Dict[str, Any]],
    subject: str,
    topic: str,
) -> Any:
    """Looks up a topic metric by 'Subject::Topic', 'Topic', or case-insensitive match."""
    if not isinstance(mapping, dict) or not mapping:
        return None
    composite_key = f"{subject}::{topic}"
    if composite_key in mapping:
        return mapping[composite_key]
    if topic in mapping:
        return mapping[topic]
    lowered_composite = composite_key.lower()
    lowered_topic = topic.lower()
    for k, v in mapping.items():
        if isinstance(k, str) and k.lower() in (lowered_composite, lowered_topic):
            return v
    return None


def _extract_avg_quiz_score(raw_value: Any) -> Optional[float]:
    """Normalizes int/float, dict({'score'|'scores'}), or list of scores into [0.0, 100.0]."""
    if raw_value is None:
        return None
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        return round(max(0.0, min(100.0, float(raw_value))), 2)
    if isinstance(raw_value, list):
        nums = [
            float(x) for x in raw_value
            if isinstance(x, (int, float)) and not isinstance(x, bool)
        ]
        if not nums:
            return None
        return round(max(0.0, min(100.0, sum(nums) / len(nums))), 2)
    if isinstance(raw_value, dict):
        if "scores" in raw_value:
            return _extract_avg_quiz_score(raw_value.get("scores"))
        score_val = raw_value.get("score", raw_value.get("avg_score"))
        return _extract_avg_quiz_score(score_val)
    return None


def _extract_revision_telemetry(raw_value: Any) -> Tuple[Optional[int], Optional[int]]:
    """Returns (revision_count, days_since_last_revision) if telemetry is provided."""
    if raw_value is None:
        return None, None
    if isinstance(raw_value, int) and not isinstance(raw_value, bool):
        return max(0, raw_value), None
    if isinstance(raw_value, dict):
        rev_count = raw_value.get("revision_count", raw_value.get("count"))
        days_since = raw_value.get("days_since_last_revision", raw_value.get("days_since"))
        parsed_count = max(0, int(rev_count)) if rev_count is not None else None
        parsed_days = max(0, int(days_since)) if days_since is not None else None
        return parsed_count, parsed_days
    return None, None


class WeakTopicsService:
    """
    Service responsible for deterministic diagnostic evaluation of student study plans.
    Produces auditable, rule-based explainability tags without generative AI speculation.
    """

    @staticmethod
    def extract_session_diagnostics(
        sess: Dict[str, Any],
        day_idx: int,
        current_day_idx: int,
        executions: Dict[str, Any],
        completed_ids: set,
    ) -> Optional[Dict[str, Any]]:
        """
        Extracts planned vs actual metrics for a single study session.
        Returns None for future unattempted sessions so they are not falsely counted as deficits.
        """
        sess_id = sess.get("id") or f"sess-d{day_idx}"
        planned_mins = int((sess.get("duration_hours") or 1.0) * 60)
        exec_info = executions.get(sess_id) or {}
        exec_status = exec_info.get("status")
        has_exec_record = exec_status is not None or sess_id in completed_ids or "actual_minutes" in exec_info

        # Future session that has not arrived yet and has no logged record is on-track
        if day_idx > current_day_idx and not has_exec_record:
            return None

        is_done = False
        is_missed = False
        is_sub50 = False

        if exec_status == "completed" or sess_id in completed_ids:
            actual_mins = exec_info.get("actual_minutes", planned_mins)
            is_done = True
        elif exec_status == "missed":
            actual_mins = 0
            is_missed = True
        elif exec_status == "partially_completed":
            actual_mins = exec_info.get("actual_minutes", int(planned_mins / 2))
            if is_sub50_duration(planned_mins, actual_mins):
                is_sub50 = True
        elif day_idx < current_day_idx and sess_id not in completed_ids and exec_status not in ["completed", "rebalanced"]:
            # Past-due uncompleted session treated as missed
            actual_mins = exec_info.get("actual_minutes", 0)
            is_missed = True
        else:
            actual_mins = exec_info.get("actual_minutes", 0)
            if actual_mins > 0 and is_sub50_duration(planned_mins, actual_mins):
                is_sub50 = True
            elif exec_status == "in_progress":
                is_sub50 = False

        return {
            "sess_id": sess_id,
            "subject": sess.get("subject", "General Study"),
            "topic": sess.get("topic", "Core Topic"),
            "priority": sess.get("priority", "medium"),
            "planned_mins": planned_mins,
            "actual_mins": actual_mins,
            "is_done": is_done,
            "is_missed": is_missed,
            "is_sub50": is_sub50,
            "exec_status": exec_status,
            "quiz_score": _extract_avg_quiz_score(exec_info.get("quiz_score")),
        }

    @classmethod
    def compute_weak_topics(
        cls,
        plan_data: Dict[str, Any],
        current_day_idx: int = 7,
        quiz_scores: Optional[Dict[str, Any]] = None,
        revision_history: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Deterministically evaluates all sessions in the weekly schedule and groups them by
        Subject and Topic. Topics are flagged as 'Needs Revision' strictly when:
          - At least one session was explicitly missed.
          - Or study duration is sub-50% of the planned duration.
          - Or multi-session completion rate falls below 50%.
          - Or recorded quiz score is below LOW_QUIZ_SCORE_THRESHOLD (60%).
          - Or revision frequency is below MIN_REVISION_FREQUENCY_TARGET (2)
            or days since last revision exceeds MAX_REVISION_GAP_DAYS (7).
        """
        weekly_schedule = plan_data.get("weekly_schedule") or []
        completed_ids = set(plan_data.get("completed_task_ids") or [])
        executions = plan_data.get("task_executions") or {}
        effective_quiz_scores = (
            quiz_scores if quiz_scores is not None else plan_data.get("quiz_scores")
        )
        effective_revision_history = (
            revision_history
            if revision_history is not None
            else plan_data.get("revision_history")
        )

        subject_map: Dict[str, Dict[str, Any]] = {}

        for day_idx, day_item in enumerate(weekly_schedule, start=1):
            sessions = day_item.get("sessions") or []
            for sess in sessions:
                diag = cls.extract_session_diagnostics(
                    sess=sess,
                    day_idx=day_idx,
                    current_day_idx=current_day_idx,
                    executions=executions,
                    completed_ids=completed_ids,
                )

                if diag is None:
                    continue

                key = f"{diag['subject']}::{diag['topic']}"
                if key not in subject_map:
                    subject_map[key] = {
                        "id": f"wt-{diag['sess_id']}",
                        "subject": diag["subject"],
                        "topic": diag["topic"],
                        "planned_minutes": 0,
                        "actual_minutes": 0,
                        "total_sessions": 0,
                        "completed_sessions": 0,
                        "missed_sessions": 0,
                        "sub50_sessions": 0,
                        "priority": diag["priority"],
                        "session_quiz_scores": [],
                    }

                entry = subject_map[key]
                entry["planned_minutes"] += diag["planned_mins"]
                entry["actual_minutes"] += diag["actual_mins"]
                entry["total_sessions"] += 1

                if diag["is_done"]:
                    entry["completed_sessions"] += 1
                if diag["is_missed"]:
                    entry["missed_sessions"] += 1
                if diag["is_sub50"]:
                    entry["sub50_sessions"] += 1
                if diag.get("quiz_score") is not None:
                    entry["session_quiz_scores"].append(diag["quiz_score"])

                if diag["priority"] == "high":
                    entry["priority"] = "high"

        weak_topics: List[Dict[str, Any]] = []

        for data in subject_map.values():
            tags: List[str] = []
            is_needs_revision = False
            severity = "low"
            deficit = max(0, data["planned_minutes"] - data["actual_minutes"])
            comp_rate = int((data["actual_minutes"] / max(1, data["planned_minutes"])) * 100)

            # Rule 1: Explicitly Missed Sessions
            if data["missed_sessions"] > 0:
                is_needs_revision = True
                severity = "high"
                tags.append(f"Missed Task: {data['topic']}")
                if data["missed_sessions"] > 1:
                    tags.append(f"{data['missed_sessions']} Missed Sessions")

            # Rule 2: Sub-50% Study Durations
            if data["sub50_sessions"] > 0 or comp_rate < 50:
                is_needs_revision = True
                tags.append(f"Sub-50% Study Duration ({comp_rate}%)")
                if severity != "high":
                    severity = "medium"

            # Rule 3: Substantial Study Deficit
            if deficit >= MIN_DEFICIT_THRESHOLD_MINUTES:
                is_needs_revision = True
                if deficit >= 60:
                    severity = "high"
                elif severity == "low":
                    severity = "medium"
                tags.append(f"Study Deficit: -{deficit}m")

            # Rule 4: Multi-Session Low Completion
            if data["total_sessions"] > 0 and data["completed_sessions"] < data["total_sessions"]:
                session_comp_rate = int((data["completed_sessions"] / data["total_sessions"]) * 100)
                if session_comp_rate < 50:
                    is_needs_revision = True
                    tags.append(f"Completion Rate: {session_comp_rate}% (Low Mastery)")

            # Rule 5: Quiz Score Evaluation
            raw_quiz = _lookup_topic_metric(
                effective_quiz_scores, data["subject"], data["topic"]
            )
            avg_quiz_score = _extract_avg_quiz_score(raw_quiz)
            if avg_quiz_score is None and data["session_quiz_scores"]:
                avg_quiz_score = round(
                    sum(data["session_quiz_scores"]) / len(data["session_quiz_scores"]),
                    2,
                )

            if avg_quiz_score is not None and avg_quiz_score < LOW_QUIZ_SCORE_THRESHOLD:
                is_needs_revision = True
                if avg_quiz_score < CRITICAL_QUIZ_SCORE_THRESHOLD:
                    severity = "high"
                elif severity == "low":
                    severity = "medium"
                tags.append(f"Low Quiz Score ({round(avg_quiz_score)}%)")

            # Rule 6: Revision Frequency & Recency Evaluation
            raw_rev = _lookup_topic_metric(
                effective_revision_history, data["subject"], data["topic"]
            )
            revision_count, days_since_revision = _extract_revision_telemetry(raw_rev)

            if revision_count is not None and revision_count < MIN_REVISION_FREQUENCY_TARGET:
                is_needs_revision = True
                if revision_count == 0:
                    severity = "high" if severity != "high" else severity
                elif severity == "low":
                    severity = "medium"
                tags.append(f"Low Revision Frequency ({revision_count}x)")

            if days_since_revision is not None and days_since_revision > MAX_REVISION_GAP_DAYS:
                is_needs_revision = True
                if days_since_revision >= 14:
                    severity = "high"
                elif severity == "low":
                    severity = "medium"
                tags.append(f"Stale Revision ({days_since_revision}d ago)")

            # Rule 7: High Priority Exam Target
            if data["priority"] == "high" and is_needs_revision:
                tags.append("High Priority Exam Target")

            if is_needs_revision:
                unique_tags = list(dict.fromkeys(tags))
                reason_parts = [
                    f"{data['missed_sessions']} missed session(s)",
                    f"{deficit}m deficit ({comp_rate}% completion)",
                ]
                if avg_quiz_score is not None:
                    reason_parts.append(f"quiz avg {avg_quiz_score:.0f}%")
                if revision_count is not None:
                    reason_parts.append(f"{revision_count} revision(s)")
                if days_since_revision is not None:
                    reason_parts.append(f"last revised {days_since_revision}d ago")

                weak_topics.append({
                    "id": data["id"],
                    "subject": data["subject"],
                    "topic": data["topic"],
                    "status": "Needs Revision",
                    "severity": severity,
                    "explainability_tags": unique_tags,
                    "missed_minutes": deficit,
                    "planned_minutes": data["planned_minutes"],
                    "actual_minutes": data["actual_minutes"],
                    "completion_rate": min(100, max(0, comp_rate)),
                    "missed_sessions": data["missed_sessions"],
                    "sub50_sessions": data["sub50_sessions"],
                    "total_sessions": data["total_sessions"],
                    "avg_quiz_score": avg_quiz_score,
                    "revision_count": revision_count,
                    "days_since_last_revision": days_since_revision,
                    "recommended_query": f"{data['subject']} {data['topic']}".strip(),
                    "reason_summary": "Flagged based on " + ", ".join(reason_parts) + ".",
                })

        severity_rank = {"high": 3, "medium": 2, "low": 1}
        weak_topics.sort(
            key=lambda x: (
                x.get("missed_sessions", 0) > 0,
                severity_rank.get(x["severity"], 0),
                x["missed_minutes"],
                -(x["avg_quiz_score"] if x["avg_quiz_score"] is not None else 100.0),
            ),
            reverse=True,
        )

        return weak_topics


def compute_weak_topics(
    plan_data: Dict[str, Any],
    current_day_idx: int = 7,
    quiz_scores: Optional[Dict[str, Any]] = None,
    revision_history: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Module-level entry point for deterministic weak topic computation.
    """
    return WeakTopicsService.compute_weak_topics(
        plan_data=plan_data,
        current_day_idx=current_day_idx,
        quiz_scores=quiz_scores,
        revision_history=revision_history,
    )


weak_topics_service = WeakTopicsService()
