CREATE TYPE "public"."paper_source" AS ENUM('arxiv', 'cvf', 'mdpi', 'preprints', 'manual');--> statement-breakpoint
CREATE TABLE "papers" (
	"id" text PRIMARY KEY NOT NULL,
	"source" "paper_source" NOT NULL,
	"source_id" text NOT NULL,
	"title" text NOT NULL,
	"authors" jsonb DEFAULT '[]'::jsonb NOT NULL,
	"abstract" text,
	"full_text" text,
	"url" text NOT NULL,
	"fetched_at" timestamp with time zone,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL
);
--> statement-breakpoint
CREATE TABLE "run_similarity" (
	"id" uuid PRIMARY KEY DEFAULT gen_random_uuid() NOT NULL,
	"run_id" uuid NOT NULL,
	"paper_id" text NOT NULL,
	"similarity" integer NOT NULL,
	"flagged_passages" jsonb DEFAULT '[]'::jsonb NOT NULL,
	"checked_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "run_similarity_score_range" CHECK ("run_similarity"."similarity" >= 0 AND "run_similarity"."similarity" <= 100)
);
--> statement-breakpoint
ALTER TABLE "run_similarity" ADD CONSTRAINT "run_similarity_run_id_runs_id_fk" FOREIGN KEY ("run_id") REFERENCES "public"."runs"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "run_similarity" ADD CONSTRAINT "run_similarity_paper_id_papers_id_fk" FOREIGN KEY ("paper_id") REFERENCES "public"."papers"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE UNIQUE INDEX "papers_source_source_id_unique" ON "papers" USING btree ("source","source_id");--> statement-breakpoint
CREATE UNIQUE INDEX "run_similarity_run_paper_unique" ON "run_similarity" USING btree ("run_id","paper_id");