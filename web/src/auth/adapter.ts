import { and, eq, sql } from "drizzle-orm";
import type { Adapter, AdapterUser } from "next-auth/adapters";
import { sessionPolicy } from "../env";
import { headers } from "next/headers";
import { accounts, sessions, users, verificationTokens } from "../db/schema";
import { getDb } from "../db/client";
import { readSession } from "./session-core";
import { hashSessionToken } from "./tokens";
import { emailTombstone } from "../lib/email-hash";

type UserRow = typeof users.$inferSelect;

function toAdapterUser(row: UserRow): AdapterUser {
  return {
    id: row.id,
    email: row.email,
    emailVerified: row.emailVerifiedAt,
    name: row.name,
    // Not in the schema: the product never displays provider avatars.
    image: null,
  };
}

async function clientFromHeaders(): Promise<{ ip: string | null; userAgent: string | null }> {
  const store = await headers();
  const forwarded = store.get("x-forwarded-for");
  const realIp = store.get("x-real-ip");
  const ip = forwarded ? (forwarded.split(",")[0] ?? "").trim() : (realIp ?? null);
  return { ip: ip === "" ? null : ip, userAgent: store.get("user-agent") };
}

/**
 * Auth.js adapter over our own tables. Identity only: sessions are read through
 * `readSession`, never trusted from the adapter's own semantics.
 */
export function orchestraAdapter(): Adapter {
  return {
    async createUser(data) {
      const db = getDb();
      const tombstone = emailTombstone(data.email);
      const [existing] = await db
        .select({ id: users.id })
        .from(users)
        .where(eq(users.email, tombstone))
        .limit(1);
      if (existing) {
        throw new Error(
          `createUser: email ${data.email} is already registered as a closed account`,
        );
      }
      const [row] = await db
        .insert(users)
        .values({
          email: data.email,
          emailVerifiedAt: data.emailVerified ?? null,
          name: data.name ?? null,
        })
        .returning();
      if (!row) throw new Error("user insert returned no row");
      return toAdapterUser(row);
    },

    async getUser(id) {
      const [row] = await getDb().select().from(users).where(eq(users.id, id)).limit(1);
      return row ? toAdapterUser(row) : null;
    },

    async getUserByEmail(email) {
      const [row] = await getDb()
        .select()
        .from(users)
        .where(sql`lower(${users.email}) = lower(${email})`)
        .limit(1);
      return row ? toAdapterUser(row) : null;
    },

    async getUserByAccount({ provider, providerAccountId }) {
      const [row] = await getDb()
        .select({ user: users })
        .from(accounts)
        .innerJoin(users, eq(users.id, accounts.userId))
        .where(
          and(
            eq(accounts.provider, provider),
            eq(accounts.providerAccountId, providerAccountId),
          ),
        )
        .limit(1);
      return row ? toAdapterUser(row.user) : null;
    },

    async updateUser(data) {
      if (!data.id) throw new Error("updateUser called without an id");
      const [row] = await getDb()
        .update(users)
        .set({
          email: data.email,
          emailVerifiedAt: data.emailVerified ?? null,
          name: data.name ?? null,
        })
        .where(eq(users.id, data.id))
        .returning();
      if (!row) throw new Error(`updateUser: no user with id ${data.id}`);
      return toAdapterUser(row);
    },

    async deleteUser(id) {
      // Cascades accounts and sessions. Fails loudly (FK restrict) if the user
      // still owns runs, artifacts or audit entries: deletion is an explicit
      // account-closure flow, not an adapter side effect.
      await getDb().delete(users).where(eq(users.id, id));
    },

    async linkAccount(account) {
      await getDb()
        .insert(accounts)
        .values({
          userId: account.userId,
          provider: account.provider,
          providerAccountId: account.providerAccountId,
          accessToken: account.access_token ?? null,
          refreshToken: account.refresh_token ?? null,
          expiresAt: account.expires_at ?? null,
          tokenType: account.token_type ?? null,
          scope: account.scope ?? null,
          idToken: account.id_token ?? null,
        });
    },

    async unlinkAccount({ provider, providerAccountId }) {
      await getDb()
        .delete(accounts)
        .where(
          and(
            eq(accounts.provider, provider),
            eq(accounts.providerAccountId, providerAccountId),
          ),
        );
    },

    async createSession({ sessionToken, userId, expires }) {
      const now = new Date();
      const client = await clientFromHeaders();
      await getDb().insert(sessions).values({
        id: hashSessionToken(sessionToken),
        userId,
        createdAt: now,
        lastSeenAt: now,
        expiresAt: expires,
        ip: client.ip,
        userAgent: client.userAgent,
      });
      return { sessionToken, userId, expires };
    },

    async getSessionAndUser(sessionToken) {
      const resolved = await readSession(getDb(), sessionToken);
      if (!resolved) return null;
      return {
        session: {
          sessionToken,
          userId: resolved.user.id,
          expires: resolved.session.expiresAt,
        },
        user: {
          id: resolved.user.id,
          email: resolved.user.email,
          emailVerified: null,
          name: resolved.user.name,
          image: null,
        },
      };
    },

    async updateSession({ sessionToken }) {
      // The only legal update is an extension, and it must be rejected for
      // revoked or expired sessions.
      const db = getDb();
      const id = hashSessionToken(sessionToken);
      const now = new Date();
      const [row] = await db
        .update(sessions)
        .set({
          lastSeenAt: now,
          expiresAt: new Date(now.getTime() + sessionPolicy.absoluteMs),
        })
        .where(and(eq(sessions.id, id), sql`${sessions.revokedAt} is null`))
        .returning();
      if (!row) return null;
      return { sessionToken, userId: row.userId, expires: row.expiresAt };
    },

    async deleteSession(sessionToken) {
      await getDb().delete(sessions).where(eq(sessions.id, hashSessionToken(sessionToken)));
    },

    async createVerificationToken({ identifier, expires, token }) {
      await getDb()
        .insert(verificationTokens)
        .values({ identifier, expires, token })
        .onConflictDoUpdate({
          target: [verificationTokens.identifier, verificationTokens.token],
          set: { expires },
        });
      return { identifier, expires, token };
    },

    async useVerificationToken({ identifier, token }) {
      const rows = await getDb()
        .delete(verificationTokens)
        .where(
          and(
            eq(verificationTokens.identifier, identifier),
            eq(verificationTokens.token, token),
          ),
        )
        .returning();
      const row = rows[0];
      if (!row) return null;
      return { identifier: row.identifier, token: row.token, expires: row.expires };
    },
  };
}
