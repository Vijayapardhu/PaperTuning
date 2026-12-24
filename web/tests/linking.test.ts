import { and, eq } from "drizzle-orm";
import { afterAll, beforeEach, describe, expect, it } from "vitest";
import { assertLinkingAllowed, providerAssertsVerifiedEmail } from "../src/auth/linking";
import { accounts } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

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

describe("account linking", () => {
  it("allows a provider that asserted a verified email to attach to an existing user", async () => {
    const user = await createUser(db, "verified@example.com");

    await expect(
      assertLinkingAllowed(db, {
        provider: "google",
        providerAccountId: "google-sub-1",
        email: "VERIFIED@example.com",
        providerAssertedVerifiedEmail: true,
      }),
    ).resolves.toBeUndefined();

    await db.insert(accounts).values({
      userId: user.id,
      provider: "google",
      providerAccountId: "google-sub-1",
    });
    const [linked] = await db
      .select()
      .from(accounts)
      .where(
        and(eq(accounts.provider, "google"), eq(accounts.providerAccountId, "google-sub-1")),
      );
    expect(linked?.userId).toBe(user.id);
  });

  it("refuses to attach an unverified provider to an existing user", async () => {
    const user = await createUser(db, "victim@example.com");

    await expect(
      assertLinkingAllowed(db, {
        provider: "github",
        providerAccountId: "github-id-666",
        email: "victim@example.com",
        providerAssertedVerifiedEmail: false,
      }),
    ).rejects.toThrow(/refusing to link a github account/);

    const rows = await db.select().from(accounts);
    expect(rows).toHaveLength(0);
    expect(user.id).toBeTruthy();
  });

  it("allows an unverified provider email when no identity owns it (signup)", async () => {
    await expect(
      assertLinkingAllowed(db, {
        provider: "github",
        providerAccountId: "github-id-1",
        email: "brand-new@example.com",
        providerAssertedVerifiedEmail: false,
      }),
    ).resolves.toBeUndefined();
  });

  it("allows a returning account without re-evaluating verification", async () => {
    const user = await createUser(db, "returning@example.com");
    await db.insert(accounts).values({
      userId: user.id,
      provider: "github",
      providerAccountId: "github-id-2",
    });

    await expect(
      assertLinkingAllowed(db, {
        provider: "github",
        providerAccountId: "github-id-2",
        email: "returning@example.com",
        providerAssertedVerifiedEmail: false,
      }),
    ).resolves.toBeUndefined();
  });

  it("throws when the provider returns no email", async () => {
    await expect(
      assertLinkingAllowed(db, {
        provider: "github",
        providerAccountId: "github-id-3",
        email: null,
        providerAssertedVerifiedEmail: false,
      }),
    ).rejects.toThrow(/returned no email address/);
  });
});

describe("provider verification claims", () => {
  it("trusts only google's email_verified and the magic link", () => {
    expect(providerAssertsVerifiedEmail("nodemailer", undefined)).toBe(true);
    expect(providerAssertsVerifiedEmail("google", { email_verified: true })).toBe(true);
    expect(providerAssertsVerifiedEmail("google", { email_verified: false })).toBe(false);
    expect(providerAssertsVerifiedEmail("google", {})).toBe(false);
    expect(providerAssertsVerifiedEmail("github", { email_verified: true })).toBe(false);
  });
});
