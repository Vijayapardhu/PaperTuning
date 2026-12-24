import { and, eq } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { jobs, runs } from "../db/schema";
import { HttpError } from "../lib/http";

type Db = NodePgDatabase<typeof schema>;

export type RecheckRunResult = { runId: string; jobId: string };

/**
 * Re-runs the quality gates on a `needs_review` run without re-running the
 * writer. The credit for the run was already consumed when it first started,
 * so re-check never writes to usage_ledger. Only a needs_review run whose free
 * re-check has not yet been used may be re-checked. The run and its job are
 * flipped back to queued in one transaction so a worker picks up the re-check.
 */
export async function recheckRun(
  db: Db,
  input: { userId: string; runId: string; now?: Date },
): Promise<RecheckRunResult> {
  const now = input.now ?? new Date();

  return db.transaction(async (tx) => {
    const [existing] = await tx
      .select({ id: runs.id, userId: runs.userId, status: runs.status, recheckUsed: runs.recheckUsed, inputs: runs.inputs })
      .from(runs)
      .where(eq(runs.id, input.runId))
      .limit(1);
    if (!existing || existing.userId !== input.userId) {
      throw new HttpError(404, "not_found", "No such run");
    }
    if (existing.status !== "needs_review") {
      throw new HttpError(
        409,
        "not_reviewable",
        `Only needs_review runs can be re-checked (this run is ${existing.status})`,
      );
    }
    if (existing.recheckUsed) {
      throw new HttpError(
        409,
        "recheck_already_used",
        "The free gates-only re-check has already been used for this run",
      );
    }

    // Mark the re-check as used and pass the flag through inputs so the worker
    // runs the CLI with --recheck-gates.
    const [updated] = await tx
      .update(runs)
      .set({
        recheckUsed: true,
        inputs: { ...(existing.inputs || {}), recheck_gates: true },
      })
      .where(and(eq(runs.id, input.runId), eq(runs.userId, input.userId)))
      .returning({ id: runs.id });

    if (!updated) {
      throw new HttpError(409, "recheck_conflict", "The run was modified concurrently");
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
      .where(and(eq(jobs.runId, input.runId), eq(jobs.status, "done")))
      .returning({ id: jobs.id });

    if (reset.length === 0) {
      throw new HttpError(
        409,
        "job_not_reviewable",
        "The run's job is not in a done state",
      );
    }

    return { runId: input.runId, jobId: reset[0]!.id };
  });
}
