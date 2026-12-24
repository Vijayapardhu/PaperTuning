import { eq } from "drizzle-orm";
import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";
import { closeAccount } from "../src/account/close";
import { createSession, readSession } from "../src/auth/session-core";
import type { BillingClient } from "../src/billing/razorpay";
import { HttpError } from "../src/lib/http";
import { decryptSecret, encryptSecret, lastFour } from "../src/lib/byok";
import {
  artifacts,
  auditLog,
  byokKeys,
  runs,
  sessions,
  subscriptions,
  usageLedger,
  users,
} from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "198.51.100.9", userAgent: "curl/8.14.1" };
const T0 = new Date();

let db: TestDb;
let close: () => Promise<void>;

beforeEach(async () => {
  if (!db) {
    const opened = openTestDb();
    db = opened.db;
    close = opened.close;
  }
  await resetDatabase(db);
});

afterAll(async () => {
  await close?.();
});

async function seedAccount(
  email: string,
  options: { withSubscription?: boolean } = {},
): Promise<{ userId: string; token: string; runId: string; subscriptionId: string | null }> {
  const user = await createUser(db, email, "Owner");
  const { token } = await createSession(db, { userId: user.id, client, now: T0 });
  const [run] = await db
    .insert(runs)
    .values({ userId: user.id, inputs: { topic: "hello" }, outputs: { paper: "draft" } })
    .returning();
  if (!run) throw new Error("run insert returned no row");
  await db.insert(artifacts).values({
    userId: user.id,
    runId: run.id,
    kind: "final_pdf",
    storagePath: `runs/${run.id}/final.pdf`,
  });
  await db.insert(usageLedger).values({
    userId: user.id,
    runId: run.id,
    delta: -1,
    reason: "run",
  });
  await db.insert(byokKeys).values({
    userId: user.id,
    provider: "nvidia",
    cipherText: encryptSecret("nvapi-test-key-value-1234"),
    last4: "1234",
  });

  let subscriptionId: string | null = null;
  if (options.withSubscription) {
    const [sub] = await db
      .insert(subscriptions)
      .values({
        userId: user.id,
        planId: "pro",
        provider: "razorpay",
        providerCustomerId: `cust_${user.id}`,
        providerSubscriptionId: `sub_${user.id}`,
        status: "active",
        currentPeriodEnd: new Date(T0.getTime() + 30 * 86_400_000),
      })
      .returning({ id: subscriptions.id });
    subscriptionId = sub?.id ?? null;
  }

  return { userId: user.id, token, runId: run.id, subscriptionId };
}

describe("account closure", () => {
  it("cancels billing before touching the database, then scrubs content", async () => {
    const { userId, token, runId, subscriptionId } = await seedAccount("closing@example.com", {
      withSubscription: true,
    });

    const observed: string[] = [];
    const billing: BillingClient = {
      async cancelSubscription(providerSubscriptionId: string) {
        observed.push(`cancel:${providerSubscriptionId}`);
        // Everything must still be untouched at the moment Razorpay is called.
        const [user] = await db.select().from(users).where(eq(users.id, userId));
        const [run] = await db.select().from(runs).where(eq(runs.id, runId));
        const liveSessions = await db.select().from(sessions).where(eq(sessions.userId, userId));
        const [sub] = await db.select().from(subscriptions).where(eq(subscriptions.id, subscriptionId!));
        observed.push(`user:${user?.status}`);
        observed.push(`run-inputs:${JSON.stringify(run?.inputs)}`);
        observed.push(`sessions-alive:${liveSessions.filter((s) => s.revokedAt === null).length}`);
        observed.push(`subscription:${sub?.status}`);
      },
    };

    const result = await closeAccount(db, userId, { billing, now: T0 });

    expect(observed).toEqual([
      `cancel:sub_${userId}`,
      "user:active",
      'run-inputs:{"topic":"hello"}',
      "sessions-alive:1",
      "subscription:active",
    ]);
    expect(result).toEqual({
      canceledSubscriptionId: `sub_${userId}`,
      revokedSessions: 1,
      deletedArtifacts: 1,
      deletedByokKeys: 1,
      scrubbedRuns: 1,
    });

    expect(await readSession(db, token, new Date(T0.getTime() + 1_000))).toBeNull();
    expect(await db.select().from(byokKeys).where(eq(byokKeys.userId, userId))).toHaveLength(0);
    expect(await db.select().from(artifacts).where(eq(artifacts.userId, userId))).toHaveLength(0);

    const [user] = await db.select().from(users).where(eq(users.id, userId));
    expect(user?.status).toBe("deleted");
    expect(user?.name).toBeNull();
    expect(user?.email).not.toBe("closing@example.com");
    expect(user?.email).toMatch(/^[0-9a-f]{64}$/);

    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.id).toBe(runId);
    expect(run?.inputs).toEqual({});
    expect(run?.outputs).toEqual({});
    expect(run?.scrubbedAt?.toISOString()).toBe(T0.toISOString());

    const [sub] = await db.select().from(subscriptions).where(eq(subscriptions.id, subscriptionId!));
    expect(sub?.status).toBe("canceled");

    const ledger = await db.select().from(usageLedger).where(eq(usageLedger.userId, userId));
    expect(ledger).toHaveLength(1);

    const [audit] = await db.select().from(auditLog).where(eq(auditLog.targetId, userId));
    expect(audit?.action).toBe("account.closed");
    expect(audit?.metadata).toMatchObject({ canceledSubscription: subscriptionId });
  });

  it("does not touch the database when Razorpay refuses the cancellation", async () => {
    const { userId, subscriptionId, runId } = await seedAccount("billing-fail@example.com", {
      withSubscription: true,
    });
    const billing: BillingClient = {
      async cancelSubscription() {
        throw new HttpError(502, "billing_cancel_failed", "Razorpay cancel returned HTTP 500");
      },
    };

    await expect(closeAccount(db, userId, { billing, now: T0 })).rejects.toThrow(
      /Razorpay cancel returned HTTP 500/,
    );

    const [sub] = await db.select().from(subscriptions).where(eq(subscriptions.id, subscriptionId!));
    expect(sub?.status).toBe("active");
    const [user] = await db.select().from(users).where(eq(users.id, userId));
    expect(user?.status).toBe("active");
    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.inputs).toEqual({ topic: "hello" });
  });

  it("skips the billing call when there is no live subscription", async () => {
    const { userId } = await seedAccount("free-close@example.com");
    const cancelSubscription = vi.fn(async () => undefined);

    const result = await closeAccount(db, userId, { billing: { cancelSubscription }, now: T0 });

    expect(cancelSubscription).not.toHaveBeenCalled();
    expect(result.canceledSubscriptionId).toBeNull();
  });

  it("refuses to close an account twice", async () => {
    const { userId } = await seedAccount("twice@example.com");
    const billing: BillingClient = { async cancelSubscription() {} };
    await closeAccount(db, userId, { billing, now: T0 });
    await expect(closeAccount(db, userId, { billing, now: T0 })).rejects.toThrow(/is not active/);
  });

  it("hashes the email to a tombstone and blocks re-registration with the same email", async () => {
    const { userId } = await seedAccount("tombstone@example.com");
    const billing: BillingClient = { async cancelSubscription() {} };
    await closeAccount(db, userId, { billing, now: T0 });

    const [user] = await db.select().from(users).where(eq(users.id, userId));
    expect(user?.email).toMatch(/^[0-9a-f]{64}$/);

    // Re-registration with the same email must be blocked by the tombstone.
    const { orchestraAdapter } = await import("../src/auth/adapter");
    const adapter = orchestraAdapter();
    const rawCreateUser = adapter.createUser;
    if (!rawCreateUser) throw new Error("adapter.createUser is not defined");
    const createUser = (rawCreateUser as unknown) as (u: { email: string; name: string }) => Promise<{ id: string; email: string }>;
    await expect(createUser({ email: "tombstone@example.com", name: "Re-register" })).rejects.toThrow(
      /already registered as a closed account/,
    );

    // A different email can still register.
    const fresh = await createUser({ email: "fresh@example.com", name: "Fresh" });
    expect(fresh.email).toBe("fresh@example.com");
  });
});
