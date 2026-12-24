/**
 * The migration chain must describe the schema on its own: applying it to an
 * empty database has to produce every table drizzle knows about. This test
 * creates a throwaway database, runs the real migrations, and compares the
 * result with the journal, so a hand-applied DDL statement can never again
 * stand in for a migration.
 */
import fs from "node:fs";
import path from "node:path";

import { drizzle } from "drizzle-orm/node-postgres";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import pg from "pg";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

const TEST_DATABASE_URL = process.env.TEST_DATABASE_URL;
if (!TEST_DATABASE_URL) throw new Error("TEST_DATABASE_URL is not set");

const DRIZZLE_DIR = path.join(process.cwd(), "drizzle");
const DB_NAME = `paper_orchestra_migcheck_${process.pid}`;

function adminUrl(url: string): string {
  const parsed = new URL(url);
  parsed.pathname = "/postgres";
  return parsed.toString();
}

function withDbName(url: string, name: string): string {
  const parsed = new URL(url);
  parsed.pathname = `/${name}`;
  return parsed.toString();
}

describe("migrations", () => {
  let admin: pg.Client;
  let client: pg.Client;

  beforeAll(async () => {
    admin = new pg.Client({ connectionString: adminUrl(TEST_DATABASE_URL) });
    await admin.connect();
    await admin.query(`DROP DATABASE IF EXISTS ${DB_NAME}`);
    await admin.query(`CREATE DATABASE ${DB_NAME}`);

    client = new pg.Client({ connectionString: withDbName(TEST_DATABASE_URL, DB_NAME) });
    await client.connect();
    await migrate(drizzle(client), { migrationsFolder: DRIZZLE_DIR });
  }, 60_000);

  afterAll(async () => {
    await client?.end();
    await admin?.query(`DROP DATABASE IF EXISTS ${DB_NAME} WITH (FORCE)`);
    await admin?.end();
  }, 30_000);

  it("creates every table the journal's migrations define", async () => {
    const { rows } = await client.query<{ table_name: string }>(
      "select table_name from information_schema.tables where table_schema='public' order by table_name",
    );
    expect(rows.map((r) => r.table_name)).toEqual([
      "accounts",
      "artifacts",
      "audit_log",
      "byok_keys",
      "jobs",
      "papers",
      "plans",
      "providers",
      "rate_limits",
      "run_events",
      "run_logs",
      "run_similarity",
      "runs",
      "sessions",
      "subscriptions",
      "templates",
      "usage_ledger",
      "users",
      "verification_tokens",
      "waitlist",
      "webhook_events",
    ]);
  });

  it("records exactly the journal's entries", async () => {
    const journal = JSON.parse(
      fs.readFileSync(path.join(DRIZZLE_DIR, "meta", "_journal.json"), "utf8"),
    );
    const { rows } = await client.query<{ n: number }>(
      "select count(*)::int as n from drizzle.__drizzle_migrations",
    );
    expect(rows[0]?.n).toBe(journal.entries.length);
  });

  it("gives run_events the per-run sequence and its unique index", async () => {
    const columns = await client.query<{ column_name: string }>(
      "select column_name from information_schema.columns where table_name='run_events' order by ordinal_position",
    );
    expect(columns.rows.map((r) => r.column_name)).toEqual([
      "id",
      "run_id",
      "user_id",
      "seq",
      "kind",
      "message",
      "payload",
      "created_at",
      "step",
      "level",
    ]);
    const { rows } = await client.query<{ indexname: string }>(
      "select indexname from pg_indexes where tablename='run_events'",
    );
    expect(rows.map((r) => r.indexname).sort()).toEqual([
      "run_events_pkey",
      "run_events_run_idx",
      "run_events_run_seq_idx",
    ]);
  });

  it("enforces (run_id, seq) uniqueness", async () => {
    const user = await client.query<{ id: string }>(
      "insert into users (email) values ('migcheck@example.com') returning id",
    );
    const userId = user.rows[0]!.id;
    const run = await client.query<{ id: string }>(
      "insert into runs (user_id, status) values ($1, 'queued') returning id",
      [userId],
    );
    const runId = run.rows[0]!.id;
    await client.query(
      "insert into run_events (run_id, user_id, seq, kind, message) values ($1, $2, 1, 'gate', 'ok')",
      [runId, userId],
    );
    await expect(
      client.query(
        "insert into run_events (run_id, user_id, seq, kind, message) values ($1, $2, 1, 'gate', 'dup')",
        [runId, userId],
      ),
    ).rejects.toThrow(/run_events_run_seq_idx/);
  });
});
