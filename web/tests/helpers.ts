import { sql } from "drizzle-orm";
import { drizzle, type NodePgDatabase } from "drizzle-orm/node-postgres";
import pg from "pg";
import { users } from "../src/db/schema";
import * as schema from "../src/db/schema";

export type TestDb = NodePgDatabase<typeof schema>;

export function openTestDb(): { db: TestDb; close: () => Promise<void> } {
  const connectionString = process.env.TEST_DATABASE_URL;
  if (!connectionString) throw new Error("TEST_DATABASE_URL is not set");
  const pool = new pg.Pool({ connectionString, max: 4 });
  return {
    db: drizzle(pool, { schema }),
    close: () => pool.end(),
  };
}

/** Everything hangs off users; TRUNCATE CASCADE clears all dependent tables. */
export async function resetDatabase(db: TestDb): Promise<void> {
  // rate_limits has no FK, so it is cleared explicitly.
  await db.execute(sql`truncate table rate_limits`);
  await db.execute(sql`truncate table users cascade`);
  // providers is independent of users; clear it too so tests start clean.
  await db.execute(sql`truncate table providers`);
  // templates is independent of users; clear it too so tests start clean.
  await db.execute(sql`truncate table templates`);
  // papers and run_similarity are independent of users; clear them too.
  // run_similarity references papers, so use CASCADE.
  await db.execute(sql`truncate table run_similarity, papers cascade`);
}

export async function createUser(
  db: TestDb,
  email: string,
  name: string | null = null,
  role: "user" | "admin" = "user",
): Promise<{ id: string; email: string }> {
  const [row] = await db.insert(users).values({ email, name, role }).returning();
  if (!row) throw new Error("user insert returned no row");
  return { id: row.id, email: row.email };
}
