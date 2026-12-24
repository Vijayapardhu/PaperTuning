import { config } from "dotenv";
import { migrate } from "drizzle-orm/node-postgres/migrator";
import pg from "pg";
import { drizzle } from "drizzle-orm/node-postgres";

config({ path: ".env.test", override: true });

if (!process.env.TEST_DATABASE_URL) {
  throw new Error("TEST_DATABASE_URL is not set; refusing to run tests");
}

process.env.DATABASE_URL = process.env.TEST_DATABASE_URL;

const pool = new pg.Pool({ connectionString: process.env.TEST_DATABASE_URL });
await migrate(drizzle(pool), { migrationsFolder: "./drizzle" });
await pool.end();
