import { and, desc, eq, gt, isNull, ne } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import { sessionPolicy } from "../env";
import { sessions, users } from "../db/schema";
import type * as schema from "../db/schema";
import { hashSessionToken, newSessionToken } from "./tokens";

type Db = NodePgDatabase<typeof schema>;

export type SessionRecord = {
  id: string;
  userId: string;
  createdAt: Date;
  lastSeenAt: Date;
  expiresAt: Date;
};

export type AuthenticatedUser = {
  id: string;
  email: string;
  name: string | null;
  role: "user" | "admin";
  status: "active" | "suspended" | "deleted";
};

export type ResolvedSession = {
  session: SessionRecord;
  user: AuthenticatedUser;
  token: string;
};

// Writes older than this are skipped so read-heavy routes do not hammer the row.
// Never more often than once a minute, never later than half the idle window.
const TOUCH_INTERVAL_MS = Math.min(60_000, Math.floor(sessionPolicy.idleMs / 2));

export type ClientInfo = { ip: string | null; userAgent: string | null };

/**
 * Creates a session row and returns the raw cookie token. The token is new on
 * every call unless Auth.js supplies one, which is what "rotate on login" means
 * here: a login never reuses an id, and the cookie presented at login is revoked
 * separately.
 */
export async function createSession(
  db: Db,
  input: { userId: string; client: ClientInfo; token?: string; now?: Date },
): Promise<{ token: string; session: SessionRecord }> {
  const token = input.token ?? newSessionToken();
  const now = input.now ?? new Date();
  const expiresAt = new Date(now.getTime() + sessionPolicy.absoluteMs);
  const [row] = await db
    .insert(sessions)
    .values({
      id: hashSessionToken(token),
      userId: input.userId,
      createdAt: now,
      lastSeenAt: now,
      expiresAt,
      ip: input.client.ip,
      userAgent: input.client.userAgent,
    })
    .returning();
  if (!row) throw new Error("session insert returned no row");
  return {
    token,
    session: {
      id: row.id,
      userId: row.userId,
      createdAt: row.createdAt,
      lastSeenAt: row.lastSeenAt,
      expiresAt: row.expiresAt,
    },
  };
}

/**
 * The single authority on whether a session row is live. Both the cookie path
 * (`readSession`) and the id path (`readSessionById`, used by the SSE loop after
 * the cookie has been consumed) funnel through here.
 *
 * Returns null (never a degraded session) when the session is missing, expired,
 * revoked, idle for too long, or belongs to a user that is not active.
 */
export async function readSessionById(
  db: Db,
  id: string,
  now: Date = new Date(),
): Promise<{ session: SessionRecord; user: AuthenticatedUser } | null> {
  const [row] = await db
    .select({
      id: sessions.id,
      userId: sessions.userId,
      createdAt: sessions.createdAt,
      lastSeenAt: sessions.lastSeenAt,
      expiresAt: sessions.expiresAt,
      revokedAt: sessions.revokedAt,
      email: users.email,
      name: users.name,
      role: users.role,
      status: users.status,
    })
    .from(sessions)
    .innerJoin(users, eq(users.id, sessions.userId))
    .where(eq(sessions.id, id))
    .limit(1);

  if (!row) return null;
  if (row.revokedAt !== null) return null;

  if (row.expiresAt.getTime() <= now.getTime()) {
    await revokeSessionById(db, id, now);
    return null;
  }

  if (now.getTime() - row.lastSeenAt.getTime() > sessionPolicy.idleMs) {
    await revokeSessionById(db, id, now);
    return null;
  }

  if (row.status !== "active") {
    // A suspended or deleted user must not keep any live session.
    await revokeAllForUser(db, row.userId, now);
    return null;
  }

  if (now.getTime() - row.lastSeenAt.getTime() > TOUCH_INTERVAL_MS) {
    await db.update(sessions).set({ lastSeenAt: now }).where(eq(sessions.id, id));
  }

  return {
    session: {
      id: row.id,
      userId: row.userId,
      createdAt: row.createdAt,
      lastSeenAt: row.lastSeenAt,
      expiresAt: row.expiresAt,
    },
    user: {
      id: row.userId,
      email: row.email,
      name: row.name,
      role: row.role,
      status: row.status,
    },
  };
}

/** Cookie-token view of `readSessionById`; the raw token stays in memory only. */
export async function readSession(
  db: Db,
  token: string,
  now: Date = new Date(),
): Promise<ResolvedSession | null> {
  const resolved = await readSessionById(db, hashSessionToken(token), now);
  if (!resolved) return null;
  return { token, ...resolved };
}

async function revokeSessionById(db: Db, id: string, now: Date): Promise<void> {
  await db
    .update(sessions)
    .set({ revokedAt: now })
    .where(and(eq(sessions.id, id), isNull(sessions.revokedAt)));
}

export async function revokeSession(
  db: Db,
  sessionId: string,
  userId: string,
  now: Date = new Date(),
): Promise<boolean> {
  const rows = await db
    .update(sessions)
    .set({ revokedAt: now })
    .where(
      and(eq(sessions.id, sessionId), eq(sessions.userId, userId), isNull(sessions.revokedAt)),
    )
    .returning({ id: sessions.id });
  return rows.length === 1;
}

export async function revokeSessionByToken(
  db: Db,
  token: string,
  now: Date = new Date(),
): Promise<number> {
  const rows = await db
    .update(sessions)
    .set({ revokedAt: now })
    .where(and(eq(sessions.id, hashSessionToken(token)), isNull(sessions.revokedAt)))
    .returning({ id: sessions.id });
  return rows.length;
}

export async function revokeOtherSessions(
  db: Db,
  userId: string,
  keepSessionId: string,
  now: Date = new Date(),
): Promise<number> {
  const rows = await db
    .update(sessions)
    .set({ revokedAt: now })
    .where(
      and(eq(sessions.userId, userId), ne(sessions.id, keepSessionId), isNull(sessions.revokedAt)),
    )
    .returning({ id: sessions.id });
  return rows.length;
}

export async function revokeAllForUser(
  db: Db,
  userId: string,
  now: Date = new Date(),
): Promise<number> {
  const rows = await db
    .update(sessions)
    .set({ revokedAt: now })
    .where(and(eq(sessions.userId, userId), isNull(sessions.revokedAt)))
    .returning({ id: sessions.id });
  return rows.length;
}

export type ListedSession = SessionRecord & {
  ip: string | null;
  userAgent: string | null;
  current: boolean;
};

export async function listActiveSessions(
  db: Db,
  userId: string,
  currentSessionId: string,
  now: Date = new Date(),
): Promise<ListedSession[]> {
  const rows = await db
    .select({
      id: sessions.id,
      userId: sessions.userId,
      createdAt: sessions.createdAt,
      lastSeenAt: sessions.lastSeenAt,
      expiresAt: sessions.expiresAt,
      ip: sessions.ip,
      userAgent: sessions.userAgent,
    })
    .from(sessions)
    .where(
      and(
        eq(sessions.userId, userId),
        isNull(sessions.revokedAt),
        gt(sessions.expiresAt, now),
        gt(sessions.lastSeenAt, new Date(now.getTime() - sessionPolicy.idleMs)),
      ),
    )
    .orderBy(desc(sessions.lastSeenAt));
  return rows.map((row) => ({ ...row, current: row.id === currentSessionId }));
}
