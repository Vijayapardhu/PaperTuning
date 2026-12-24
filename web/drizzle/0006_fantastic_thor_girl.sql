CREATE TABLE "templates" (
	"id" text PRIMARY KEY NOT NULL,
	"name" text NOT NULL,
	"venue" text NOT NULL,
	"year" integer NOT NULL,
	"files_path" text NOT NULL,
	"preview_image" text,
	"page_limit" integer,
	"columns" integer DEFAULT 2 NOT NULL,
	"bibliography_style" text DEFAULT 'plain' NOT NULL,
	"required_sections" jsonb DEFAULT '[]'::jsonb NOT NULL,
	"anonymized" boolean DEFAULT false NOT NULL,
	"enabled" boolean DEFAULT false NOT NULL,
	"compile_verified" boolean DEFAULT false NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "templates_year_positive" CHECK ("templates"."year" > 0),
	CONSTRAINT "templates_columns_positive" CHECK ("templates"."columns" > 0),
	CONSTRAINT "templates_page_limit_positive" CHECK ("templates"."page_limit" > 0)
);
--> statement-breakpoint
ALTER TABLE "providers" DROP CONSTRAINT "providers_base_url_not_blank";--> statement-breakpoint
ALTER TABLE "providers" ADD CONSTRAINT "providers_base_url_not_blank" CHECK (length(btrim("providers"."baseUrl")) > 0);