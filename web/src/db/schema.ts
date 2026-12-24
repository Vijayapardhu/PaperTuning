import { sql } from "drizzle-orm";
import {
  check,
  index,
  integer,
  bigint,
  bigserial,
  jsonb,
  pgEnum,
  pgTable,
  primaryKey,
  text,
  timestamp,
  uniqueIndex,
  uuid,
  boolean,
} from "drizzle-orm/pg-core";

// ---------------------------------------------------------------------------
// Identity
// ---------------------------------------------------------------------------

export const userRole = pgEnum("user_role", ["user", "admin"]);
export const userStatus = pgEnum("user_status", ["active", "suspended", "deleted"]);
export const subscriptionStatus = pgEnum("subscription_status", [
  "trialing",
  "active",
  "past_due",
  "canceled",
]);

export const users = pgTable(
  "users",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    email: text("email").notNull(),
    emailVerifiedAt: timestamp("email_verified_at", { withTimezone: true }),
    name: text("name"),
    role: userRole("role").notNull().default("user"),
    status: userStatus("status").notNull().default("active"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    // Case-insensitive uniqueness: "A@x.com" and "a@x.com" are one identity.
    uniqueIndex("users_email_lower_unique").on(sql`lower(${t.email})`),
    check("users_email_not_blank", sql`length(btrim(${t.email})) > 0`),
  ],
);

export const accounts = pgTable(
  "accounts",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    provider: text("provider").notNull(),
    providerAccountId: text("provider_account_id").notNull(),
    accessToken: text("access_token"),
    refreshToken: text("refresh_token"),
    expiresAt: integer("expires_at"),
    tokenType: text("token_type"),
    scope: text("scope"),
    idToken: text("id_token"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("accounts_provider_account_unique").on(t.provider, t.providerAccountId),
    index("accounts_user_idx").on(t.userId),
  ],
);

// `id` is sha256(cookie value). The raw token never hits the database, so a
// database dump cannot be replayed as a session.
export const sessions = pgTable(
  "sessions",
  {
    id: text("id").primaryKey(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    lastSeenAt: timestamp("last_seen_at", { withTimezone: true }).notNull().defaultNow(),
    expiresAt: timestamp("expires_at", { withTimezone: true }).notNull(),
    ip: text("ip"),
    userAgent: text("user_agent"),
    revokedAt: timestamp("revoked_at", { withTimezone: true }),
  },
  (t) => [
    index("sessions_user_idx").on(t.userId),
    index("sessions_expires_idx").on(t.expiresAt),
  ],
);

// ---------------------------------------------------------------------------
// Billing
// ---------------------------------------------------------------------------

export const plans = pgTable(
  "plans",
  {
    id: text("id").primaryKey(),
    name: text("name").notNull(),
    monthlyRuns: integer("monthly_runs").notNull(),
    features: jsonb("features").$type<Record<string, boolean>>().notNull().default({}),
  },
  (t) => [check("plans_monthly_runs_nonneg", sql`${t.monthlyRuns} >= 0`)],
);

export const subscriptions = pgTable(
  "subscriptions",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    planId: text("plan_id")
      .notNull()
      .references(() => plans.id, { onDelete: "restrict" }),
    provider: text("provider").notNull(),
    providerCustomerId: text("provider_customer_id").notNull(),
    providerSubscriptionId: text("provider_subscription_id").notNull(),
    status: subscriptionStatus("status").notNull(),
    currentPeriodEnd: timestamp("current_period_end", { withTimezone: true }).notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("subscriptions_provider_subscription_unique").on(t.providerSubscriptionId),
    index("subscriptions_user_idx").on(t.userId),
    // At most one live subscription per user.
    uniqueIndex("subscriptions_one_live_per_user")
      .on(t.userId)
      .where(sql`${t.status} in ('trialing', 'active', 'past_due')`),
  ],
);

// ---------------------------------------------------------------------------
// Runs and artifacts
// ---------------------------------------------------------------------------

export const runStatus = pgEnum("run_status", [
  "queued",
  "running",
  "succeeded",
  "needs_review",
  "failed",
]);
export const failureClass = pgEnum("failure_class", [
  "platform",
  "user_byok",
  "user_input",
]);

export const runs = pgTable(
  "runs",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    status: runStatus("status").notNull().default("queued"),
    failureClass: failureClass("failure_class"),
    // The request payload the user submitted and the result. Both are nulled
    // (inputs -> {}, outputs -> null, scrubbed_at set) when an account is closed.
    inputs: jsonb("inputs").$type<Record<string, unknown>>().notNull().default({}),
    outputs: jsonb("outputs").$type<Record<string, unknown>>().notNull().default({}),
    scrubbedAt: timestamp("scrubbed_at", { withTimezone: true }),
    recheckUsed: boolean("recheck_used").notNull().default(false),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
    startedAt: timestamp("started_at", { withTimezone: true }),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
  },
  (t) => [
    index("runs_user_created_idx").on(t.userId, t.createdAt),
    check(
      "runs_failure_class_matches_status",
      sql`(${t.status} = 'failed') = (${t.failureClass} is not null)`,
    ),
  ],
);

export const artifacts = pgTable(
  "artifacts",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "restrict" }),
    kind: text("kind").notNull(),
    storagePath: text("storage_path").notNull(),
    sizeBytes: bigint("size_bytes", { mode: "number" }),
    sha256: text("sha256"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [index("artifacts_user_run_idx").on(t.userId, t.runId)],
);

// Unverified claims tracked during fact-check / number-provenance gates.
// A run cannot be marked succeeded while unresolved claims exist.
export const unverifiedClaimStatus = pgEnum("unverified_claim_status", [
  "unresolved",
  "confirmed",
  "removed",
  "generalized",
]);

export const unverifiedClaims = pgTable(
  "unverified_claims",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "cascade" }),
    location: text("location").notNull(),
    section: text("section"),
    text: text("text").notNull(),
    reason: text("reason").notNull(),
    status: unverifiedClaimStatus("status").notNull().default("unresolved"),
    resolution: text("resolution"),
    resolvedAt: timestamp("resolved_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("unverified_claims_run_idx").on(t.runId),
    index("unverified_claims_status_idx").on(t.status),
  ],
);

// Append-only per-run event log. The worker writes one row per quality gate so
// the user can watch gate results over the SSE stream; `id` is a monotonic
// bigserial so clients can resume from the last id they saw.
export const runEvents = pgTable(
  "run_events",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "cascade" }),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    // Per-run monotonic sequence assigned by the worker; the SSE `id:` field, so
    // a reconnect with Last-Event-ID resumes without gaps or duplicates.
    seq: integer("seq").notNull(),
    step: text("step"),
    level: text("level"),
    kind: text("kind").notNull(),
    // What the user reads in the UI; payload is for tooling.
    message: text("message").notNull(),
    payload: jsonb("payload").$type<Record<string, unknown>>().notNull().default({}),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("run_events_run_seq_idx").on(t.runId, t.seq),
    index("run_events_run_idx").on(t.runId, t.id),
  ],
);

// Append-only raw technical lines from the pipeline child process. Redacted and
// size-capped; admin-visible, with a sanitized "download technical log" for the
// user. `seq` is per-run monotonic.
export const runLogs = pgTable(
  "run_logs",
  {
    id: bigserial("id", { mode: "number" }).primaryKey(),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "cascade" }),
    seq: integer("seq").notNull(),
    ts: timestamp("ts", { withTimezone: true }).notNull().defaultNow(),
    message: text("message").notNull(),
  },
  (t) => [
    index("run_logs_run_idx").on(t.runId, t.id),
    uniqueIndex("run_logs_run_seq_idx").on(t.runId, t.seq),
  ],
);

// ---------------------------------------------------------------------------
// Ledgers and audit
// ---------------------------------------------------------------------------

// Append-only. Enforced by trigger in 0001_append_only.sql, so it holds for
// every role including the migration owner.
export const usageLedger = pgTable(
  "usage_ledger",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "restrict" }),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "restrict" }),
    delta: integer("delta").notNull(),
    reason: text("reason").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("usage_ledger_user_created_idx").on(t.userId, t.createdAt),
    check("usage_ledger_delta_is_unit", sql`${t.delta} in (-1, 1)`),
    check("usage_ledger_reason_not_blank", sql`length(btrim(${t.reason})) > 0`),
    // One consume row per run: the refund is a second row with reason 'refund'.
    uniqueIndex("usage_ledger_one_consume_per_run")
      .on(t.runId)
      .where(sql`${t.delta} = -1`),
  ],
);

export const auditLog = pgTable(
  "audit_log",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    actorUserId: uuid("actor_user_id").references(() => users.id, { onDelete: "restrict" }),
    action: text("action").notNull(),
    targetType: text("target_type").notNull(),
    targetId: text("target_id").notNull(),
    metadata: jsonb("metadata").$type<Record<string, unknown>>().notNull().default({}),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    index("audit_log_created_idx").on(t.createdAt),
    index("audit_log_actor_idx").on(t.actorUserId),
    index("audit_log_target_idx").on(t.targetType, t.targetId),
    check("audit_log_action_not_blank", sql`length(btrim(${t.action})) > 0`),
  ],
);

export const webhookEvents = pgTable(
  "webhook_events",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    provider: text("provider").notNull(),
    providerEventId: text("provider_event_id").notNull(),
    receivedAt: timestamp("received_at", { withTimezone: true }).notNull().defaultNow(),
    processedAt: timestamp("processed_at", { withTimezone: true }),
  },
  (t) => [uniqueIndex("webhook_events_provider_event_unique").on(t.providerEventId)],
);

// Required by Auth.js magic-link sign-in: the identifier is the email address,
// the token is the single-use link token.
export const verificationTokens = pgTable(
  "verification_tokens",
  {
    identifier: text("identifier").notNull(),
    token: text("token").notNull(),
    expires: timestamp("expires", { withTimezone: true }).notNull(),
  },
  (t) => [primaryKey({ columns: [t.identifier, t.token] })],
);

// ---------------------------------------------------------------------------
// Queue: Postgres jobs claimed with FOR UPDATE SKIP LOCKED. No Redis.
// ---------------------------------------------------------------------------

export const jobStatus = pgEnum("job_status", ["queued", "running", "done", "failed"]);

export const jobs = pgTable(
  "jobs",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "cascade" }),
    status: jobStatus("status").notNull().default("queued"),
    attempts: integer("attempts").notNull().default(0),
    // Earliest time the job may be claimed; pushes retries into the future.
    runAfter: timestamp("run_after", { withTimezone: true }).notNull().defaultNow(),
    lockedBy: text("locked_by"),
    lockedAt: timestamp("locked_at", { withTimezone: true }),
    finishedAt: timestamp("finished_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    // Exactly one job per run.
    uniqueIndex("jobs_run_unique").on(t.runId),
    index("jobs_claim_idx").on(t.status, t.runAfter, t.lockedAt),
    check("jobs_attempts_nonneg", sql`${t.attempts} >= 0`),
    // A running job must record who holds it and since when; that is what the
    // reclaim timeout is measured against.
    check(
      "jobs_running_has_lease",
      sql`${t.status} <> 'running' or (${t.lockedBy} is not null and ${t.lockedAt} is not null)`,
    ),
    check(
      "jobs_finished_has_timestamp",
      sql`${t.status} not in ('done', 'failed') or ${t.finishedAt} is not null`,
    ),
  ],
);

// ---------------------------------------------------------------------------
// Rate limiting: fixed-window counters in Postgres, one row per bucket.
// ---------------------------------------------------------------------------

export const rateLimits = pgTable(
  "rate_limits",
  {
    bucket: text("bucket").primaryKey(),
    windowStart: timestamp("window_start", { withTimezone: true }).notNull(),
    count: integer("count").notNull(),
  },
  (t) => [check("rate_limits_count_positive", sql`${t.count} > 0`)],
);

// ---------------------------------------------------------------------------
// Providers: catalog of inference providers, seeded from data. A provider is
// only usable after probe_provider passes (model list, bad key, completion).
// Group-1 rows get routingDynamic = true. No user-supplied base URLs.
// ---------------------------------------------------------------------------

export const providerAuth = pgEnum("provider_auth", [
  "bearer",
  "x-api-key",
  "x-goog-api-key",
  "query-key",
]);

export const providers = pgTable(
  "providers",
  {
    id: text("id").primaryKey(),
    name: text("name").notNull(),
    baseUrl: text("baseUrl").notNull(),
    auth: providerAuth("auth").notNull().default("bearer"),
    // Group-1 routers/gateways proxy dynamically per request; Group-2 inference
    // providers are pinned to a single model at run time.
    routingDynamic: boolean("routing_dynamic").notNull().default(false),
    enabled: boolean("enabled").notNull().default(false),
    verified: boolean("verified").notNull().default(false),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    check("providers_base_url_not_blank", sql`length(btrim(${t.baseUrl})) > 0`),
    check("providers_base_url_http", sql`${t.baseUrl} like 'https://%'`),
  ],
);

// Widen byok_keys so any probed provider can hold a key (nvidia/openai/gemini
// were the original three; the catalog now has more).
export const byokKeys = pgTable(
  "byok_keys",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    userId: uuid("user_id")
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    provider: text("provider").notNull(),
    cipherText: text("cipher_text").notNull(),
    last4: text("last4").notNull(),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    uniqueIndex("byok_keys_user_provider_unique").on(t.userId, t.provider),
    check("byok_keys_last4_length", sql`char_length(${t.last4}) = 4`),
    check("byok_keys_cipher_text_present", sql`char_length(${t.cipherText}) > 0`),
  ],
);

// ---------------------------------------------------------------------------
// Templates: admin-curated LaTeX templates. A template cannot be enabled
// unless compile_verified is true (proven by compiling a dummy paper inside
// the sandbox). User-uploaded .cls/.sty files are NOT accepted at launch.
// ---------------------------------------------------------------------------

export const templates = pgTable(
  "templates",
  {
    id: text("id").primaryKey(),
    name: text("name").notNull(),
    venue: text("venue").notNull(),
    year: integer("year").notNull(),
    filesPath: text("files_path").notNull(),
    previewImage: text("preview_image"),
    pageLimit: integer("page_limit"),
    columns: integer("columns").notNull().default(2),
    bibliographyStyle: text("bibliography_style").notNull().default("plain"),
    requiredSections: jsonb("required_sections")
      .$type<string[]>()
      .notNull()
      .default([]),
    anonymized: boolean("anonymized").notNull().default(false),
    enabled: boolean("enabled").notNull().default(false),
    compileVerified: boolean("compile_verified").notNull().default(false),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    check("templates_year_positive", sql`${t.year} > 0`),
    check("templates_columns_positive", sql`${t.columns} > 0`),
    check("templates_page_limit_positive", sql`${t.pageLimit} > 0`),
  ],
);

// ---------------------------------------------------------------------------
// Papers: similarity corpus for run-output plagiarism checking. A paper holds
// the full text extracted from a public source (arXiv, CVF, MDPI, etc.) plus
// metadata. Only sources that are freely fetchable without API keys are seeded
// automatically; paywalled sources (IEEE, Springer, etc.) require manual entry.
// ---------------------------------------------------------------------------

export const paperSource = pgEnum("paper_source", [
  "arxiv",
  "cvf",
  "mdpi",
  "preprints",
  "manual",
]);

export const papers = pgTable(
  "papers",
  {
    id: text("id").primaryKey(),
    source: paperSource("source").notNull(),
    sourceId: text("source_id").notNull(),
    title: text("title").notNull(),
    authors: jsonb("authors")
      .$type<string[]>()
      .notNull()
      .default([]),
    abstract: text("abstract"),
    fullText: text("full_text"),
    url: text("url").notNull(),
    fetchedAt: timestamp("fetched_at", { withTimezone: true }),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull()
      .defaultNow(),
  },
  (t) => [
    uniqueIndex("papers_source_source_id_unique").on(
      t.source,
      t.sourceId,
    ),
  ],
);

// ---------------------------------------------------------------------------
// Run similarity: results of comparing a run's outputs against the paper
// corpus. Similarity is computed with character-level n-gram Jaccard
// similarity; flagged passages are stored as JSON.
// ---------------------------------------------------------------------------

export const runSimilarity = pgTable(
  "run_similarity",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    runId: uuid("run_id")
      .notNull()
      .references(() => runs.id, { onDelete: "cascade" }),
    paperId: text("paper_id")
      .notNull()
      .references(() => papers.id, { onDelete: "cascade" }),
    similarity: integer("similarity").notNull(), // 0-100 percent
    flaggedPassages: jsonb("flagged_passages")
      .$type<unknown[]>()
      .notNull()
      .default([]),
    checkedAt: timestamp("checked_at", { withTimezone: true }).notNull()
      .defaultNow(),
  },
  (t) => [
    check("run_similarity_score_range", sql`${t.similarity} >= 0 AND ${t.similarity} <= 100`),
    uniqueIndex("run_similarity_run_paper_unique").on(
      t.runId,
      t.paperId,
    ),
  ],
);

// ---------------------------------------------------------------------------
// Waiting list: email signups on the landing page before launch. One row per
// email (case-insensitive). Rate-limited per email and per IP at the route.
// ---------------------------------------------------------------------------

export const waitlist = pgTable(
  "waitlist",
  {
    id: uuid("id").primaryKey().defaultRandom(),
    email: text("email").notNull(),
    source: text("source").notNull().default("landing"),
    createdAt: timestamp("created_at", { withTimezone: true }).notNull().defaultNow(),
  },
  (t) => [
    // Case-insensitive uniqueness: "A@x.com" and "a@x.com" are one signup.
    uniqueIndex("waitlist_email_lower_unique").on(sql`lower(${t.email})`),
    check("waitlist_email_not_blank", sql`length(btrim(${t.email})) > 0`),
    index("waitlist_created_idx").on(t.createdAt),
  ],
);
