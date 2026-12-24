import { and, eq } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { jobs, runs } from "../db/schema";
import { HttpError } from "../lib/http";

type Db = NodePgDatabase<typeof schema>;

export type ResumeRunResult = { runId: string; jobId: string };

/**
 * Re-queues a failed run so a worker continues it from its checkpoint.
 *
 * The credit for the run was already consumed when it first started, so resume
 * never writes to usage_ledger — continuing a run must not spend another credit.
 * Only a failed run may be resumed; anything else is a conflict. The run and its
 * job are flipped back to queued in one transaction, so a partial resume can
 * never leave a run queued with no claimable job.
 */
export async function resumeRun(
  db: Db,
  input: { userId: string; runId: string; now?: Date },
): Promise<ResumeRunResult> {
  const now = input.now ?? new Date();

  return db.transaction(async (tx) => {
    const requeued = await tx
      .update(runs)
      .set({ status: "queued", failureClass: null, finishedAt: null })
      .where(
        and(
          eq(runs.id, input.runId),
          eq(runs.userId, input.userId),
          eq(runs.status, "failed"),
        ),
      )
      .returning({ id: runs.id });

    if (requeued.length === 0) {
      const [existing] = await tx
        .select({ userId: runs.userId, status: runs.status })
        .from(runs)
        .where(eq(runs.id, input.runId))
        .limit(1);
      if (!existing || existing.userId !== input.userId) {
        throw new HttpError(404, "not_found", "No such run");
      }
      throw new HttpError(
        409,
        "not_resumable",
        `Only failed runs can be resumed (this run is ${existing.status})`,
      );
    }

    const reset = await tx
      .update(jobs)
      .set({
        status: "queued",
        lockedBy: null,
        lockedAt: null,
        finishedAt: null,
        runAfter: now,
      })
      .where(and(eq(jobs.runId, input.runId), eq(jobs.status, "failed")))
      .returning({ id: jobs.id });

    if (reset.length === 0) {
      throw new HttpError(
        409,
        "job_not_resumable",
        "The run's job is not in a failed state",
      );
    }

    return { runId: input.runId, jobId: reset[0]!.id };
  });
}
