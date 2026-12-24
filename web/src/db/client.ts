import { drizzle, type NodePgDatabase } from "drizzle-orm/node-postgres";
import pg from "pg";
import * as schema from "./schema";

let database: NodePgDatabase<typeof schema> | undefined;
let pool: pg.Pool | undefined;

export function getDb(): NodePgDatabase<typeof schema> {
  if (database) return database;
  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) throw new Error("DATABASE_URL is not set");
  pool = new pg.Pool({ connectionString, max: 10 });
  database = drizzle(pool, { schema });
  return database;
}

/** Test-only: drops the singleton so the next getDb() opens a fresh pool. */
export async function closeDb(): Promise<void> {
  if (!database) return;
  await pool?.end();
  database = undefined;
  pool = undefined;
}
