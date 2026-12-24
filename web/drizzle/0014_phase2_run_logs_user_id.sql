-- Phase 2: run_logs gains user_id so the technical log can be tied to the
-- run owner (audit/admin use). Applied after 0013.
ALTER TABLE "run_logs" ADD COLUMN IF NOT EXISTS "user_id" uuid;
--> statement-breakpoint
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'run_logs_user_id_users_id_fk'
  ) THEN
    ALTER TABLE "run_logs"
      ADD CONSTRAINT "run_logs_user_id_users_id_fk"
      FOREIGN KEY ("user_id") REFERENCES "public"."users"("id") ON DELETE restrict;
  END IF;
END $$;
