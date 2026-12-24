import { createHash } from "node:crypto";
import { sql } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";

type Db = NodePgDatabase<typeof schema>;

export type RateLimitRule = {
  /** Bucket family; the subject is hashed and appended, so keys never hold emails or IPs. */
  name: string;
  limit: number;
  windowMs: number;
};

export type RateLimitResult = {
  allowed: boolean;
  remaining: number;
  retryAfterSeconds: number;
};

/**
 * Fixed-window counter in Postgres. The upsert is a single statement, so two
 * concurrent requests cannot both read `limit - 1` and both pass.
 */
export async function hitRateLimit(
  db: Db,
  rule: RateLimitRule,
  subject: string,
  now: Date = new Date(),
): Promise<RateLimitResult> {
  const bucket = `${rule.name}:${createHash("sha256").update(subject).digest("hex").slice(0, 32)}`;
  const windowFloor = new Date(now.getTime() - rule.windowMs);

  const result = await db.execute<{ count: number; window_start: Date }>(sql`
    insert into rate_limits (bucket, window_start, count)
    values (${bucket}, ${now}, 1)
    on conflict (bucket) do update set
      count = case when rate_limits.window_start <= ${windowFloor} then 1 else rate_limits.count + 1 end,
      window_start = case when rate_limits.window_start <= ${windowFloor} then ${now} else rate_limits.window_start end
    returning count, window_start
  `);

  const row = result.rows[0];
  if (!row) throw new Error("rate limit upsert returned no row");
  const windowStartedAt = new Date(row.window_start);
  const retryAfterMs = windowStartedAt.getTime() + rule.windowMs - now.getTime();
  return {
    allowed: row.count <= rule.limit,
    remaining: Math.max(0, rule.limit - row.count),
    retryAfterSeconds: Math.max(1, Math.ceil(retryAfterMs / 1000)),
  };
}
