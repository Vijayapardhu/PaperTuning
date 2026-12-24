import crypto from "node:crypto";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { handleRazorpayEvent, verifyRazorpaySignature } from "../src/billing/razorpay-webhook";
import { closeDb } from "../src/db/client";
import { subscriptions, webhookEvents } from "../src/db/schema";
import { eq } from "drizzle-orm";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const T0 = new Date();
const WEBHOOK_SECRET = "whsec_test_secret_12345";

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
  userId = (await createUser(db, "webhook@example.com")).id;
});

afterEach(async () => {
  await closeDb();
  vi.restoreAllMocks();
});

afterAll(async () => {
  await close?.();
});

function signBody(body: string, secret: string): string {
  return crypto.createHmac("sha256", secret).update(body, "utf8").digest("hex");
}

function makeEvent(
  event: string,
  subscriptionId: string | null = null,
): { id: string; event: string; payload?: { subscription?: { entity?: { id?: string } } } } {
  return {
    id: `evt_${Math.random().toString(36).slice(2)}`,
    event,
    ...(subscriptionId ? { payload: { subscription: { entity: { id: subscriptionId } } } } : {}),
  };
}

describe("verifyRazorpaySignature", () => {
  it("returns true for a valid signature", () => {
    const body = JSON.stringify({ id: "evt_1", event: "subscription.cancelled" });
    const signature = signBody(body, WEBHOOK_SECRET);
    expect(verifyRazorpaySignature(body, signature, WEBHOOK_SECRET)).toBe(true);
  });

  it("returns false for a wrong signature", () => {
    const body = JSON.stringify({ id: "evt_1", event: "subscription.cancelled" });
    expect(verifyRazorpaySignature(body, "bad_signature", WEBHOOK_SECRET)).toBe(false);
  });

  it("returns false for a missing signature", () => {
    const body = JSON.stringify({ id: "evt_1", event: "subscription.cancelled" });
    expect(verifyRazorpaySignature(body, null, WEBHOOK_SECRET)).toBe(false);
  });

  it("returns false for a wrong secret", () => {
    const body = JSON.stringify({ id: "evt_1", event: "subscription.cancelled" });
    const signature = signBody(body, "wrong_secret");
    expect(verifyRazorpaySignature(body, signature, WEBHOOK_SECRET)).toBe(false);
  });
});

describe("handleRazorpayEvent", () => {
  async function seedSubscription(
    status: "active" | "past_due" | "canceled" = "active",
    subscriptionId = `sub_${userId}`,
  ): Promise<void> {
    await db.insert(subscriptions).values({
      userId,
      planId: "pro",
      provider: "razorpay",
      providerCustomerId: `cust_${userId}`,
      providerSubscriptionId: subscriptionId,
      status,
      currentPeriodEnd: new Date(T0.getTime() + 30 * 86_400_000),
    });
  }

  it("marks subscription canceled on subscription.cancelled", async () => {
    await seedSubscription("active", "sub_cancel_test");
    const event = makeEvent("subscription.cancelled", "sub_cancel_test");
    await handleRazorpayEvent(db, event, T0);
    const [sub] = await db
      .select()
      .from(subscriptions)
      .where(eq(subscriptions.providerSubscriptionId, "sub_cancel_test"))
      .limit(1);
    expect(sub?.status).toBe("canceled");
  });

  it("marks subscription canceled on subscription.completed", async () => {
    await seedSubscription("active", "sub_complete_test");
    const event = makeEvent("subscription.completed", "sub_complete_test");
    await handleRazorpayEvent(db, event, T0);
    const [sub] = await db
      .select()
      .from(subscriptions)
      .where(eq(subscriptions.providerSubscriptionId, "sub_complete_test"))
      .limit(1);
    expect(sub?.status).toBe("canceled");
  });

  it("marks subscription active on subscription.activated", async () => {
    await seedSubscription("canceled", "sub_activate_test");
    const event = makeEvent("subscription.activated", "sub_activate_test");
    await handleRazorpayEvent(db, event, T0);
    const [sub] = await db
      .select()
      .from(subscriptions)
      .where(eq(subscriptions.providerSubscriptionId, "sub_activate_test"))
      .limit(1);
    expect(sub?.status).toBe("active");
  });

  it("is idempotent: same event id is stored once", async () => {
    const eventId = "evt_duplicate_test";
    const event = makeEvent("subscription.cancelled", "sub_dup_test");
    (event as { id: string }).id = eventId;
    await seedSubscription("active", "sub_dup_test");
    await handleRazorpayEvent(db, event, T0);
    await handleRazorpayEvent(db, event, T0);
    const rows = await db
      .select()
      .from(webhookEvents)
      .where(eq(webhookEvents.providerEventId, eventId));
    expect(rows).toHaveLength(1);
  });

  it("stores informational events without changing subscription status", async () => {
    await seedSubscription("active", "sub_info_test");
    const event = makeEvent("payment.captured", "sub_info_test");
    await handleRazorpayEvent(db, event, T0);
    const [sub] = await db
      .select()
      .from(subscriptions)
      .where(eq(subscriptions.providerSubscriptionId, "sub_info_test"))
      .limit(1);
    expect(sub?.status).toBe("active");
    const rows = await db
      .select()
      .from(webhookEvents)
      .where(eq(webhookEvents.providerEventId, event.id));
    expect(rows).toHaveLength(1);
    expect(rows[0]?.processedAt).not.toBeNull();
  });

  it("sets processedAt after handling", async () => {
    await seedSubscription("active", "sub_processed_test");
    const event = makeEvent("subscription.cancelled", "sub_processed_test");
    await handleRazorpayEvent(db, event, T0);
    const [row] = await db
      .select()
      .from(webhookEvents)
      .where(eq(webhookEvents.providerEventId, event.id))
      .limit(1);
    expect(row?.processedAt?.toISOString()).toBe(T0.toISOString());
  });
});

describe("POST /api/webhooks/razorpay", () => {
  it("route handler module is importable", async () => {
    const { POST } = await import("../src/app/api/webhooks/razorpay/route");
    expect(typeof POST).toBe("function");
  });
});
