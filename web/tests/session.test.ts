import { eq } from "drizzle-orm";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import {
  createSession,
  listActiveSessions,
  readSession,
  revokeOtherSessions,
  revokeSession,
  revokeSessionByToken,
} from "../src/auth/session-core";
import { hashSessionToken } from "../src/auth/tokens";
import { sessionPolicy } from "../src/env";
import { sessions, users } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "203.0.113.7", userAgent: "Mozilla/5.0 Chrome/141.0 Safari/537.36" };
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

describe("session storage", () => {
  it("stores only the sha256 of the cookie token", async () => {
    const user = await createUser(db, "hash@example.com", "Hash");
    const { token, session } = await createSession(db, { userId: user.id, client, now: T0 });

    expect(session.id).toBe(hashSessionToken(token));
    expect(session.id).not.toBe(token);
    expect(token).toHaveLength(43); // 32 bytes base64url

    const [row] = await db.select().from(sessions).where(eq(sessions.id, session.id));
    expect(row?.id).not.toContain(token);
  });

  it("resolves a fresh token to the owner", async () => {
    const user = await createUser(db, "fresh@example.com", "Fresh");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const resolved = await readSession(db, token, T0);
    expect(resolved?.user.email).toBe("fresh@example.com");
    expect(resolved?.session.userId).toBe(user.id);
  });

  it("rejects unknown tokens", async () => {
    await createUser(db, "unknown@example.com");
    const { token } = await createSession(db, {
      userId: (await db.select().from(users))[0]!.id,
      client,
      now: T0,
    });
    expect(await readSession(db, `${token}x`, T0)).toBeNull();
  });
});

describe("session expiry", () => {
  it("revokes and rejects a session idle beyond the idle timeout", async () => {
    const user = await createUser(db, "idle@example.com");
    const fresh = await createSession(db, { userId: user.id, client, now: T0 });
    const stale = await createSession(db, { userId: user.id, client, now: T0 });

    const justBefore = new Date(T0.getTime() + sessionPolicy.idleMs - 1_000);
    expect(await readSession(db, fresh.token, justBefore)).not.toBeNull();

    const afterIdle = new Date(T0.getTime() + sessionPolicy.idleMs + 5_000);
    expect(await readSession(db, stale.token, afterIdle)).toBeNull();

    const [row] = await db.select().from(sessions).where(eq(sessions.id, stale.session.id));
    expect(row?.revokedAt).not.toBeNull();
  });

  it("rejects a session past its absolute expiry even when recently used", async () => {
    const user = await createUser(db, "absolute@example.com");
    const { token, session } = await createSession(db, { userId: user.id, client, now: T0 });

    const past = new Date(T0.getTime() + sessionPolicy.absoluteMs + 60_000);
    await db
      .update(sessions)
      .set({ lastSeenAt: past, expiresAt: new Date(past.getTime() - 1_000) })
      .where(eq(sessions.id, session.id));

    expect(await readSession(db, token, past)).toBeNull();
  });

  it("touches last_seen_at at most once per touch interval", async () => {
    const user = await createUser(db, "touch@example.com");
    const { token, session } = await createSession(db, { userId: user.id, client, now: T0 });

    await readSession(db, token, new Date(T0.getTime() + 20_000));
    let [row] = await db.select().from(sessions).where(eq(sessions.id, session.id));
    expect(row?.lastSeenAt.toISOString()).toBe(T0.toISOString());

    const later = new Date(T0.getTime() + 45_000);
    await readSession(db, token, later);
    [row] = await db.select().from(sessions).where(eq(sessions.id, session.id));
    expect(row?.lastSeenAt.toISOString()).toBe(later.toISOString());
  });
});

describe("revocation", () => {
  it("rejects a revoked session immediately", async () => {
    const user = await createUser(db, "revoked@example.com");
    const { token, session } = await createSession(db, { userId: user.id, client, now: T0 });

    expect(await revokeSession(db, session.id, user.id, T0)).toBe(true);
    expect(await readSession(db, token, new Date(T0.getTime() + 1_000))).toBeNull();
  });

  it("cannot revoke a session belonging to another user", async () => {
    const owner = await createUser(db, "owner@example.com");
    const other = await createUser(db, "other@example.com");
    const { session } = await createSession(db, { userId: owner.id, client, now: T0 });

    expect(await revokeSession(db, session.id, other.id, T0)).toBe(false);
    const [row] = await db.select().from(sessions).where(eq(sessions.id, session.id));
    expect(row?.revokedAt).toBeNull();
  });

  it("revoke-others keeps exactly the current session", async () => {
    const user = await createUser(db, "others@example.com");
    const a = await createSession(db, { userId: user.id, client, now: T0 });
    const b = await createSession(db, { userId: user.id, client, now: T0 });

    const revoked = await revokeOtherSessions(db, user.id, a.session.id, T0);
    expect(revoked).toBe(1);
    expect(await readSession(db, a.token, new Date(T0.getTime() + 1_000))).not.toBeNull();
    expect(await readSession(db, b.token, new Date(T0.getTime() + 1_000))).toBeNull();
  });

  it("rotation on login produces a new id and kills the presented token", async () => {
    const user = await createUser(db, "rotate@example.com");
    const first = await createSession(db, { userId: user.id, client, now: T0 });
    const second = await createSession(db, { userId: user.id, client, now: T0 });

    expect(second.session.id).not.toBe(first.session.id);
    expect(await revokeSessionByToken(db, first.token, T0)).toBe(1);
    expect(await readSession(db, first.token, new Date(T0.getTime() + 1_000))).toBeNull();
    expect(await readSession(db, second.token, new Date(T0.getTime() + 1_000))).not.toBeNull();
  });
});

describe("suspension", () => {
  it("rejects a suspended user and revokes every session they hold", async () => {
    const user = await createUser(db, "suspended@example.com");
    const a = await createSession(db, { userId: user.id, client, now: T0 });
    const b = await createSession(db, { userId: user.id, client, now: T0 });

    await db.update(users).set({ status: "suspended" }).where(eq(users.id, user.id));

    expect(await readSession(db, a.token, new Date(T0.getTime() + 1_000))).toBeNull();
    const rows = await db.select().from(sessions).where(eq(sessions.userId, user.id));
    expect(rows).toHaveLength(2);
    expect(rows.every((row) => row.revokedAt !== null)).toBe(true);

    // The second token is dead as well, without ever being presented.
    expect(await readSession(db, b.token, new Date(T0.getTime() + 2_000))).toBeNull();
  });
});

describe("listing", () => {
  it("lists only live sessions and flags the current one", async () => {
    const user = await createUser(db, "list@example.com");
    const a = await createSession(db, { userId: user.id, client, now: T0 });
    const b = await createSession(db, { userId: user.id, client, now: T0 });
    await revokeSession(db, b.session.id, user.id, T0);

    const listed = await listActiveSessions(db, user.id, a.session.id, T0);
    expect(listed.map((row) => row.id)).toEqual([a.session.id]);
    expect(listed[0]?.current).toBe(true);
    expect(listed[0]?.ip).toBe(client.ip);
  });
});
