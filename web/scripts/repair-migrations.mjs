#!/usr/bin/env node
// Bring drizzle's migration journal in line with a database whose schema was
// created before the journal recorded every file.
//
//   node scripts/repair-migrations.mjs --through 0008_phase1_artifacts_providers
//
// For every journal entry up to and including `--through`, insert its
// (sha256 of the .sql file, journal.when) row into drizzle.__drizzle_migrations
// if it is not there yet. Nothing is executed against the schema: this only
// records what has already been applied, so `drizzle-kit migrate` can then
// apply exactly the remaining files. Idempotent.

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import dotenv from "dotenv";
import pg from "pg";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, "..");
dotenv.config({ path: path.join(root, ".env") });
dotenv.config({ path: path.join(root, ".env.local") });

const throughIndex = process.argv.indexOf("--through");
if (throughIndex === -1 || !process.argv[throughIndex + 1]) {
  console.error("usage: node scripts/repair-migrations.mjs --through <tag>");
  process.exit(2);
}
const through = process.argv[throughIndex + 1];

const url = process.env.DATABASE_URL;
if (!url) {
  console.error("DATABASE_URL is not set");
  process.exit(2);
}

const drizzleDir = path.join(root, "drizzle");
const journal = JSON.parse(fs.readFileSync(path.join(drizzleDir, "meta", "_journal.json"), "utf8"));
const stopAt = journal.entries.findIndex((entry) => entry.tag === through);
if (stopAt === -1) {
  console.error(`journal has no entry tagged ${through}`);
  process.exit(2);
}

const entries = journal.entries.slice(0, stopAt + 1).map((entry) => {
  const sql = fs.readFileSync(path.join(drizzleDir, `${entry.tag}.sql`), "utf8");
  return {
    tag: entry.tag,
    hash: crypto.createHash("sha256").update(sql).digest("hex"),
    when: entry.when,
  };
});

const client = new pg.Client({ connectionString: url });
await client.connect();
try {
  await client.query("CREATE SCHEMA IF NOT EXISTS drizzle");
  await client.query(`CREATE TABLE IF NOT EXISTS drizzle.__drizzle_migrations (
    id SERIAL PRIMARY KEY,
    hash text NOT NULL,
    created_at bigint
  )`);
  let inserted = 0;
  for (const entry of entries) {
    const exists = await client.query("SELECT 1 FROM drizzle.__drizzle_migrations WHERE hash = $1", [
      entry.hash,
    ]);
    if (exists.rowCount > 0) continue;
    await client.query("INSERT INTO drizzle.__drizzle_migrations (hash, created_at) VALUES ($1, $2)", [
      entry.hash,
      entry.when,
    ]);
    inserted += 1;
    console.log(`recorded ${entry.tag}`);
  }
  const total = await client.query("SELECT count(*)::int AS n FROM drizzle.__drizzle_migrations");
  console.log(`recorded ${inserted} migration(s); journal rows now ${total.rows[0].n}`);
} finally {
  await client.end();
}
