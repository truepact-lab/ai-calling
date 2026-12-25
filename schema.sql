-- =============================================================================
-- TRUEPACT AI Voice Agent — Supabase PostgreSQL Schema
-- =============================================================================
-- Run this script in the Supabase SQL Editor (Dashboard -> SQL Editor -> New query).
-- Note: Keep the Supabase `service_role` / secret key strictly on the FastAPI
-- backend (SUPABASE_KEY in backend/.env). Never expose it in the Vite frontend.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- -----------------------------------------------------------------------------
-- Table: builder_leads
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.builder_leads (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_name        TEXT NOT NULL,
    builder_name        TEXT,
    location            TEXT,
    contact_name        TEXT,
    phone               TEXT NOT NULL,
    decision_maker_name TEXT,
    whatsapp_number     TEXT,
    email               TEXT,
    interest_level      TEXT NOT NULL DEFAULT 'new'
                        CHECK (interest_level IN (
                            'new',
                            'hot',
                            'warm',
                            'callback',
                            'not_interested',
                            'dnd'
                        )),
    whatsapp_sent       BOOLEAN NOT NULL DEFAULT false,
    demo_slot           TEXT,
    call_summary        TEXT,
    call_transcript     TEXT,
    call_duration_sec   INTEGER NOT NULL DEFAULT 0
                        CHECK (call_duration_sec >= 0),
    call_status         TEXT NOT NULL DEFAULT 'pending'
                        CHECK (call_status IN (
                            'pending',
                            'initiated',
                            'ringing',
                            'in_progress',
                            'completed',
                            'no_answer',
                            'busy',
                            'failed'
                        )),
    last_call_sid       TEXT,
    last_called_at      TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- -----------------------------------------------------------------------------
-- Indexes for common dashboard & webhook queries
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_builder_leads_interest_level
    ON public.builder_leads (interest_level);

CREATE INDEX IF NOT EXISTS idx_builder_leads_created_at
    ON public.builder_leads (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_builder_leads_phone
    ON public.builder_leads (phone);

CREATE INDEX IF NOT EXISTS idx_builder_leads_last_call_sid
    ON public.builder_leads (last_call_sid)
    WHERE last_call_sid IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_builder_leads_whatsapp_sent
    ON public.builder_leads (whatsapp_sent)
    WHERE whatsapp_sent = true;

-- -----------------------------------------------------------------------------
-- Trigger: automatically refresh updated_at on every UPDATE
-- Uses SECURITY INVOKER and an empty search_path per Postgres best practices.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.set_builder_leads_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_builder_leads_updated_at ON public.builder_leads;

CREATE TRIGGER trg_builder_leads_updated_at
    BEFORE UPDATE ON public.builder_leads
    FOR EACH ROW
    EXECUTE FUNCTION public.set_builder_leads_updated_at();

-- -----------------------------------------------------------------------------
-- Row Level Security (RLS)
-- -----------------------------------------------------------------------------
-- Always enable RLS on tables in the exposed `public` schema.
-- FastAPI accesses this table using the server-side `service_role` key, which
-- bypasses RLS. Direct public access via `anon` / `authenticated` stays blocked
-- until you add user authentication and scoped policies.
ALTER TABLE public.builder_leads ENABLE ROW LEVEL SECURITY;

-- Explicitly revoke default Data API access from anonymous clients.
REVOKE ALL ON TABLE public.builder_leads FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.builder_leads TO service_role;

-- Example policy if you later add Supabase Auth for internal sales reps:
-- GRANT SELECT, INSERT, UPDATE ON TABLE public.builder_leads TO authenticated;
-- CREATE POLICY "authenticated_read_leads"
--     ON public.builder_leads FOR SELECT
--     TO authenticated
--     USING ((select auth.uid()) IS NOT NULL);
