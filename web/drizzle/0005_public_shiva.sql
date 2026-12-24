CREATE TYPE "public"."provider_auth" AS ENUM('bearer', 'x-api-key', 'x-goog-api-key', 'query-key');--> statement-breakpoint
CREATE TABLE "providers" (
	"id" text PRIMARY KEY NOT NULL,
	"name" text NOT NULL,
	"baseUrl" text NOT NULL,
	"auth" "provider_auth" DEFAULT 'bearer' NOT NULL,
	"routing_dynamic" boolean DEFAULT false NOT NULL,
	"enabled" boolean DEFAULT false NOT NULL,
	"verified" boolean DEFAULT false NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "providers_base_url_not_blank" CHECK (length(btrim("providers"."baseUrl")) > 0),
	CONSTRAINT "providers_base_url_http" CHECK ("providers"."baseUrl" like 'https://%')
);
--> statement-breakpoint
ALTER TABLE "byok_keys" DROP CONSTRAINT "byok_keys_provider_valid";