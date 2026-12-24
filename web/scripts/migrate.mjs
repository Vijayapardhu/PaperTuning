#!/usr/bin/env node
// Apply drizzle migrations with real error output (drizzle-kit's spinner hides
// failures when there is no TTY, and it reports exit 1 with no message).
//
//   node scripts/migrate.mjs [--url <postgres-url>]

import path from "node:path";
import { fileURLToPath } from "node:url";

import dotenv from "dotenv";
import { drizzle } from "drizzle-orm/node-postgres";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import pg from "pg";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, "..");
dotenv.config({ path: path.join(root, ".env") });
dotenv.config({ path: path.join(root, ".env.local") });

const urlIndex = process.argv.indexOf("--url");
const url = urlIndex === -1 ? process.env.DATABASE_URL : process.argv[urlIndex + 1];
if (!url) {
  console.error("DATABASE_URL is not set (or pass --url)");
  process.exit(2);
}

const client = new pg.Client({ connectionString: url });
await client.connect();
try {
  await migrate(drizzle(client), { migrationsFolder: path.join(root, "drizzle") });
  const rows = await client.query(
    "select count(*)::int as n from drizzle.__drizzle_migrations",
  );
  console.log(`migrations applied; journal rows: ${rows.rows[0].n}`);
} catch (error) {
  console.error("migration failed:", error);
  process.exitCode = 1;
} finally {
  await client.end();
}
