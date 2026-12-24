import { eq } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DELETE as deleteKey, PUT as putKey } from "../src/app/api/account/byok/route";
import { createSession } from "../src/auth/session-core";
import { closeDb } from "../src/db/client";
import { byokKeys } from "../src/db/schema";
import { decryptSecret } from "../src/lib/byok";
import { validateProviderKey } from "../src/lib/provider-keys";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "198.51.100.30", userAgent: "vitest" };
const T0 = new Date();
const KEY = "nvapi-test-abcdefghijklmnop-5678";

let db: TestDb;
let close: () => Promise<void>;
let token: string;
let userId: string;

beforeEach(async () => {
  if (!db) {
    const opened = openTestDb();
    db = opened.db;
    close = opened.close;
  }
  await resetDatabase(db);
  const user = await createUser(db, "byok@example.com");
  userId = user.id;
  token = (await createSession(db, { userId, client, now: T0 })).token;
});

afterEach(async () => {
  vi.unstubAllGlobals();
  await closeDb();
});

afterAll(async () => {
  await close?.();
});

function putRequest(body: unknown): Request {
  return new Request("http://localhost:3000/api/account/byok", {
    method: "PUT",
    headers: {
      origin: new URL(process.env.APP_URL ?? "").origin,
      "content-type": "application/json",
      cookie: `po_session=${token}`,
    },
    body: JSON.stringify(body),
  });
}

describe("provider key validation", () => {
  it("accepts HTTP 200", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 })) as unknown as typeof fetch;
    await expect(validateProviderKey("nvidia", KEY, fetchImpl)).resolves.toBeUndefined();
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("rejects 401 and 403 as invalid_key", async () => {
    for (const status of [401, 403]) {
      const fetchImpl = vi.fn(async () => new Response("", { status })) as unknown as typeof fetch;
      await expect(validateProviderKey("openai", KEY, fetchImpl)).rejects.toMatchObject({
        status: 400,
        code: "invalid_key",
      });
    }
  });

  it("treats Gemini's 400 API_KEY_INVALID as invalid_key", async () => {
    const fetchImpl = vi.fn(async () => new Response("", { status: 400 })) as unknown as typeof fetch;
    await expect(validateProviderKey("gemini", KEY, fetchImpl)).rejects.toMatchObject({
      status: 400,
      code: "invalid_key",
    });
  });

  it("treats other statuses as provider_validation_failed", async () => {
    const fetchImpl = vi.fn(async () => new Response("", { status: 500 })) as unknown as typeof fetch;
    await expect(validateProviderKey("gemini", KEY, fetchImpl)).rejects.toMatchObject({
      status: 502,
      code: "provider_validation_failed",
    });
  });

  it("treats a network failure as provider_unreachable", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new Error("ECONNREFUSED");
    }) as unknown as typeof fetch;
    await expect(validateProviderKey("nvidia", KEY, fetchImpl)).rejects.toMatchObject({
      status: 502,
      code: "provider_unreachable",
    });
  });

  it("rejects an unsupported provider before any network call", async () => {
    const fetchImpl = vi.fn(async () => new Response("", { status: 200 })) as unknown as typeof fetch;
    await expect(validateProviderKey("anthropic", KEY, fetchImpl)).rejects.toMatchObject({
      status: 400,
      code: "invalid_provider",
    });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("PUT /api/account/byok", () => {
  it("rejects a client-supplied last4 and stores nothing", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchImpl);

    const response = await putKey(putRequest({ provider: "nvidia", key: KEY, last4: "1234" }));

    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("client_supplied_last4");
    expect(await db.select().from(byokKeys).where(eq(byokKeys.userId, userId))).toHaveLength(0);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("derives last4 from the key and never stores the plaintext", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })));

    const response = await putKey(putRequest({ provider: "nvidia", key: KEY }));

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ provider: "nvidia", last4: "5678" });

    const [row] = await db.select().from(byokKeys).where(eq(byokKeys.userId, userId));
    expect(row?.last4).toBe("5678");
    expect(row?.cipherText).not.toContain(KEY);
    expect(row?.cipherText).not.toContain("nvapi");
    expect(decryptSecret(row?.cipherText ?? "")).toBe(KEY);
  });

  it("does not store a key the provider rejects", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 401 })));

    const response = await putKey(putRequest({ provider: "nvidia", key: "nvapi-bogus-key-0000" }));

    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("invalid_key");
    expect(await db.select().from(byokKeys).where(eq(byokKeys.userId, userId))).toHaveLength(0);
  });

  it("rejects last4 on DELETE too", async () => {
    const request = new Request("http://localhost:3000/api/account/byok", {
      method: "DELETE",
      headers: {
        origin: new URL(process.env.APP_URL ?? "").origin,
        "content-type": "application/json",
        cookie: `po_session=${token}`,
      },
      body: JSON.stringify({ provider: "nvidia", last4: "5678" }),
    });

    const response = await deleteKey(request);
    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("client_supplied_last4");
  });
});
