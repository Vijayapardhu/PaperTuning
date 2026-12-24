INSERT INTO "plans" ("id", "name", "monthly_runs", "features") VALUES
  ('free', 'Free', 3, '{}'::jsonb),
  ('pro', 'Pro', 60, '{"byok": true}'::jsonb),
  ('team', 'Team', 300, '{"byok": true}'::jsonb)
ON CONFLICT ("id") DO NOTHING;
