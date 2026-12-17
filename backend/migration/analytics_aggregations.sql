-- ============================================================
-- SMART LEARNING PLANNER - ANALYTICS AGGREGATION MIGRATION
-- ============================================================
-- Module 8: Academic Progress & Telemetry Analytics
-- Role Separations: 'student' vs 'admin'
-- Aggregations:
--   1. Actual Study Minutes by Subject
--   2. Weekly Performance by Scheduled Day
--   3. Monthly Study Rollups (multi-month trend aggregation)
--   4. Week-over-Week (WoW) Trend Deltas (Current ISO week vs Previous ISO week)
--   5. Unified Comprehensive Analytics Summary RPC
-- ============================================================

-- 1. Subject Study Minutes Aggregation
CREATE OR REPLACE FUNCTION public.get_subject_study_minutes(p_user_id UUID)
RETURNS TABLE (
    subject TEXT,
    total_sessions BIGINT,
    planned_minutes NUMERIC,
    actual_minutes NUMERIC,
    mastery_percentage NUMERIC
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
    SELECT 
        COALESCE(SPLIT_PART(t.title, ':', 1), 'General Study') AS subject,
        COUNT(*) AS total_sessions,
        ROUND(SUM(
            CASE
                WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                    SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC * 60
                ELSE 60
            END
        ), 0) AS planned_minutes,
        ROUND(SUM(
            CASE 
                WHEN (COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL) THEN 
                    CASE
                        WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                            SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC * 60
                        ELSE 60
                    END
                ELSE 0 
            END
        ), 0) AS actual_minutes,
        ROUND(
            COUNT(*) FILTER (WHERE COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL)::NUMERIC / NULLIF(COUNT(*), 0) * 100, 
            1
        ) AS mastery_percentage
    FROM public.tasks t
    WHERE t.user_id = p_user_id
    GROUP BY COALESCE(SPLIT_PART(t.title, ':', 1), 'General Study')
    ORDER BY actual_minutes DESC;
$$;


-- 2. Weekly Performance by Scheduled Day
CREATE OR REPLACE FUNCTION public.get_weekly_performance_by_day(p_user_id UUID)
RETURNS TABLE (
    day_name TEXT,
    day_index DOUBLE PRECISION,
    scheduled_hours NUMERIC,
    actual_hours NUMERIC,
    deficit_hours NUMERIC,
    completion_percentage NUMERIC
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
    SELECT 
        TO_CHAR(t.scheduled_date, 'Dy') AS day_name,
        EXTRACT(ISODOW FROM t.scheduled_date) AS day_index,
        ROUND(SUM(
            CASE
                WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                    SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                ELSE 1.0
            END
        ), 1) AS scheduled_hours,
        ROUND(SUM(
            CASE 
                WHEN (COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL) THEN 
                    CASE
                        WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                            SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                        ELSE 1.0
                    END
                ELSE 0 
            END
        ), 1) AS actual_hours,
        ROUND(
            GREATEST(0, 
                SUM(
                    CASE
                        WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                            SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                        ELSE 1.0
                    END
                ) -
                SUM(
                    CASE
                        WHEN (COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL) THEN
                            CASE
                                WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                                    SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                                ELSE 1.0
                            END
                        ELSE 0
                    END
                )
            ), 1
        ) AS deficit_hours,
        ROUND(
            COUNT(*) FILTER (WHERE COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL)::NUMERIC / NULLIF(COUNT(*), 0) * 100,
            0
        ) AS completion_percentage
    FROM public.tasks t
    WHERE t.user_id = p_user_id
      AND t.scheduled_date IS NOT NULL
    GROUP BY TO_CHAR(t.scheduled_date, 'Dy'), EXTRACT(ISODOW FROM t.scheduled_date)
    ORDER BY day_index ASC;
$$;


-- 3. Monthly Study Rollups (Last N Months)
CREATE OR REPLACE FUNCTION public.get_monthly_study_rollups(
    p_user_id UUID,
    p_months INT DEFAULT 6
)
RETURNS TABLE (
    month_key TEXT,
    month_label TEXT,
    total_tasks BIGINT,
    completed_tasks BIGINT,
    missed_tasks BIGINT,
    planned_hours NUMERIC,
    actual_hours NUMERIC,
    completion_rate NUMERIC,
    adherence_rate NUMERIC,
    study_session_hours NUMERIC
)
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
    WITH bounds AS (
        SELECT
            (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE AS today_ist,
            DATE_TRUNC('month', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE AS current_month_start,
            (
                DATE_TRUNC('month', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE
                - (GREATEST(1, LEAST(p_months, 24)) - 1) * INTERVAL '1 month'
            )::DATE AS min_month_start
    ),
    task_rows AS (
        SELECT
            DATE_TRUNC(
                'month',
                COALESCE(t.scheduled_date, (t.created_at AT TIME ZONE 'Asia/Kolkata')::DATE)
            )::DATE AS month_start,
            COALESCE(t.scheduled_date, (t.created_at AT TIME ZONE 'Asia/Kolkata')::DATE) AS eff_date,
            (COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL) AS is_done,
            CASE
                WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                    SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                ELSE 1.0
            END AS duration_hours
        FROM public.tasks t
        CROSS JOIN bounds b
        WHERE t.user_id = p_user_id
          AND DATE_TRUNC(
                'month',
                COALESCE(t.scheduled_date, (t.created_at AT TIME ZONE 'Asia/Kolkata')::DATE)
              )::DATE BETWEEN b.min_month_start AND b.current_month_start
    ),
    monthly_tasks AS (
        SELECT
            tr.month_start,
            COUNT(*)::BIGINT AS total_tasks,
            COUNT(*) FILTER (WHERE tr.is_done)::BIGINT AS completed_tasks,
            COUNT(*) FILTER (WHERE NOT tr.is_done AND tr.eff_date < b.today_ist)::BIGINT AS missed_tasks,
            ROUND(COALESCE(SUM(tr.duration_hours), 0), 1) AS planned_hours,
            ROUND(COALESCE(SUM(CASE WHEN tr.is_done THEN tr.duration_hours ELSE 0 END), 0), 1) AS actual_hours
        FROM task_rows tr
        CROSS JOIN bounds b
        GROUP BY tr.month_start
    ),
    monthly_sessions AS (
        SELECT
            DATE_TRUNC(
                'month',
                COALESCE(
                    (ss.ended_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    (ss.completed_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    ss.session_date,
                    (ss.started_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    (ss.created_at AT TIME ZONE 'Asia/Kolkata')::DATE
                )
            )::DATE AS month_start,
            ROUND(COALESCE(SUM(COALESCE(ss.duration_minutes, 0)), 0) / 60.0, 1) AS session_hours
        FROM public.study_sessions ss
        CROSS JOIN bounds b
        WHERE ss.user_id = p_user_id
          AND (
              ss.ended_at IS NOT NULL
              OR ss.completed_at IS NOT NULL
              OR ss.is_completed = TRUE
              OR COALESCE(ss.duration_minutes, 0) > 0
          )
          AND DATE_TRUNC(
                'month',
                COALESCE(
                    (ss.ended_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    (ss.completed_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    ss.session_date,
                    (ss.started_at AT TIME ZONE 'Asia/Kolkata')::DATE,
                    (ss.created_at AT TIME ZONE 'Asia/Kolkata')::DATE
                )
              )::DATE BETWEEN b.min_month_start AND b.current_month_start
        GROUP BY 1
    ),
    combined_months AS (
        SELECT COALESCE(mt.month_start, ms.month_start) AS month_start,
               COALESCE(mt.total_tasks, 0)::BIGINT AS total_tasks,
               COALESCE(mt.completed_tasks, 0)::BIGINT AS completed_tasks,
               COALESCE(mt.missed_tasks, 0)::BIGINT AS missed_tasks,
               COALESCE(mt.planned_hours, 0.0) AS planned_hours,
               COALESCE(mt.actual_hours, 0.0) AS actual_hours,
               COALESCE(ms.session_hours, 0.0) AS study_session_hours
        FROM monthly_tasks mt
        FULL OUTER JOIN monthly_sessions ms ON mt.month_start = ms.month_start
    )
    SELECT
        TO_CHAR(cm.month_start, 'YYYY-MM') AS month_key,
        TO_CHAR(cm.month_start, 'Mon YYYY') AS month_label,
        cm.total_tasks,
        cm.completed_tasks,
        cm.missed_tasks,
        cm.planned_hours,
        cm.actual_hours,
        CASE
            WHEN cm.total_tasks > 0 THEN ROUND(cm.completed_tasks::NUMERIC / cm.total_tasks * 100, 1)
            ELSE 0.0
        END AS completion_rate,
        CASE
            WHEN cm.planned_hours > 0 THEN ROUND(cm.actual_hours / cm.planned_hours * 100, 1)
            ELSE 0.0
        END AS adherence_rate,
        cm.study_session_hours
    FROM combined_months cm
    ORDER BY cm.month_start ASC;
$$;


-- 4. Week-over-Week (WoW) Trend Deltas
CREATE OR REPLACE FUNCTION public.get_week_over_week_trends(p_user_id UUID)
RETURNS JSONB
LANGUAGE sql
STABLE
SECURITY DEFINER
AS $$
    WITH bounds AS (
        SELECT
            DATE_TRUNC('week', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE AS curr_start,
            (DATE_TRUNC('week', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE + 6) AS curr_end,
            (DATE_TRUNC('week', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE - 7) AS prev_start,
            (DATE_TRUNC('week', (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE)::DATE - 1) AS prev_end
    ),
    classified_tasks AS (
        SELECT
            CASE
                WHEN t.scheduled_date BETWEEN b.curr_start AND b.curr_end THEN 'current'
                WHEN t.scheduled_date BETWEEN b.prev_start AND b.prev_end THEN 'previous'
                ELSE NULL
            END AS bucket,
            (COALESCE(t.is_completed, FALSE) = TRUE OR t.completed_at IS NOT NULL) AS is_done,
            CASE
                WHEN COALESCE(t.description, '') ~ 'Duration:\s*[0-9]+(\.[0-9]+)?\s*hours?' THEN
                    SUBSTRING(t.description FROM 'Duration:\s*([0-9]+(?:\.[0-9]+)?)\s*hours?')::NUMERIC
                ELSE 1.0
            END AS duration_hours
        FROM public.tasks t
        CROSS JOIN bounds b
        WHERE t.user_id = p_user_id
          AND t.scheduled_date BETWEEN b.prev_start AND b.curr_end
    ),
    agg AS (
        SELECT
            COUNT(*) FILTER (WHERE bucket = 'current')::INT AS curr_total,
            COUNT(*) FILTER (WHERE bucket = 'current' AND is_done)::INT AS curr_completed,
            ROUND(COALESCE(SUM(CASE WHEN bucket = 'current' THEN duration_hours ELSE 0 END), 0), 1) AS curr_planned,
            ROUND(COALESCE(SUM(CASE WHEN bucket = 'current' AND is_done THEN duration_hours ELSE 0 END), 0), 1) AS curr_actual,
            COUNT(*) FILTER (WHERE bucket = 'previous')::INT AS prev_total,
            COUNT(*) FILTER (WHERE bucket = 'previous' AND is_done)::INT AS prev_completed,
            ROUND(COALESCE(SUM(CASE WHEN bucket = 'previous' THEN duration_hours ELSE 0 END), 0), 1) AS prev_planned,
            ROUND(COALESCE(SUM(CASE WHEN bucket = 'previous' AND is_done THEN duration_hours ELSE 0 END), 0), 1) AS prev_actual
        FROM classified_tasks
    ),
    rates AS (
        SELECT
            a.*,
            CASE WHEN a.curr_total > 0 THEN ROUND(a.curr_completed::NUMERIC / a.curr_total * 100, 1) ELSE 0.0 END AS curr_comp_rate,
            CASE WHEN a.prev_total > 0 THEN ROUND(a.prev_completed::NUMERIC / a.prev_total * 100, 1) ELSE 0.0 END AS prev_comp_rate,
            CASE WHEN a.curr_planned > 0 THEN ROUND(a.curr_actual / a.curr_planned * 100, 1) ELSE 0.0 END AS curr_adh_rate,
            CASE WHEN a.prev_planned > 0 THEN ROUND(a.prev_actual / a.prev_planned * 100, 1) ELSE 0.0 END AS prev_adh_rate
        FROM agg a
    )
    SELECT jsonb_build_object(
        'current_week', jsonb_build_object(
            'week_start', b.curr_start::TEXT,
            'week_end', b.curr_end::TEXT,
            'total_tasks', r.curr_total,
            'completed_tasks', r.curr_completed,
            'planned_hours', r.curr_planned,
            'actual_hours', r.curr_actual,
            'completion_rate', r.curr_comp_rate,
            'adherence_rate', r.curr_adh_rate
        ),
        'previous_week', jsonb_build_object(
            'week_start', b.prev_start::TEXT,
            'week_end', b.prev_end::TEXT,
            'total_tasks', r.prev_total,
            'completed_tasks', r.prev_completed,
            'planned_hours', r.prev_planned,
            'actual_hours', r.prev_actual,
            'completion_rate', r.prev_comp_rate,
            'adherence_rate', r.prev_adh_rate
        ),
        'deltas', jsonb_build_object(
            'actual_hours_delta', ROUND(r.curr_actual - r.prev_actual, 1),
            'actual_hours_pct_change', CASE
                WHEN r.prev_actual > 0 THEN ROUND((r.curr_actual - r.prev_actual) / r.prev_actual * 100, 1)
                WHEN r.curr_actual > 0 THEN 100.0
                ELSE 0.0
            END,
            'planned_hours_delta', ROUND(r.curr_planned - r.prev_planned, 1),
            'completed_tasks_delta', (r.curr_completed - r.prev_completed),
            'completion_rate_delta', ROUND(r.curr_comp_rate - r.prev_comp_rate, 1),
            'adherence_rate_delta', ROUND(r.curr_adh_rate - r.prev_adh_rate, 1),
            'direction', CASE
                WHEN r.curr_actual > r.prev_actual THEN 'up'
                WHEN r.curr_actual < r.prev_actual THEN 'down'
                ELSE 'flat'
            END
        )
    )
    FROM bounds b, rates r;
$$;


-- 5. Comprehensive Analytics Summary (RPC Endpoint)
CREATE OR REPLACE FUNCTION public.get_student_study_analytics(p_user_id UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    v_overview JSONB;
    v_subjects JSONB;
    v_weekly JSONB;
    v_monthly JSONB;
    v_wow JSONB;
    v_today DATE := (NOW() AT TIME ZONE 'Asia/Kolkata')::DATE;
BEGIN
    -- 1. Overview & Completion Rates
    SELECT json_build_object(
        'total_tasks', COUNT(*),
        'completed_tasks', COUNT(*) FILTER (WHERE COALESCE(is_completed, FALSE) = TRUE OR completed_at IS NOT NULL),
        'missed_tasks', COUNT(*) FILTER (WHERE COALESCE(is_completed, FALSE) = FALSE AND completed_at IS NULL AND scheduled_date < v_today),
        'completion_rate', ROUND(COUNT(*) FILTER (WHERE COALESCE(is_completed, FALSE) = TRUE OR completed_at IS NOT NULL)::NUMERIC / NULLIF(COUNT(*), 0) * 100, 1)
    ) INTO v_overview
    FROM public.tasks WHERE user_id = p_user_id;

    -- 2. Subject Distribution
    SELECT json_agg(s) INTO v_subjects FROM (
        SELECT 
            COALESCE(SPLIT_PART(title, ':', 1), 'General Study') AS name,
            COUNT(*) AS sessions_count,
            ROUND(COUNT(*) FILTER (WHERE COALESCE(is_completed, FALSE) = TRUE OR completed_at IS NOT NULL)::NUMERIC / NULLIF(COUNT(*), 0) * 100, 0) AS mastery
        FROM public.tasks
        WHERE user_id = p_user_id
        GROUP BY COALESCE(SPLIT_PART(title, ':', 1), 'General Study')
        ORDER BY COUNT(*) DESC
    ) s;

    -- 3. Weekly Day-by-Day Breakdown
    SELECT json_agg(w) INTO v_weekly FROM (
        SELECT 
            TO_CHAR(scheduled_date, 'Dy') AS day,
            COUNT(*) AS tasks_scheduled,
            COUNT(*) FILTER (WHERE COALESCE(is_completed, FALSE) = TRUE OR completed_at IS NOT NULL) AS tasks_completed
        FROM public.tasks
        WHERE user_id = p_user_id AND scheduled_date IS NOT NULL
        GROUP BY TO_CHAR(scheduled_date, 'Dy'), EXTRACT(ISODOW FROM scheduled_date)
        ORDER BY EXTRACT(ISODOW FROM scheduled_date)
    ) w;

    -- 4. Monthly Study Rollups (Last 6 Months)
    SELECT json_agg(m) INTO v_monthly
    FROM public.get_monthly_study_rollups(p_user_id, 6) m;

    -- 5. Week-over-Week Trend Deltas
    v_wow := public.get_week_over_week_trends(p_user_id);

    RETURN json_build_object(
        'overview', COALESCE(v_overview, '{}'::JSONB),
        'subject_distribution', COALESCE(v_subjects, '[]'::JSONB),
        'weekly_performance', COALESCE(v_weekly, '[]'::JSONB),
        'monthly_rollups', COALESCE(v_monthly, '[]'::JSONB),
        'week_over_week_trends', COALESCE(v_wow, '{}'::JSONB)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.get_monthly_study_rollups(UUID, INT) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_monthly_study_rollups(UUID, INT) TO authenticated, service_role;

REVOKE ALL ON FUNCTION public.get_week_over_week_trends(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_week_over_week_trends(UUID) TO authenticated, service_role;

REVOKE ALL ON FUNCTION public.get_student_study_analytics(UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_student_study_analytics(UUID) TO authenticated, service_role;
