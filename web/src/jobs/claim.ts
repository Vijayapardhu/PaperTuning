import { and, eq, sql } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { runs } from "../db/schema";

type Db = NodePgDatabase<typeof schema>;

export type ClaimedJob = {
  jobId: string;
  runId: string;
  attempts: number;
};

/** How long a worker may hold a job before another worker may take it over. */
export const DEFAULT_LEASE_MS = 60_000;

/**
 * Claims one job for this worker. A single statement with FOR UPDATE SKIP
 * LOCKED, so N workers never claim the same row and never queue behind each
 * other. A `running` job whose lease is older than `leaseMs` is claimable
 * again: that is how a run survives a worker that dies mid-run.
 */
export async function claimNextJob(
  db: Db,
  options: { workerId: string; now?: Date; leaseMs?: number },
): Promise<ClaimedJob | null> {
  const now = options.now ?? new Date();
  const staleBefore = new Date(now.getTime() - (options.leaseMs ?? DEFAULT_LEASE_MS));

  const result = await db.execute<{ id: string; run_id: string; attempts: number }>(sql`
    with claimable as (
      select j.id
      from jobs j
      where (j.status = 'queued' and j.run_after <= ${now})
         or (j.status = 'running' and j.locked_at < ${staleBefore})
      order by j.run_after
      limit 1
      for update skip locked
    )
    update jobs j
    set status = 'running',
        locked_by = ${options.workerId},
        locked_at = ${now},
        attempts = j.attempts + 1
    from claimable c
    where j.id = c.id
    returning j.id, j.run_id, j.attempts
  `);

  const row = result.rows[0];
  if (!row) return null;

  await db
    .update(runs)
    .set({ status: "running", startedAt: now })
    .where(and(eq(runs.id, row.run_id), eq(runs.status, "queued")));

  return { jobId: row.id, runId: row.run_id, attempts: Number(row.attempts) };
}
