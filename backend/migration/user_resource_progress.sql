-- ============================================================
-- SMART LEARNING PLANNER - USER RESOURCE PROGRESS MIGRATION
-- ============================================================
-- Author: Heman Parashar (Backend & Database)
-- Date: 2026-12-10
--
-- Features:
-- 1. Create `public.user_resource_progress` table tracking student progress,
--    completion percentage, study time, bookmarks, and notes per learning resource.
-- 2. Supports both UUIDs from `public.learning_resources` and catalog/course IDs.
-- 3. Composite unique constraint `(user_id, resource_id)` for idempotent upserts.
-- 4. High-performance indexes for student dashboard and filter queries.
-- 5. Row Level Security (RLS) isolating student progress per user and allowing admin audit.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.user_resource_progress (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL
        REFERENCES public.users(id) ON DELETE CASCADE,
    resource_id TEXT NOT NULL,
    learning_resource_id UUID
        REFERENCES public.learning_resources(id) ON DELETE SET NULL,
    resource_title TEXT,
    resource_url TEXT,
    subject TEXT,
    status VARCHAR(30) NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('not_started', 'in_progress', 'completed', 'bookmarked')),
    progress_percentage NUMERIC(5, 2) NOT NULL DEFAULT 0.00
        CHECK (progress_percentage >= 0 AND progress_percentage <= 100),
    time_spent_minutes NUMERIC(8, 2) NOT NULL DEFAULT 0.00
        CHECK (time_spent_minutes >= 0),
    is_bookmarked BOOLEAN NOT NULL DEFAULT FALSE,
    notes TEXT,
    completed_at TIMESTAMPTZ,
    last_accessed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_user_resource_progress UNIQUE (user_id, resource_id)
);

-- Indexes for fast per-student lookup and status/recency filtering
CREATE INDEX IF NOT EXISTS idx_user_resource_progress_user_id
ON public.user_resource_progress(user_id);

CREATE INDEX IF NOT EXISTS idx_user_resource_progress_user_status
ON public.user_resource_progress(user_id, status);

CREATE INDEX IF NOT EXISTS idx_user_resource_progress_resource_id
ON public.user_resource_progress(resource_id);

CREATE INDEX IF NOT EXISTS idx_user_resource_progress_last_accessed
ON public.user_resource_progress(user_id, last_accessed_at DESC);

-- Enable Row Level Security (RLS)
ALTER TABLE public.user_resource_progress ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "Students can manage their own resource progress"
ON public.user_resource_progress;

CREATE POLICY "Students can manage their own resource progress"
ON public.user_resource_progress
FOR ALL
TO authenticated
USING (
    EXISTS (
        SELECT 1
        FROM public.users
        WHERE users.id = user_resource_progress.user_id
          AND users.clerk_id = (SELECT auth.jwt() ->> 'sub')
    )
)
WITH CHECK (
    EXISTS (
        SELECT 1
        FROM public.users
        WHERE users.id = user_resource_progress.user_id
          AND users.clerk_id = (SELECT auth.jwt() ->> 'sub')
    )
);

DROP POLICY IF EXISTS "Admins can view all resource progress"
ON public.user_resource_progress;

CREATE POLICY "Admins can view all resource progress"
ON public.user_resource_progress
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
