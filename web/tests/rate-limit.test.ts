import { sql } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  enforceSigninRateLimits,
  SIGNIN_BY_EMAIL,
  SIGNIN_BY_IP,
} from "../src/auth/signin-guard";
import { closeDb } from "../src/db/client";
import { hitRateLimit } from "../src/lib/rate-limit";
import { openTestDb, resetDatabase, type TestDb } from "./helpers";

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

afterEach(async () => {
  await closeDb();
});

afterAll(async () => {
  await close?.();
});

const RULE = { name: "test", limit: 5, windowMs: 60_000 };

describe("fixed-window limiter", () => {
  it("allows exactly `limit` hits, then blocks", async () => {
    const results = [];
    for (let i = 0; i < 6; i += 1) {
      results.push(await hitRateLimit(db, RULE, "subject-a", T0));
    }
    expect(results.map((result) => result.allowed)).toEqual([true, true, true, true, true, false]);
    expect(results[5]?.retryAfterSeconds).toBe(60);
  });

  it("resets once the window has passed", async () => {
    for (let i = 0; i < 6; i += 1) await hitRateLimit(db, RULE, "subject-b", T0);
    const nextWindow = new Date(T0.getTime() + 60_000);
    expect((await hitRateLimit(db, RULE, "subject-b", nextWindow)).allowed).toBe(true);
  });

  it("counts each subject separately", async () => {
    for (let i = 0; i < 5; i += 1) await hitRateLimit(db, RULE, "subject-c", T0);
    expect((await hitRateLimit(db, RULE, "subject-c", T0)).allowed).toBe(false);
    expect((await hitRateLimit(db, RULE, "subject-d", T0)).allowed).toBe(true);
  });

  it("does not lose increments under concurrency", async () => {
    const results = await Promise.all(
      Array.from({ length: 10 }, () => hitRateLimit(db, RULE, "subject-e", T0)),
    );
    expect(results.filter((result) => result.allowed)).toHaveLength(5);
    expect(results.filter((result) => !result.allowed)).toHaveLength(5);
  });

  it("stores only a hash of the subject", async () => {
    await hitRateLimit(db, RULE, "person@example.com", T0);
    const { rows } = await db.execute<{ bucket: string }>(sql`select bucket from rate_limits`);
    expect(rows[0]?.bucket).not.toContain("person@example.com");
    expect(rows[0]?.bucket).toMatch(/^test:[0-9a-f]{32}$/);
  });
});

describe("sign-in guard wiring", () => {
  function signinRequest(email: string, ip: string): Request {
    return new Request("http://localhost:3000/api/auth/signin/nodemailer", {
      method: "POST",
      headers: {
        origin: new URL(process.env.APP_URL ?? "").origin,
        "content-type": "application/x-www-form-urlencoded",
        "x-forwarded-for": ip,
      },
      body: new URLSearchParams({ email, callbackUrl: "/" }),
    });
  }

  it("422-style gate: the 6th magic link for one address is refused, another address is fine", async () => {
    for (let i = 0; i < SIGNIN_BY_EMAIL.limit; i += 1) {
      const response = await enforceSigninRateLimits(signinRequest("spam@example.com", "203.0.113.1"));
      expect(response, `attempt ${i + 1} should pass`).toBeNull();
    }

    const blocked = await enforceSigninRateLimits(signinRequest("spam@example.com", "203.0.113.2"));
    expect(blocked?.status).toBe(429);
    expect(blocked?.headers.get("retry-after")).not.toBeNull();
    expect((await blocked?.json())?.error.code).toBe("rate_limited");

    const otherAddress = await enforceSigninRateLimits(signinRequest("fresh@example.com", "203.0.113.3"));
    expect(otherAddress).toBeNull();
  });

  it("caps one IP across many addresses", async () => {
    for (let i = 0; i < SIGNIN_BY_IP.limit; i += 1) {
      const response = await enforceSigninRateLimits(signinRequest(`user${i}@example.com`, "198.51.100.66"));
      expect(response).toBeNull();
    }
    const blocked = await enforceSigninRateLimits(signinRequest("one-more@example.com", "198.51.100.66"));
    expect(blocked?.status).toBe(429);
  });
});
