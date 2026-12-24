import { eq } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { POST as addProvider } from "../src/app/api/providers/route";
import { createSession } from "../src/auth/session-core";
import { closeDb } from "../src/db/client";
import { providers, users } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "198.51.100.31", userAgent: "vitest" };
const T0 = new Date();
const APP_ORIGIN = new URL(process.env.APP_URL ?? "").origin;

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

function request(
  init: { method?: string; origin?: string | null; body?: string; cookie?: string } = {},
): Request {
  const headers: Record<string, string> = {};
  if (init.cookie) headers.cookie = `po_session=${init.cookie}`;
  const method = init.method ?? "POST";
  if (method !== "GET") {
    headers.origin = init.origin ?? APP_ORIGIN;
    headers["content-type"] = "application/json";
  }
  return new Request("http://localhost:3000/api/providers", {
    method,
    headers,
    ...(init.body === undefined ? {} : { body: init.body }),
  });
}

async function adminToken(): Promise<string> {
  const user = await createUser(db, "admin@example.com", "Admin", "admin");
  return (await createSession(db, { userId: user.id, client, now: T0 })).token;
}

async function userToken(): Promise<string> {
  const user = await createUser(db, "user@example.com", "User");
  return (await createSession(db, { userId: user.id, client, now: T0 })).token;
}

describe("POST /api/providers (admin add provider)", () => {
  it("admin can add a new provider", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
          routing_dynamic: false,
        }),
      }),
    );
    expect(res.status).toBe(201);
    const body = await res.json();
    expect(body.provider.id).toBe("example-provider");
    expect(body.provider.name).toBe("Example Provider");
    expect(body.provider.baseUrl).toBe("https://api.example.com/v1");
    expect(body.provider.auth).toBe("bearer");
    expect(body.provider.routingDynamic).toBe(false);
    expect(body.provider.enabled).toBe(false);
    expect(body.provider.verified).toBe(false);

    const [row] = await db.select().from(providers).where(eq(providers.id, "example-provider")).limit(1);
    expect(row).toBeDefined();
    expect(row!.enabled).toBe(false);
    expect(row!.verified).toBe(false);
  });

  it("non-admin is rejected with 403", async () => {
    const token = await userToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(403);
    const body = await res.json();
    expect(body.error.code).toBe("admin_required");
  });

  it("no cookie is rejected with 401", async () => {
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(401);
  });

  it("cross-origin request is rejected with 403", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: "http://evil.example",
        cookie: token,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(403);
    const body = await res.json();
    expect(body.error.code).toBe("cross_origin");
  });

  it("invalid slug id is rejected", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "Example Provider", // spaces and uppercase
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(400);
    const body = await res.json();
    expect(body.error.code).toBe("invalid_body");
  });

  it("non-https baseUrl is rejected", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "http://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(400);
  });

  it("invalid auth style is rejected", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "example-provider",
          name: "Example Provider",
          baseUrl: "https://api.example.com/v1",
          auth: "custom-auth",
        }),
      }),
    );
    expect(res.status).toBe(400);
  });

  it("duplicate provider id is rejected with 409", async () => {
    const token = await adminToken();
    await db.insert(providers).values({
      id: "existing-provider",
      name: "Existing",
      baseUrl: "https://api.example.com/v1",
      auth: "bearer" as "bearer",
      routingDynamic: false,
      enabled: false,
      verified: false,
    });

    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "existing-provider",
          name: "Duplicate",
          baseUrl: "https://api.example.com/v1",
          auth: "bearer",
        }),
      }),
    );
    expect(res.status).toBe(409);
    const body = await res.json();
    expect(body.error.code).toBe("provider_exists");
  });

  it("invalid JSON body returns 400", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: "not json",
      }),
    );
    expect(res.status).toBe(400);
    const body = await res.json();
    expect(body.error.code).toBe("invalid_json");
  });

  it("missing fields return 400", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({ id: "example-provider" }),
      }),
    );
    expect(res.status).toBe(400);
  });

  it("group-1 provider with routing_dynamic=true is accepted", async () => {
    const token = await adminToken();
    const res = await addProvider(
      request({
        origin: APP_ORIGIN,
        cookie: token,
        body: JSON.stringify({
          id: "my-router",
          name: "My Router",
          baseUrl: "https://api.myrouter.com/v1",
          auth: "bearer",
          routing_dynamic: true,
        }),
      }),
    );
    expect(res.status).toBe(201);
    const body = await res.json();
    expect(body.provider.routingDynamic).toBe(true);
  });
});
