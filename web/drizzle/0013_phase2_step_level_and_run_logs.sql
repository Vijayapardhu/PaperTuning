-- Phase 2: user-facing event feed.
--
-- run_events gains per-run `step` and `level` so the UI can render a timeline
-- and activity feed without parsing the payload. `level` is one of
-- info|success|warn|error.
ALTER TABLE "run_events" ADD COLUMN IF NOT EXISTS "step" text;
--> statement-breakpoint
ALTER TABLE "run_events" ADD COLUMN IF NOT EXISTS "level" text;
--> statement-breakpoint
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'run_events_level_check'
  ) THEN
    ALTER TABLE "run_events"
      ADD CONSTRAINT "run_events_level_check"
      CHECK ("level" IS NULL OR "level" IN ('info', 'success', 'warn', 'error'));
  END IF;
END $$;
--> statement-breakpoint

-- Raw technical lines from the pipeline child process. Redacted and size-capped;
-- admin-visible, with a sanitized "download technical log" for the user.
CREATE TABLE IF NOT EXISTS "run_logs" (
  "id" bigserial PRIMARY KEY NOT NULL,
  "run_id" uuid NOT NULL
    REFERENCES "public"."runs"("id") ON DELETE cascade,
  "seq" integer NOT NULL,
  "ts" timestamp with time zone DEFAULT now() NOT NULL,
  "message" text NOT NULL
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS "run_logs_run_idx" ON "run_logs" USING btree ("run_id", "id");
--> statement-breakpoint
CREATE UNIQUE INDEX IF NOT EXISTS "run_logs_run_seq_idx" ON "run_logs" USING btree ("run_id", "seq");
