import { and, eq, gte, inArray, sql } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { jobs, plans, runs, subscriptions, usageLedger } from "../db/schema";
import { HttpError } from "../lib/http";

type Db = NodePgDatabase<typeof schema>;

export type StartRunResult = {
  runId: string;
  jobId: string;
  remaining: number;
};

/** Allowance windows are calendar months in UTC. */
export function periodStart(now: Date): Date {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1));
}

/**
 * Starts a run in exactly one transaction: consume one credit, insert the run
 * (queued), insert its job. The advisory lock makes "read balance, then insert"
 * atomic per user, so two concurrent starts cannot both spend the last credit.
 */
export async function startRun(
  db: Db,
  input: { userId: string; inputs: Record<string, unknown>; now?: Date },
): Promise<StartRunResult> {
  const now = input.now ?? new Date();
  const since = periodStart(now);

  return db.transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${input.userId}))`);

    const [live] = await tx
      .select({
        planId: subscriptions.planId,
        provider: subscriptions.provider,
        providerSubscriptionId: subscriptions.providerSubscriptionId,
      })
      .from(subscriptions)
      .where(
        and(
          eq(subscriptions.userId, input.userId),
          inArray(subscriptions.status, ["trialing", "active", "past_due"]),
        ),
      )
      .limit(1);

    const planId = live?.planId ?? "free";
    const [plan] = await tx.select().from(plans).where(eq(plans.id, planId)).limit(1);
    if (!plan) throw new HttpError(500, "plan_missing", `Plan "${planId}" is not configured`);

    // Paid plans require an active Razorpay subscription. Free runs without one.
    if (plan.id !== "free") {
      if (!live || live.provider !== "razorpay" || !live.providerSubscriptionId) {
        throw new HttpError(
          402,
          "subscription_required",
          `The ${plan.id} plan requires an active Razorpay subscription to start runs`,
        );
      }
    }

    const [usage] = await tx
      .select({ balance: sql<number>`coalesce(sum(${usageLedger.delta}), 0)::int` })
      .from(usageLedger)
      .where(and(eq(usageLedger.userId, input.userId), gte(usageLedger.createdAt, since)));

    // Consumes are -1 rows, refunds +1: the balance is the negated sum.
    const used = -(usage?.balance ?? 0);
    if (used + 1 > plan.monthlyRuns) {
      throw new HttpError(
        402,
        "insufficient_credits",
        `The ${plan.id} plan allows ${plan.monthlyRuns} runs per month and ${used} are used`,
      );
    }

    const [run] = await tx
      .insert(runs)
      .values({ userId: input.userId, status: "queued", inputs: input.inputs, createdAt: now })
      .returning({ id: runs.id });
    if (!run) throw new Error("run insert returned no row");

    await tx.insert(usageLedger).values({
      userId: input.userId,
      runId: run.id,
      delta: -1,
      reason: "run",
      createdAt: now,
    });

    const [job] = await tx
      .insert(jobs)
      .values({ runId: run.id, runAfter: now, createdAt: now })
      .returning({ id: jobs.id });
    if (!job) throw new Error("job insert returned no row");

    return { runId: run.id, jobId: job.id, remaining: plan.monthlyRuns - used - 1 };
  });
}
