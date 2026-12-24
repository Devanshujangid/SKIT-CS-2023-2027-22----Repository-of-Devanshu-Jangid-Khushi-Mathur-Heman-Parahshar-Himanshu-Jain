-- ============================================================
-- SMART LEARNING PLANNER - QUIZ ATTEMPTS MIGRATION
-- ============================================================
-- Author: Heman Parashar (Backend & Database)
-- Date: 2026-12-24
--
-- Features:
-- 1. Create `public.quiz_attempts` table persisting student diagnostic quiz
--    submissions, graded answers, scores, pass/fail outcomes, and weak concepts.
-- 2. Add performance indexes on `(user_id, created_at DESC)`, `(user_id, subject)`,
--    and `(user_id, passed)`.
-- 3. Enable Row Level Security (RLS) isolating attempts per authenticated student
--    while allowing admins read audit access.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.quiz_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL
        REFERENCES public.users(id) ON DELETE CASCADE,
    quiz_title TEXT NOT NULL,
    subject TEXT NOT NULL,
    topic TEXT,
    difficulty VARCHAR(30) NOT NULL DEFAULT 'intermediate'
        CHECK (difficulty IN ('beginner', 'intermediate', 'advanced', 'exam_level')),
    total_questions INT NOT NULL
        CHECK (total_questions >= 1),
    correct_answers INT NOT NULL
        CHECK (correct_answers >= 0 AND correct_answers <= total_questions),
    score_percentage NUMERIC(5, 2) NOT NULL
        CHECK (score_percentage >= 0 AND score_percentage <= 100),
    pass_threshold_percentage INT NOT NULL DEFAULT 70
        CHECK (pass_threshold_percentage >= 1 AND pass_threshold_percentage <= 100),
    passed BOOLEAN NOT NULL DEFAULT FALSE,
    time_taken_seconds INT NOT NULL DEFAULT 0
        CHECK (time_taken_seconds >= 0),
    answers JSONB NOT NULL DEFAULT '[]'::JSONB,
    weak_concepts TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_created
ON public.quiz_attempts(user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_subject
ON public.quiz_attempts(user_id, subject);

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_user_passed
ON public.quiz_attempts(user_id, passed);

ALTER TABLE public.quiz_attempts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Students can manage their own quiz attempts"
ON public.quiz_attempts;

CREATE POLICY "Students can manage their own quiz attempts"
ON public.quiz_attempts
FOR ALL
TO authenticated
USING (
    EXISTS (
        SELECT 1
        FROM public.users
        WHERE users.id = quiz_attempts.user_id
          AND users.clerk_id = (SELECT auth.jwt() ->> 'sub')
    )
)
WITH CHECK (
    EXISTS (
        SELECT 1
        FROM public.users
        WHERE users.id = quiz_attempts.user_id
          AND users.clerk_id = (SELECT auth.jwt() ->> 'sub')
    )
);

DROP POLICY IF EXISTS "Admins can view all quiz attempts"
ON public.quiz_attempts;

CREATE POLICY "Admins can view all quiz attempts"
ON public.quiz_attempts
FOR SELECT
TO authenticated
USING (
    EXISTS (
        SELECT 1
        FROM public.users
        WHERE users.clerk_id = (SELECT auth.jwt() ->> 'sub')
          AND users.role = 'admin'
    )
);
