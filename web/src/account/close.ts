import { and, eq, inArray, isNull } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { artifacts, auditLog, byokKeys, runs, subscriptions, users } from "../db/schema";
import { revokeAllForUser } from "../auth/session-core";
import type { BillingClient } from "../billing/razorpay";
import { emailTombstone } from "../lib/email-hash";

type Db = NodePgDatabase<typeof schema>;

export type CloseAccountResult = {
  canceledSubscriptionId: string | null;
  revokedSessions: number;
  deletedArtifacts: number;
  deletedByokKeys: number;
  scrubbedRuns: number;
};

/**
 * Account closure, in the only order that cannot leave a user paying for a
 * closed account:
 *
 *   1. cancel the live Razorpay subscription (network call, outside the tx);
 *   2. one transaction: mark the subscription canceled, revoke sessions, delete
 *      BYOK keys and artifacts, null run inputs/outputs, mark the user deleted.
 *
 * Runs and usage_ledger rows are kept (billing/audit history, restricted FKs),
 * but runs carry no user content once `scrubbed_at` is set.
 */
export async function closeAccount(
  db: Db,
  userId: string,
  options: { billing: BillingClient; now?: Date },
): Promise<CloseAccountResult> {
  const now = options.now ?? new Date();

  const [user] = await db
    .select({ id: users.id, status: users.status })
    .from(users)
    .where(eq(users.id, userId))
    .limit(1);
  if (!user) throw new Error(`closeAccount: user ${userId} does not exist`);

  const [live] = await db
    .select({ id: subscriptions.id, providerSubscriptionId: subscriptions.providerSubscriptionId })
    .from(subscriptions)
    .where(
      and(
        eq(subscriptions.userId, userId),
        inArray(subscriptions.status, ["trialing", "active", "past_due"]),
      ),
    )
    .limit(1);

  // Step 1: money first. A failure here aborts before anything is written.
  if (live) {
    await options.billing.cancelSubscription(live.providerSubscriptionId);
  }

  // Step 2: single transaction over our own data.
  return db.transaction(async (tx) => {
    const [current] = await tx
      .select({ id: users.id, status: users.status, email: users.email })
      .from(users)
      .where(eq(users.id, userId))
      .for("update");
    if (current?.status !== "active") {
      throw new Error(`closeAccount: user ${userId} is not active`);
    }

    const tombstone = emailTombstone(current.email);

    if (live) {
      await tx
        .update(subscriptions)
        .set({ status: "canceled", updatedAt: now })
        .where(eq(subscriptions.id, live.id));
    }

    const revokedSessions = await revokeAllForUser(tx, userId, now);

    const removedKeys = await tx
      .delete(byokKeys)
      .where(eq(byokKeys.userId, userId))
      .returning({ id: byokKeys.id });

    const removedArtifacts = await tx
      .delete(artifacts)
      .where(eq(artifacts.userId, userId))
      .returning({ id: artifacts.id });

    const scrubbed = await tx
      .update(runs)
      .set({ inputs: {}, outputs: {}, scrubbedAt: now })
      .where(and(eq(runs.userId, userId), isNull(runs.scrubbedAt)))
      .returning({ id: runs.id });

    await tx
      .update(users)
      .set({ status: "deleted", emailVerifiedAt: null, name: null, email: tombstone })
      .where(eq(users.id, userId));

    await tx.insert(auditLog).values({
      actorUserId: userId,
      action: "account.closed",
      targetType: "user",
      targetId: userId,
      metadata: {
        canceledSubscription: live?.id ?? null,
        revokedSessions,
        deletedArtifacts: removedArtifacts.length,
        deletedByokKeys: removedKeys.length,
        scrubbedRuns: scrubbed.length,
        closedAt: now.toISOString(),
      },
    });

    return {
      canceledSubscriptionId: live?.providerSubscriptionId ?? null,
      revokedSessions,
      deletedArtifacts: removedArtifacts.length,
      deletedByokKeys: removedKeys.length,
      scrubbedRuns: scrubbed.length,
    };
  });
}
