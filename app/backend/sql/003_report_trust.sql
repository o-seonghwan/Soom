-- Apply once after 001_initial_schema.sql; does not touch risk scoring tables.
CREATE TABLE IF NOT EXISTS public.report_evidence (
  report_id UUID PRIMARY KEY REFERENCES public.reports(id) ON DELETE CASCADE,
  gps_accuracy_m DOUBLE PRECISION CHECK (gps_accuracy_m >= 0 AND gps_accuracy_m <= 100000),
  reporter_location GEOMETRY(Point,4326),
  reporter_token_hash VARCHAR(64),
  collected_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_report_evidence_reporter ON public.report_evidence(reporter_token_hash);
CREATE TABLE IF NOT EXISTS public.report_assessments (
  report_id UUID PRIMARY KEY REFERENCES public.reports(id) ON DELETE CASCADE,
  score DOUBLE PRECISION NOT NULL CHECK(score BETWEEN 0 AND 100),
  recommendation VARCHAR(30) NOT NULL,
  components JSONB NOT NULL,
  reasons JSONB NOT NULL,
  provenance VARCHAR(20) NOT NULL DEFAULT 'production',
  method_version VARCHAR(50) NOT NULL,
  assessed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.report_review_labels (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  report_id UUID NOT NULL REFERENCES public.reports(id) ON DELETE CASCADE,
  decision VARCHAR(20) NOT NULL CHECK(decision IN ('verified','rejected')),
  reviewer_username VARCHAR(100) NOT NULL,
  review_note TEXT NOT NULL DEFAULT '',
  decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  assessment JSONB,
  label_provenance VARCHAR(20) NOT NULL DEFAULT 'human_review'
);
CREATE INDEX IF NOT EXISTS idx_report_review_labels_report ON public.report_review_labels(report_id, decided_at DESC);
-- This table records the administrator's decision, not an objective ground-truth smoking event.

-- Geography casting must have its own GIST index for meter-based ST_DWithin.
CREATE INDEX IF NOT EXISTS idx_reports_location_geog
ON public.reports USING GIST ((location::geography));
