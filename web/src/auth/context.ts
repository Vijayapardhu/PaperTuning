import { and, eq, inArray } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import { getDb } from "../db/client";
import { plans, subscriptions } from "../db/schema";
import type * as schema from "../db/schema";
import { HttpError } from "../lib/http";
import { requestIdFrom } from "../lib/request";
import { SESSION_COOKIE } from "./cookies";
import { readSession, readSessionById } from "./session-core";

type Db = NodePgDatabase<typeof schema>;

export type Entitlements = {
  monthlyRuns: number;
  features: Record<string, boolean>;
};

/**
 * What every authenticated handler sees. `plan` is the plan id ("free" when the
 * user has no live subscription), `entitlements` is the plan's allowance.
 */
export type RequestContext = {
  userId: string;
  role: "user" | "admin";
  plan: string;
  entitlements: Entitlements;
  sessionId: string;
  requestId: string;
  status: "active" | "suspended" | "deleted";
};

/** Reads the session cookie out of a raw `Request` (no Next-only APIs). */
export function sessionTokenFrom(request: Request): string | null {
  const header = request.headers.get("cookie");
  if (header === null) return null;
  for (const part of header.split(";")) {
    const trimmed = part.trim();
    const eq = trimmed.indexOf("=");
    if (eq === -1) continue;
    if (trimmed.slice(0, eq) === SESSION_COOKIE) return trimmed.slice(eq + 1);
  }
  return null;
}

const LIVE_STATUSES = ["trialing", "active", "past_due"] as const;

async function entitlementsFor(db: Db, userId: string): Promise<{ plan: string; entitlements: Entitlements }> {
  const [live] = await db
    .select({ planId: subscriptions.planId })
    .from(subscriptions)
    .where(and(eq(subscriptions.userId, userId), inArray(subscriptions.status, [...LIVE_STATUSES])))
    .limit(1);

  const planId = live?.planId ?? "free";
  const [plan] = await db.select().from(plans).where(eq(plans.id, planId)).limit(1);
  if (!plan) {
    throw new HttpError(500, "plan_missing", `Plan "${planId}" is not configured`);
  }
  return {
    plan: plan.id,
    entitlements: { monthlyRuns: plan.monthlyRuns, features: plan.features },
  };
}

/**
 * The one way a handler learns who is calling. Throws 401 when the cookie is
 * absent or no longer valid, so a route can never run without a context.
 */
export async function resolveContext(
  request: Request,
  now: Date = new Date(),
): Promise<RequestContext> {
  const requestId = requestIdFrom(request);
  const token = sessionTokenFrom(request);
  if (token === null) {
    throw new HttpError(401, "unauthenticated", "A valid session is required");
  }
  const resolved = await readSession(getDb(), token, now);
  if (!resolved) {
    throw new HttpError(401, "unauthenticated", "A valid session is required");
  }
  const { plan, entitlements } = await entitlementsFor(getDb(), resolved.user.id);
  return {
    userId: resolved.user.id,
    role: resolved.user.role,
    plan,
    entitlements,
    sessionId: resolved.session.id,
    requestId,
    status: resolved.user.status,
  };
}

/**
 * Re-checks a session by id on a long-lived stream, where the cookie was read
 * once at the start. Same authority function, different key.
 */
export async function sessionStillValid(
  sessionId: string,
  now: Date = new Date(),
): Promise<boolean> {
  return (await readSessionById(getDb(), sessionId, now)) !== null;
}
