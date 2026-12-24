-- Add the needs_review run status. A run reaches needs_review when every
-- writing step finished but a quality gate failed: the PDF and reports are
-- downloadable as a draft, no credit is refunded, and the user gets one free
-- gates-only re-check.
--
-- The existing check constraint runs_failure_class_matches_status
--   (status = 'failed') = (failure_class is not null)
-- already treats needs_review correctly: needs_review <> failed, so
-- failure_class must be NULL (no refund, not a failure).
ALTER TYPE "public"."run_status" ADD VALUE 'needs_review';--> statement-breakpoint
