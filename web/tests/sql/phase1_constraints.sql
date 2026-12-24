-- Phase 1 evidence: every constraint below is expected to REJECT the statement.
-- Run: psql -h 127.0.0.1 -U postgres -d paper_orchestra_dev -f tests/sql/phase1_constraints.sql
-- Ends with ROLLBACK, so the database is left untouched.
\set ON_ERROR_STOP off
BEGIN;

INSERT INTO users (id, email, name) VALUES
  ('11111111-1111-1111-1111-111111111111', 'alice@example.com', 'Alice'),
  ('22222222-2222-2222-2222-222222222222', 'bob@example.com', 'Bob');

INSERT INTO runs (id, user_id, status) VALUES
  ('33333333-3333-3333-3333-333333333333', '11111111-1111-1111-1111-111111111111', 'queued');

\echo '=== 1. duplicate email, different case -> expect unique violation'
SAVEPOINT p; INSERT INTO users (email) VALUES ('ALICE@Example.com'); ROLLBACK TO p;

\echo '=== 2. blank email -> expect check violation'
SAVEPOINT p; INSERT INTO users (email) VALUES ('   '); ROLLBACK TO p;

\echo '=== 3. success run carrying a failure class -> expect check violation'
SAVEPOINT p; INSERT INTO runs (user_id, status, failure_class) VALUES ('22222222-2222-2222-2222-222222222222', 'succeeded', 'platform'); ROLLBACK TO p;

\echo '=== 4. failed run without a failure class -> expect check violation'
SAVEPOINT p; INSERT INTO runs (user_id, status) VALUES ('22222222-2222-2222-2222-222222222222', 'failed'); ROLLBACK TO p;

\echo '=== 5. two consumes for the same run -> expect unique violation'
INSERT INTO usage_ledger (user_id, run_id, delta, reason) VALUES ('11111111-1111-1111-1111-111111111111', '33333333-3333-3333-3333-333333333333', -1, 'run_start');
SAVEPOINT p; INSERT INTO usage_ledger (user_id, run_id, delta, reason) VALUES ('11111111-1111-1111-1111-111111111111', '33333333-3333-3333-3333-333333333333', -1, 'run_start'); ROLLBACK TO p;

\echo '=== 6. refund (+1) for the same run -> expect success'
INSERT INTO usage_ledger (user_id, run_id, delta, reason) VALUES ('11111111-1111-1111-1111-111111111111', '33333333-3333-3333-3333-333333333333', 1, 'refund_platform_failure');

\echo '=== 7. delta = 0 -> expect check violation'
SAVEPOINT p; INSERT INTO usage_ledger (user_id, run_id, delta, reason) VALUES ('11111111-1111-1111-1111-111111111111', '33333333-3333-3333-3333-333333333333', 0, 'noop'); ROLLBACK TO p;

\echo '=== 8. UPDATE usage_ledger -> expect append-only trigger'
SAVEPOINT p; UPDATE usage_ledger SET reason = 'tampered'; ROLLBACK TO p;

\echo '=== 9. DELETE usage_ledger -> expect append-only trigger'
SAVEPOINT p; DELETE FROM usage_ledger; ROLLBACK TO p;

\echo '=== 10. audit_log UPDATE / DELETE -> expect append-only trigger'
INSERT INTO audit_log (actor_user_id, action, target_type, target_id) VALUES ('11111111-1111-1111-1111-111111111111', 'user.suspend', 'user', '22222222-2222-2222-2222-222222222222');
SAVEPOINT p; UPDATE audit_log SET action = 'tampered'; ROLLBACK TO p;
SAVEPOINT p; DELETE FROM audit_log; ROLLBACK TO p;

\echo '=== 11. second live subscription for the same user -> expect unique violation'
INSERT INTO subscriptions (user_id, plan_id, provider, provider_customer_id, provider_subscription_id, status, current_period_end) VALUES ('11111111-1111-1111-1111-111111111111', 'pro', 'razorpay', 'cust_1', 'sub_1', 'active', now() + interval '30 days');
SAVEPOINT p; INSERT INTO subscriptions (user_id, plan_id, provider, provider_customer_id, provider_subscription_id, status, current_period_end) VALUES ('11111111-1111-1111-1111-111111111111', 'team', 'razorpay', 'cust_1', 'sub_2', 'active', now() + interval '30 days'); ROLLBACK TO p;

\echo '=== 12. canceled + active subscription for the same user -> expect success'
SAVEPOINT p;
UPDATE subscriptions SET status = 'canceled' WHERE provider_subscription_id = 'sub_1';
INSERT INTO subscriptions (user_id, plan_id, provider, provider_customer_id, provider_subscription_id, status, current_period_end) VALUES ('11111111-1111-1111-1111-111111111111', 'team', 'razorpay', 'cust_1', 'sub_2', 'active', now() + interval '30 days');
ROLLBACK TO p;

\echo '=== 13. duplicate provider subscription id -> expect unique violation'
SAVEPOINT p; INSERT INTO subscriptions (user_id, plan_id, provider, provider_customer_id, provider_subscription_id, status, current_period_end) VALUES ('22222222-2222-2222-2222-222222222222', 'free', 'razorpay', 'cust_2', 'sub_1', 'active', now() + interval '30 days'); ROLLBACK TO p;

\echo '=== 14. duplicate webhook event id -> expect unique violation'
INSERT INTO webhook_events (provider, provider_event_id) VALUES ('razorpay', 'evt_1');
SAVEPOINT p; INSERT INTO webhook_events (provider, provider_event_id) VALUES ('razorpay', 'evt_1'); ROLLBACK TO p;

\echo '=== 15. duplicate (provider, provider_account_id) -> expect unique violation'
INSERT INTO accounts (user_id, provider, provider_account_id) VALUES ('11111111-1111-1111-1111-111111111111', 'github', '42');
SAVEPOINT p; INSERT INTO accounts (user_id, provider, provider_account_id) VALUES ('22222222-2222-2222-2222-222222222222', 'github', '42'); ROLLBACK TO p;

\echo '=== 16. delete a user that owns runs -> expect FK restrict'
SAVEPOINT p; DELETE FROM users WHERE id = '11111111-1111-1111-1111-111111111111'; ROLLBACK TO p;

\echo '=== 17. sessions cascade when the user row is deleted'
INSERT INTO users (id, email) VALUES ('44444444-4444-4444-4444-444444444444', 'carol@example.com');
INSERT INTO sessions (id, user_id, expires_at) VALUES ('sess_hash_carol', '44444444-4444-4444-4444-444444444444', now() + interval '7 days');
DELETE FROM users WHERE id = '44444444-4444-4444-4444-444444444444';
SELECT count(*) AS carol_sessions_after_user_delete FROM sessions WHERE id = 'sess_hash_carol';

ROLLBACK;
