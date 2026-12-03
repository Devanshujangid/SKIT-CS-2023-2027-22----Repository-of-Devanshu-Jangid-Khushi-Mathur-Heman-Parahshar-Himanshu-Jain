-- ============================================================
-- SMART LEARNING PLANNER - EXAM DATES, NOTIFICATION PREFS & STUDY STREAK
-- ============================================================
-- Author: Heman Parashar (Backend & Database)
-- Date: 2026-12-03
--
-- Features:
-- 1. Persist `exam_dates` (JSONB) & `notification_preferences` (JSONB) on `public.student_profiles`.
-- 2. Ensure `public.study_sessions` columns (`started_at`, `ended_at`, `focus_rating`, `notes`,
--    `session_date`, `completed_at`, `is_completed`, `duration_minutes`) & streak indexes exist.
-- 3. Stored Function `public.get_student_study_streak(UUID)` computing consecutive study days
--    from `public.study_sessions` using gap-and-island date grouping (Asia/Kolkata timezone).
-- 4. Update `public.dispatch_daily_exam_and_weak_topic_alerts()` to evaluate persisted
--    `student_profiles.exam_dates` and honor `student_profiles.notification_preferences`.
-- ============================================================

-- ------------------------------------------------------------
-- 1. PERSIST EXAM_DATES & NOTIFICATION_PREFERENCES
-- ------------------------------------------------------------

ALTER TABLE public.student_profiles
ADD COLUMN IF NOT EXISTS exam_dates JSONB NOT NULL DEFAULT '[]'::JSONB;

ALTER TABLE public.student_profiles
ADD COLUMN IF NOT EXISTS notification_preferences JSONB NOT NULL DEFAULT '{
    "upcoming_exam_reminders": true,
    "task_deadline_alerts": true,
    "weak_topic_revision_nudges": true,
    "adaptive_schedule_updates": true
}'::JSONB;

CREATE INDEX IF NOT EXISTS idx_student_profiles_exam_dates
ON public.student_profiles USING GIN (exam_dates);


-- ------------------------------------------------------------
-- 2. ENSURE STUDY_SESSIONS SCHEMA & STREAK INDEXES
-- ------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.study_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    task_id UUID REFERENCES public.tasks(id) ON DELETE CASCADE,
    subject TEXT NOT NULL DEFAULT 'General Study',
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    duration_minutes NUMERIC(6, 2) NOT NULL DEFAULT 60,
    focus_rating INT CHECK (focus_rating IS NULL OR focus_rating BETWEEN 1 AND 5),
    notes TEXT,
    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
    session_date DATE NOT NULL DEFAULT CURRENT_DATE,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS ended_at TIMESTAMPTZ;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS focus_rating INT;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS notes TEXT;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS is_completed BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS session_date DATE NOT NULL DEFAULT CURRENT_DATE;

ALTER TABLE public.study_sessions
ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

DO $$
BEGIN
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_study_sessions_user_session_date ON public.study_sessions(user_id, session_date DESC)';
    EXECUTE 'CREATE INDEX IF NOT EXISTS idx_study_sessions_user_ended_at ON public.study_sessions(user_id, ended_at DESC)';
EXCEPTION
    WHEN OTHERS THEN NULL;
END $$;


-- ------------------------------------------------------------
-- 3. STUDY STREAK CALCULATION FUNCTION (From study_sessions)
-- ------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.get_student_study_streak(p_user_id UUID)
RETURNS JSONB
LANGUAGE sql
STABLE
SECURITY INVOKER
AS $$
    WITH base_sessions AS (
        SELECT
            ss.duration_minutes,
            COALESCE(
                (ss.ended_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                (ss.completed_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                ss.session_date,
                (ss.started_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                (ss.created_at AT TIME ZONE 'Asia/Kolkata')::DATE
            ) AS study_date
        FROM public.study_sessions ss
        WHERE ss.user_id = p_user_id
          AND (
              ss.ended_at IS NOT NULL
              OR ss.completed_at IS NOT NULL
              OR ss.is_completed = TRUE
              OR COALESCE(ss.duration_minutes, 0) > 0
          )
    ),
    valid_sessions AS (
        SELECT
            study_date,
            COALESCE(duration_minutes, 0)::NUMERIC AS duration_minutes
        FROM base_sessions
        WHERE study_date <= (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE
    ),
    distinct_days AS (
        SELECT DISTINCT study_date
        FROM valid_sessions
    ),
    island_groups AS (
        SELECT
            study_date,
            (study_date - (ROW_NUMBER() OVER (ORDER BY study_date ASC))::INT) AS grp
        FROM distinct_days
    ),
    streaks AS (
        SELECT
            grp,
            COUNT(*)::INT AS streak_len,
            MAX(study_date) AS end_date
        FROM island_groups
        GROUP BY grp
    ),
    summary_stats AS (
        SELECT
            COUNT(*)::INT AS total_sessions,
            ROUND(COALESCE(SUM(duration_minutes), 0), 1) AS total_study_minutes
        FROM valid_sessions
    )
    SELECT jsonb_build_object(
        'current_streak', COALESCE((
            SELECT s.streak_len
            FROM streaks s
            WHERE s.end_date >= ((NOW() AT TIME ZONE 'Asia/Kolkata')::DATE - 1)
            ORDER BY s.end_date DESC
            LIMIT 1
        ), 0),
        'longest_streak', COALESCE((SELECT MAX(s.streak_len) FROM streaks s), 0),
        'total_study_days', (SELECT COUNT(*)::INT FROM distinct_days),
        'studied_today', EXISTS (
            SELECT 1 FROM distinct_days d
            WHERE d.study_date = (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE
        ),
        'last_study_date', (SELECT MAX(d.study_date)::TEXT FROM distinct_days d),
        'total_sessions', (SELECT st.total_sessions FROM summary_stats st),
        'total_study_minutes', (SELECT st.total_study_minutes FROM summary_stats st)
    );
$$;

REVOKE ALL ON FUNCTION public.get_student_study_streak(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_student_study_streak(UUID) TO authenticated, service_role;


-- ------------------------------------------------------------
-- 4. WIRE PERSISTED EXAM_DATES & NOTIFICATION_PREFERENCES TO CRON ENGINE
-- ------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.dispatch_daily_exam_and_weak_topic_alerts()
RETURNS TABLE (
    user_id UUID,
    alert_type TEXT,
    title TEXT,
    message TEXT
)
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    rec RECORD;
    v_now TIMESTAMPTZ := NOW();
    v_today DATE := (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE;
BEGIN
    -- -------------------------------------------------------------
    -- 0. DETECT UPCOMING EXAMS FROM STUDENT_PROFILES.EXAM_DATES (Next 7 Days)
    -- -------------------------------------------------------------
    FOR rec IN
        SELECT
            sp.user_id,
            'exam'::TEXT AS notif_type,
            CASE
                WHEN ((e->>'exam_date')::DATE - v_today) = 0
                    THEN ('Exam Today: ' || COALESCE(e->>'subject', 'Course Exam'))::TEXT
                WHEN ((e->>'exam_date')::DATE - v_today) = 1
                    THEN ('Upcoming Exam Tomorrow: ' || COALESCE(e->>'subject', 'Course Exam'))::TEXT
                ELSE
                    ('Upcoming Exam in ' || ((e->>'exam_date')::DATE - v_today)::TEXT || ' Days: ' || COALESCE(e->>'subject', 'Course Exam'))::TEXT
            END AS notif_title,
            ('Your ' || COALESCE(e->>'subject', 'Course') || ' exam is scheduled for ' || (e->>'exam_date') || '. Prioritize revision sessions and unresolved weak topics.')::TEXT AS notif_msg
        FROM public.student_profiles sp,
             LATERAL jsonb_array_elements(COALESCE(sp.exam_dates, '[]'::JSONB)) AS e
        WHERE COALESCE((sp.notification_preferences->>'upcoming_exam_reminders')::BOOLEAN, TRUE) = TRUE
          AND (e->>'exam_date') ~ '^\d{4}-\d{2}-\d{2}$'
          AND (e->>'exam_date')::DATE >= v_today
          AND (e->>'exam_date')::DATE <= (v_today + INTERVAL '7 days')
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.notifications n
            WHERE n.user_id = rec.user_id
              AND n.type = rec.notif_type
              AND (
                  n.title = rec.notif_title
                  OR (n.is_read = FALSE AND n.title = rec.notif_title)
                  OR (n.created_at >= v_now - INTERVAL '24 hours' AND n.title = rec.notif_title)
              )
        ) THEN
            INSERT INTO public.notifications (user_id, type, title, message, is_read, created_at)
            VALUES (rec.user_id, rec.notif_type, rec.notif_title, rec.notif_msg, FALSE, v_now);

            user_id := rec.user_id;
            alert_type := rec.notif_type;
            title := rec.notif_title;
            message := rec.notif_msg;
            RETURN NEXT;
        END IF;
    END LOOP;

    -- -------------------------------------------------------------
    -- 1. DETECT UPCOMING EXAMS / ASSESSMENTS (Tasks within 7 days)
    -- -------------------------------------------------------------
    FOR rec IN
        SELECT
            t.user_id,
            'exam'::TEXT AS notif_type,
            ('Upcoming Assessment in ' || (t.scheduled_date - v_today)::TEXT || ' Day(s)')::TEXT AS notif_title,
            ('Assessment "' || t.title || '" is scheduled for ' || t.scheduled_date::TEXT || '. Complete topic reviews and practice tests.')::TEXT AS notif_msg
        FROM public.tasks t
        LEFT JOIN public.student_profiles sp ON sp.user_id = t.user_id
        WHERE COALESCE((sp.notification_preferences->>'upcoming_exam_reminders')::BOOLEAN, TRUE) = TRUE
          AND COALESCE(t.is_completed, FALSE) = FALSE
          AND t.completed_at IS NULL
          AND t.scheduled_date >= v_today
          AND t.scheduled_date <= (v_today + INTERVAL '7 days')
          AND (
              LOWER(t.title) ~ '(exam|midterm|test|quiz|assessment|gate|final|evaluation)'
              OR LOWER(COALESCE(t.description, '')) ~ '(exam|midterm|test|quiz|assessment|gate|final|evaluation)'
          )
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.notifications n
            WHERE n.user_id = rec.user_id
              AND n.type = rec.notif_type
              AND (
                  n.title = rec.notif_title
                  OR (n.is_read = FALSE AND n.title LIKE 'Upcoming Assessment%')
                  OR (n.created_at >= v_now - INTERVAL '24 hours' AND n.title = rec.notif_title)
              )
        ) THEN
            INSERT INTO public.notifications (user_id, type, title, message, is_read, created_at)
            VALUES (rec.user_id, rec.notif_type, rec.notif_title, rec.notif_msg, FALSE, v_now);

            user_id := rec.user_id;
            alert_type := rec.notif_type;
            title := rec.notif_title;
            message := rec.notif_msg;
            RETURN NEXT;
        END IF;
    END LOOP;

    -- -------------------------------------------------------------
    -- 2. DETECT UPCOMING EXAM MILESTONES (From Active Study Plans)
    -- -------------------------------------------------------------
    FOR rec IN
        SELECT
            sp_plan.user_id,
            'exam'::TEXT AS notif_type,
            ('Upcoming Exam Milestone: Week ' || (m->>'week'))::TEXT AS notif_title,
            ('Milestone: "' || (m->>'milestone') || '". Target deliverable: "' || (m->>'key_deliverable') || '". Review your prerequisite sessions.')::TEXT AS notif_msg
        FROM public.study_plans sp_plan
        LEFT JOIN public.student_profiles sp_prof ON sp_prof.user_id = sp_plan.user_id
        CROSS JOIN LATERAL jsonb_array_elements(COALESCE(sp_plan.plan_data->'monthly_milestones', '[]'::JSONB)) AS m
        WHERE sp_plan.is_active = TRUE
          AND COALESCE((sp_prof.notification_preferences->>'upcoming_exam_reminders')::BOOLEAN, TRUE) = TRUE
          AND (
              LOWER(m->>'milestone') ~ '(exam|midterm|test|quiz|assessment|gate|final|revision benchmark)'
              OR LOWER(m->>'key_deliverable') ~ '(exam|midterm|test|quiz|assessment|gate|final|revision benchmark)'
          )
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.notifications n
            WHERE n.user_id = rec.user_id
              AND n.type = rec.notif_type
              AND (
                  n.title = rec.notif_title
                  OR (n.is_read = FALSE AND n.title = rec.notif_title)
                  OR (n.created_at >= v_now - INTERVAL '24 hours' AND n.title = rec.notif_title)
              )
        ) THEN
            INSERT INTO public.notifications (user_id, type, title, message, is_read, created_at)
            VALUES (rec.user_id, rec.notif_type, rec.notif_title, rec.notif_msg, FALSE, v_now);

            user_id := rec.user_id;
            alert_type := rec.notif_type;
            title := rec.notif_title;
            message := rec.notif_msg;
            RETURN NEXT;
        END IF;
    END LOOP;

    -- -------------------------------------------------------------
    -- 3. DETECT UNRESOLVED WEAK TOPICS (Incomplete/Missed Sessions)
    -- -------------------------------------------------------------
    FOR rec IN
        SELECT
            t.user_id,
            'weak_topic'::TEXT AS notif_type,
            ('Unresolved Weak Topic: ' || SPLIT_PART(t.title, ':', 1))::TEXT AS notif_title,
            ('[HIGH PRIORITY] Missed study session in "' || t.title || '". Please review or adapt your schedule.')::TEXT AS notif_msg
        FROM public.tasks t
        LEFT JOIN public.student_profiles sp ON sp.user_id = t.user_id
        WHERE COALESCE((sp.notification_preferences->>'weak_topic_revision_nudges')::BOOLEAN, TRUE) = TRUE
          AND COALESCE(t.is_completed, FALSE) = FALSE
          AND t.completed_at IS NULL
          AND t.scheduled_date < v_today
        GROUP BY t.user_id, SPLIT_PART(t.title, ':', 1), t.title
        HAVING COUNT(t.id) >= 1
    LOOP
        IF NOT EXISTS (
            SELECT 1 FROM public.notifications n
            WHERE n.user_id = rec.user_id
              AND n.type = rec.notif_type
              AND (
                  n.title = rec.notif_title
                  OR (n.is_read = FALSE AND n.title = rec.notif_title)
                  OR (n.created_at >= v_now - INTERVAL '24 hours' AND n.title = rec.notif_title)
              )
        ) THEN
            INSERT INTO public.notifications (user_id, type, title, message, is_read, created_at)
            VALUES (rec.user_id, rec.notif_type, rec.notif_title, rec.notif_msg, FALSE, v_now);

            user_id := rec.user_id;
            alert_type := rec.notif_type;
            title := rec.notif_title;
            message := rec.notif_msg;
            RETURN NEXT;
        END IF;
    END LOOP;

    RETURN;
END;
$$;

REVOKE ALL ON FUNCTION public.dispatch_daily_exam_and_weak_topic_alerts() FROM PUBLIC, authenticated, anon;
GRANT EXECUTE ON FUNCTION public.dispatch_daily_exam_and_weak_topic_alerts() TO service_role;
