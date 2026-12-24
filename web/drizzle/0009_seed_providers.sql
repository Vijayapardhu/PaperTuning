-- Providers shipped enabled+verified with the platform. Idempotent: safe to
-- re-run and safe on a database that already holds providers.
INSERT INTO "providers" (id, name, "baseUrl", auth, enabled, verified)
VALUES ('nvidia', 'NVIDIA', 'https://integrate.api.nvidia.com/v1', 'bearer', true, true)
ON CONFLICT (id) DO NOTHING;
--> statement-breakpoint
UPDATE "providers" SET enabled = true, verified = true
WHERE id IN ('nvidia', 'openai', 'gemini');
