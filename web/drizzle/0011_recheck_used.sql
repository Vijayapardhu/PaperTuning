-- Track whether a needs_review run has already used its one free gates-only
-- re-check. After the free re-check is used, the endpoint returns 409.
ALTER TABLE "runs" ADD COLUMN "recheck_used" boolean NOT NULL DEFAULT false;--> statement-breakpoint
