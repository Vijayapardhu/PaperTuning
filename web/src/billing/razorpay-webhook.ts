import crypto from "node:crypto";
import { and, eq, inArray } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { subscriptions, webhookEvents } from "../db/schema";
import { HttpError } from "../lib/http";

type Db = NodePgDatabase<typeof schema>;

export type RazorpayEvent = {
  id: string;
  event: string;
  payload?: Record<string, unknown>;
  created_at?: number;
};

/**
 * Verifies a Razorpay webhook signature. Razorpay signs the raw request body
 * with HMAC-SHA256 using the webhook secret; the signature is sent in the
 * `X-Razorpay-Signature` header.
 */
export function verifyRazorpaySignature(
  body: string,
  signature: string | null,
  secret: string,
): boolean {
  if (!signature) return false;
  const expected = crypto
    .createHmac("sha256", secret)
    .update(body, "utf8")
    .digest("hex");
  // timingSafeEqual requires equal-length buffers; a wrong-length signature
  // can never match, so reject it early without leaking timing info beyond
  // "not the right length".
  if (signature.length !== expected.length) return false;
  return crypto.timingSafeEqual(Buffer.from(expected, "hex"), Buffer.from(signature, "hex"));
}

/**
 * Handles a verified Razorpay webhook event. Idempotent: the same
 * `provider_event_id` is stored once (unique index on webhook_events).
 *
 * Supported events:
 *   - subscription.cancelled   -> mark the subscription "canceled"
 *   - subscription.completed   -> mark the subscription "canceled" (term ended)
 *   - subscription.activated   -> mark the subscription "active"
 *   - subscription.charged     -> informational, stored only
 *   - payment.captured         -> informational, stored only
 *   - payment.failed           -> informational, stored only
 * Everything else is stored but not acted on.
 */
export async function handleRazorpayEvent(
  db: Db,
  event: RazorpayEvent,
  now: Date = new Date(),
): Promise<void> {
  // Store the event first (deduplication via unique index on provider_event_id).
  const [existing] = await db
    .select({ id: webhookEvents.id })
    .from(webhookEvents)
    .where(eq(webhookEvents.providerEventId, event.id))
    .limit(1);
  if (existing) return; // already processed

  await db.insert(webhookEvents).values({
    provider: "razorpay",
    providerEventId: event.id,
    receivedAt: now,
  });

  switch (event.event) {
    case "subscription.cancelled":
    case "subscription.completed": {
      await handleSubscriptionEnded(db, event, now);
      break;
    }
    case "subscription.activated": {
      await handleSubscriptionActivated(db, event, now);
      break;
    }
    default: {
      // informational only: payment.captured, payment.failed, etc.
      break;
    }
  }

  await db
    .update(webhookEvents)
    .set({ processedAt: now })
    .where(eq(webhookEvents.providerEventId, event.id));
}

async function handleSubscriptionEnded(
  db: Db,
  event: RazorpayEvent,
  now: Date,
): Promise<void> {
  const subscriptionId = extractSubscriptionId(event);
  if (!subscriptionId) return;

  await db
    .update(subscriptions)
    .set({ status: "canceled", updatedAt: now })
    .where(
      and(
        eq(subscriptions.providerSubscriptionId, subscriptionId),
        eq(subscriptions.provider, "razorpay"),
        inArray(subscriptions.status, ["trialing", "active", "past_due"]),
      ),
    );
}

async function handleSubscriptionActivated(
  db: Db,
  event: RazorpayEvent,
  now: Date,
): Promise<void> {
  const subscriptionId = extractSubscriptionId(event);
  if (!subscriptionId) return;

  await db
    .update(subscriptions)
    .set({ status: "active", updatedAt: now })
    .where(
      and(
        eq(subscriptions.providerSubscriptionId, subscriptionId),
        eq(subscriptions.provider, "razorpay"),
      ),
    );
}

function extractSubscriptionId(event: RazorpayEvent): string | null {
  const payload = event.payload as { subscription?: { entity?: { id?: string } } } | undefined;
  return payload?.subscription?.entity?.id ?? null;
}
