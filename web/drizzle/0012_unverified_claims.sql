-- Unverified claims table: tracks claims in the paper that could not be
-- verified against user input or cited sources. A run cannot be marked
-- succeeded while unresolved claims exist. Resolution actions:
--   confirm   -> adds claim to the run's provenance (accepted as true)
--   remove    -> writer revises the paragraph, gates re-run
--   generalize-> rewrites the claim to remove the unverified specific
CREATE TABLE "public"."unverified_claims" (
	"id" uuid PRIMARY KEY DEFAULT gen_random_uuid() NOT NULL,
	"run_id" uuid NOT NULL,
	"location" text NOT NULL,
	"section" text,
	"text" text NOT NULL,
	"reason" text NOT NULL,
	"status" text NOT NULL DEFAULT 'unresolved',
	"resolution" text,
	"resolved_at" timestamp with time zone,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "unverified_claims_run_id_fkey" FOREIGN KEY ("run_id") REFERENCES "runs"("id") ON DELETE cascade,
	CONSTRAINT "unverified_claims_status_check" CHECK ("status" in ('unresolved', 'confirmed', 'removed', 'generalized'))
);--> statement-breakpoint
CREATE INDEX "unverified_claims_run_idx" ON "public"."unverified_claims" ("run_id");--> statement-breakpoint
CREATE INDEX "unverified_claims_status_idx" ON "public"."unverified_claims" ("status");--> statement-breakpoint
