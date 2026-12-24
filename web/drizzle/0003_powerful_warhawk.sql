CREATE TABLE "byok_keys" (
	"id" uuid PRIMARY KEY DEFAULT gen_random_uuid() NOT NULL,
	"user_id" uuid NOT NULL,
	"provider" text NOT NULL,
	"cipher_text" text NOT NULL,
	"last4" text NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "byok_keys_provider_valid" CHECK ("byok_keys"."provider" in ('nvidia', 'openai', 'gemini')),
	CONSTRAINT "byok_keys_last4_length" CHECK (char_length("byok_keys"."last4") = 4),
	CONSTRAINT "byok_keys_cipher_text_present" CHECK (char_length("byok_keys"."cipher_text") > 0)
);
--> statement-breakpoint
CREATE TABLE "verification_tokens" (
	"identifier" text NOT NULL,
	"token" text NOT NULL,
	"expires" timestamp with time zone NOT NULL,
	CONSTRAINT "verification_tokens_identifier_token_pk" PRIMARY KEY("identifier","token")
);
--> statement-breakpoint
ALTER TABLE "byok_keys" ADD CONSTRAINT "byok_keys_user_id_users_id_fk" FOREIGN KEY ("user_id") REFERENCES "public"."users"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE UNIQUE INDEX "byok_keys_user_provider_unique" ON "byok_keys" USING btree ("user_id","provider");