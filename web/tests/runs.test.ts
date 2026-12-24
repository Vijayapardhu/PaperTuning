import { and, eq } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { claimNextJob } from "../src/jobs/claim";
import { closeDb } from "../src/db/client";
import { jobs, plans, runs, subscriptions, usageLedger } from "../src/db/schema";
import { startRun } from "../src/runs/start";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const T0 = new Date();

let db: TestDb;
let close: () => Promise<void>;
let userId: string;

beforeEach(async () => {
  if (!db) {
    const opened = openTestDb();
    db = opened.db;
    close = opened.close;
  }
  await resetDatabase(db);
  userId = (await createUser(db, "runner@example.com")).id;
});

afterEach(async () => {
  await closeDb();
});

afterAll(async () => {
  await close?.();
});

async function counts(): Promise<{ runs: number; ledger: number; jobs: number }> {
  const [runRows, ledgerRows, jobRows] = await Promise.all([
    db.select().from(runs).where(eq(runs.userId, userId)),
    db.select().from(usageLedger).where(eq(usageLedger.userId, userId)),
    db.select({ id: jobs.id }).from(jobs),
  ]);
  return { runs: runRows.length, ledger: ledgerRows.length, jobs: jobRows.length };
}

describe("startRun", () => {
  it("writes run, ledger row and job in one transaction", async () => {
    const result = await startRun(db, { userId, inputs: { topic: "t" }, now: T0 });

    const [run] = await db.select().from(runs).where(eq(runs.id, result.runId));
    const [ledger] = await db.select().from(usageLedger).where(eq(usageLedger.runId, result.runId));
    const [job] = await db.select().from(jobs).where(eq(jobs.runId, result.runId));

    expect(run?.status).toBe("queued");
    expect(run?.inputs).toEqual({ topic: "t" });
    expect(ledger?.delta).toBe(-1);
    expect(job?.status).toBe("queued");
    expect(result.remaining).toBe(2);
  });

  it("two concurrent starts at the last credit: exactly one succeeds", async () => {
    const [plan] = await db.execute<{ monthly_runs: number }>(
      // The seeded free plan.
      (await import("drizzle-orm")).sql`select monthly_runs from plans where id = 'free'`,
    ).then((r) => r.rows);
    expect(plan?.monthly_runs).toBe(3);

    await startRun(db, { userId, inputs: {}, now: T0 });
    await startRun(db, { userId, inputs: {}, now: T0 });

    const results = await Promise.allSettled([
      startRun(db, { userId, inputs: { attempt: 1 }, now: T0 }),
      startRun(db, { userId, inputs: { attempt: 2 }, now: T0 }),
    ]);

    expect(results.filter((result) => result.status === "fulfilled")).toHaveLength(1);
    const rejected = results.filter((result) => result.status === "rejected");
    expect(rejected).toHaveLength(1);
    expect((rejected[0] as PromiseRejectedResult).reason).toMatchObject({
      status: 402,
      code: "insufficient_credits",
    });

    expect(await counts()).toEqual({ runs: 3, ledger: 3, jobs: 3 });
  });

  it("a failed start leaves no run, ledger row or job behind", async () => {
    for (let i = 0; i < 3; i += 1) await startRun(db, { userId, inputs: {}, now: T0 });

    await expect(startRun(db, { userId, inputs: {}, now: T0 })).rejects.toMatchObject({
      code: "insufficient_credits",
    });
    expect(await counts()).toEqual({ runs: 3, ledger: 3, jobs: 3 });
  });
});

describe("claimNextJob", () => {
  it("hands two concurrent claims two different jobs", async () => {
    await startRun(db, { userId, inputs: {}, now: T0 });
    await startRun(db, { userId, inputs: {}, now: T0 });

    const [a, b] = await Promise.all([
      claimNextJob(db, { workerId: "w1", now: T0 }),
      claimNextJob(db, { workerId: "w2", now: T0 }),
    ]);

    expect(a).not.toBeNull();
    expect(b).not.toBeNull();
    expect(a?.jobId).not.toBe(b?.jobId);
    expect(await claimNextJob(db, { workerId: "w3", now: T0 })).toBeNull();
  });

  it("reclaims a run whose worker died, but only after the lease expires", async () => {
    const started = await startRun(db, { userId, inputs: {}, now: T0 });
    const first = await claimNextJob(db, { workerId: "doomed", now: T0, leaseMs: 60_000 });
    expect(first?.jobId).toBe(started.jobId);
    expect(first?.attempts).toBe(1);

    const tooSoon = new Date(T0.getTime() + 59_000);
    expect(await claimNextJob(db, { workerId: "next", now: tooSoon, leaseMs: 60_000 })).toBeNull();

    const afterLease = new Date(T0.getTime() + 61_000);
    const reclaimed = await claimNextJob(db, {
      workerId: "next",
      now: afterLease,
      leaseMs: 60_000,
    });
    expect(reclaimed?.jobId).toBe(started.jobId);
    expect(reclaimed?.attempts).toBe(2);

    const [job] = await db.select().from(jobs).where(eq(jobs.id, started.jobId));
    expect(job?.lockedBy).toBe("next");
    expect(job?.lockedAt?.toISOString()).toBe(afterLease.toISOString());
  });

  it("does not claim a job scheduled for the future", async () => {
    const started = await startRun(db, { userId, inputs: {}, now: T0 });
    const later = new Date(T0.getTime() + 60_000);
    await db
      .update(jobs)
      .set({ runAfter: later })
      .where(and(eq(jobs.id, started.jobId)));

    expect(await claimNextJob(db, { workerId: "w", now: T0 })).toBeNull();
    expect(await claimNextJob(db, { workerId: "w", now: later })).not.toBeNull();
  });

  it("marks the run running when its job is claimed", async () => {
    const started = await startRun(db, { userId, inputs: {}, now: T0 });
    await claimNextJob(db, { workerId: "w", now: T0 });
    const [run] = await db.select().from(runs).where(eq(runs.id, started.runId));
    expect(run?.status).toBe("running");
    expect(run?.startedAt?.toISOString()).toBe(T0.toISOString());
  });
});

describe("startRun Razorpay gating", () => {
  async function seedProSubscription(
    provider: string | null = null,
    providerSubscriptionId: string = "",
  ): Promise<void> {
    const [proPlan] = await db
      .select()
      .from(plans)
      .where(eq(plans.id, "pro"))
      .limit(1);
    if (!proPlan) throw new Error("pro plan not seeded");

    await db.insert(subscriptions).values({
      userId,
      planId: "pro",
      provider: provider ?? "razorpay",
      providerCustomerId: `cust_${userId}`,
      providerSubscriptionId,
      status: "active",
      currentPeriodEnd: new Date(T0.getTime() + 30 * 86_400_000),
    });
  }

  it("free plan starts without any subscription", async () => {
    const result = await startRun(db, { userId, inputs: {}, now: T0 });
    expect(result.runId).toBeDefined();
  });

  it("pro plan without Razorpay subscription is rejected with 402", async () => {
    await seedProSubscription("manual", "");
    await expect(startRun(db, { userId, inputs: {}, now: T0 })).rejects.toMatchObject({
      status: 402,
      code: "subscription_required",
    });
  });

  it("pro plan with Razorpay subscription starts successfully", async () => {
    await seedProSubscription("razorpay", `sub_${userId}`);
    const result = await startRun(db, { userId, inputs: {}, now: T0 });
    expect(result.runId).toBeDefined();
    const [run] = await db.select().from(runs).where(eq(runs.id, result.runId));
    expect(run?.status).toBe("queued");
  });

  it("pro plan with Razorpay subscription but no subscription ID is rejected", async () => {
    await seedProSubscription("razorpay", "");
    await expect(startRun(db, { userId, inputs: {}, now: T0 })).rejects.toMatchObject({
      status: 402,
      code: "subscription_required",
    });
  });
});
