import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { eq } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { DELETE as deleteSession } from "../src/app/api/sessions/[id]/route";
import { POST as revokeOthers } from "../src/app/api/sessions/revoke-others/route";
import { POST as startRunRoute } from "../src/app/api/runs/route";
import { POST as startRunSimilarity } from "../src/app/api/runs/[id]/route";
import { createSession } from "../src/auth/session-core";
import { closeDb } from "../src/db/client";
import { sessions, templates, byokKeys, runs, jobs, papers } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "198.51.100.20", userAgent: "vitest" };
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
  path: string,
  token: string,
  init: { method?: string; origin?: string | null; body?: BodyInit } = {},
): Request {
  const headers: Record<string, string> = { cookie: `po_session=${token}` };
  if (init.method && init.method !== "GET") {
    if (init.origin !== null) headers.origin = init.origin ?? APP_ORIGIN;
    if (!(init.body instanceof FormData)) {
      headers["content-type"] = "application/json";
    }
  }
  return new Request(`http://localhost:3000${path}`, {
    method: init.method ?? "GET",
    headers,
    ...(init.body === undefined ? {} : { body: init.body }),
  });
}

describe("IDOR: sessions of another user", () => {
  it("DELETE with a real session id owned by a second user returns 404 and revokes nothing", async () => {
    const alice = await createUser(db, "alice@example.com");
    const bob = await createUser(db, "bob@example.com");
    const aliceSession = await createSession(db, { userId: alice.id, client, now: T0 });
    const bobSession = await createSession(db, { userId: bob.id, client, now: T0 });

    const response = await deleteSession(
      request(`/api/sessions/${bobSession.session.id}`, aliceSession.token, { method: "DELETE" }),
      { params: Promise.resolve({ id: bobSession.session.id }) },
    );

    expect(response.status).toBe(404);
    expect(await response.json()).toEqual({
      error: { code: "not_found", message: "No such session" },
    });

    const [row] = await db
      .select()
      .from(sessions)
      .where(eq(sessions.id, bobSession.session.id));
    expect(row?.revokedAt).toBeNull();
  });

  it("DELETE of the caller's own session succeeds", async () => {
    const alice = await createUser(db, "alice@example.com");
    const aliceSession = await createSession(db, { userId: alice.id, client, now: T0 });

    const response = await deleteSession(
      request(`/api/sessions/${aliceSession.session.id}`, aliceSession.token, { method: "DELETE" }),
      { params: Promise.resolve({ id: aliceSession.session.id }) },
    );

    expect(response.status).toBe(200);
    const [row] = await db.select().from(sessions).where(eq(sessions.id, aliceSession.session.id));
    expect(row?.revokedAt).not.toBeNull();
  });
});

describe("origin check on state-changing routes", () => {
  it("rejects a cross-origin POST", async () => {
    const user = await createUser(db, "csrf@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const response = await revokeOthers(
      request("/api/sessions/revoke-others", token, {
        method: "POST",
        origin: "http://evil.example",
      }),
    );

    expect(response.status).toBe(403);
    expect(await response.json()).toEqual({
      error: { code: "cross_origin", message: "Origin http://evil.example is not allowed" },
    });
  });

  it("rejects a state-changing request with no Origin at all", async () => {
    const user = await createUser(db, "no-origin@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const response = await revokeOthers(
      request("/api/sessions/revoke-others", token, { method: "POST", origin: null }),
    );

    expect(response.status).toBe(403);
    expect((await response.json()).error.code).toBe("origin_required");
  });

  it("allows same-origin and echoes a request id", async () => {
    const user = await createUser(db, "same-origin@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const response = await revokeOthers(
      request("/api/sessions/revoke-others", token, { method: "POST" }),
    );

    expect(response.status).toBe(200);
    expect(response.headers.get("x-request-id")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("rejects a malformed x-request-id instead of echoing it", async () => {
    const user = await createUser(db, "bad-request-id@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const req = request("/api/sessions/revoke-others", token, { method: "POST" });
    req.headers.set("x-request-id", "not a valid id");

    const response = await revokeOthers(req);
    expect(response.status).toBe(400);
    expect((await response.json()).error.code).toBe("invalid_request_id");
  });
});

describe("POST /api/runs", () => {
  async function seedRunPrerequisites(
    userId: string,
    templateId = "cvpr2025",
    provider = "nvidia",
  ) {
    await db.insert(templates).values({
      id: templateId,
      name: "CVPR 2025",
      venue: "CVPR",
      year: 2025,
      filesPath: "templates/cvpr2025",
      pageLimit: 8,
      columns: 2,
      bibliographyStyle: "ieeetr",
      requiredSections: ["abstract", "introduction"],
      anonymized: false,
      enabled: true,
      compileVerified: true,
    });
    await db.insert(byokKeys).values({
      userId,
      provider,
      cipherText: "c2VjcmV0",
      last4: "1234",
    });
  }

  it("queues a run, consumes one credit and returns the job", async () => {
    const user = await createUser(db, "starter@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRunPrerequisites(user.id);

    const formData = new FormData();
    formData.append("topic", "x");
    formData.append("idea_text", "A new idea about transformers");
    formData.append(
      "experimental_log_text",
      "We tested transformers on benchmark X",
    );
    formData.append("template_id", "cvpr2025");
    formData.append("provider", "nvidia");

    const response = await startRunRoute(
      request("/api/runs", token, { method: "POST", body: formData }),
    );

    expect(response.status).toBe(202);
    const body = await response.json();
    expect(body).toEqual({
      runId: expect.stringMatching(/^[0-9a-f-]{36}$/),
      jobId: expect.stringMatching(/^[0-9a-f-]{36}$/),
      remaining: 2,
    });
  });

  it("rejects a cross-origin start", async () => {
    const user = await createUser(db, "csrf-run@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRunPrerequisites(user.id);

    const formData = new FormData();
    formData.append("topic", "x");
    formData.append("idea_text", "test idea");
    formData.append("experimental_log_text", "test log");
    formData.append("template_id", "cvpr2025");
    formData.append("provider", "nvidia");

    const response = await startRunRoute(
      request("/api/runs", token, {
        method: "POST",
        origin: "http://evil.example",
        body: formData,
      }),
    );
    expect(response.status).toBe(403);
    expect((await response.json()).error.code).toBe("cross_origin");
  });

  it("rejects missing template_id", async () => {
    const user = await createUser(db, "no-template@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRunPrerequisites(user.id, "cvpr2025", "nvidia");

    const formData = new FormData();
    formData.append("topic", "x");
    formData.append("idea_text", "test idea");
    formData.append("experimental_log_text", "test log");
    formData.append("provider", "nvidia");

    const response = await startRunRoute(
      request("/api/runs", token, { method: "POST", body: formData }),
    );
    expect(response.status).toBe(400);
    const body = await response.json();
    expect(body.error.code).toBe("invalid_body");
  });

  it("rejects a disabled template", async () => {
    const user = await createUser(db, "disabled-template@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await db.insert(templates).values({
      id: "disabled-template",
      name: "Disabled Template",
      venue: "Test",
      year: 2025,
      filesPath: "templates/disabled",
      pageLimit: 8,
      columns: 2,
      bibliographyStyle: "plain",
      requiredSections: [],
      anonymized: false,
      enabled: false,
      compileVerified: false,
    });
    await db.insert(byokKeys).values({
      userId: user.id,
      provider: "nvidia",
      cipherText: "c2VjcmV0",
      last4: "1234",
    });

    const formData = new FormData();
    formData.append("topic", "x");
    formData.append("idea_text", "test idea");
    formData.append("experimental_log_text", "test log");
    formData.append("template_id", "disabled-template");
    formData.append("provider", "nvidia");

    const response = await startRunRoute(
      request("/api/runs", token, { method: "POST", body: formData }),
    );
    expect(response.status).toBe(400);
    const body = await response.json();
    expect(body.error.code).toBe("invalid_body");
  });

  it("rejects a missing BYOK key for the provider", async () => {
    const user = await createUser(db, "no-key@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRunPrerequisites(user.id, "cvpr2025", "nvidia");
    await db.delete(byokKeys).where(eq(byokKeys.userId, user.id));

    const formData = new FormData();
    formData.append("topic", "x");
    formData.append("idea_text", "test idea");
    formData.append("experimental_log_text", "test log");
    formData.append("template_id", "cvpr2025");
    formData.append("provider", "openai");

    const response = await startRunRoute(
      request("/api/runs", token, { method: "POST", body: formData }),
    );
    expect(response.status).toBe(400);
    const body = await response.json();
    expect(body.error.code).toBe("invalid_body");
  });
});

describe("GET /api/runs", () => {
  async function seedRuns(userId: string, count: number = 3) {
    // Seed a template and BYOK key first
    await db.insert(templates).values({
      id: "cvpr2025",
      name: "CVPR 2025",
      venue: "CVPR",
      year: 2025,
      filesPath: "templates/cvpr2025",
      pageLimit: 8,
      columns: 2,
      bibliographyStyle: "ieeetr",
      requiredSections: ["abstract", "introduction"],
      anonymized: false,
      enabled: true,
      compileVerified: true,
    });
    await db.insert(byokKeys).values({
      userId,
      provider: "nvidia",
      cipherText: "c2VjcmV0",
      last4: "1234",
    });

    const runIds: string[] = [];
    for (let i = 0; i < count; i++) {
      const [run] = await db
        .insert(runs)
        .values({
          userId,
          status: i === 0 ? "succeeded" : i === 1 ? "running" : "queued",
          inputs: {
            topic: `run topic ${i}`,
            template_id: "cvpr2025",
            provider: "nvidia",
          },
          createdAt: new Date(Date.now() - (count - i) * 60_000),
        })
        .returning({ id: runs.id });
      runIds.push(run!.id);
    }
    return runIds;
  }

  it("lists user's runs with pagination", async () => {
    const user = await createUser(db, "runs-list@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRuns(user.id, 5);

    const { GET } = await import("../src/app/api/runs/route");
    const response = await GET(
      new Request(
        "http://localhost:3000/api/runs?page=1&page_size=3",
        { headers: { cookie: `po_session=${token}` } },
      ),
    );
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.runs).toHaveLength(3);
    expect(body.page).toBe(1);
    expect(body.pageSize).toBe(3);
    expect(body.total).toBe(5);
  });

  it("filters runs by status", async () => {
    const user = await createUser(db, "runs-filter@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    await seedRuns(user.id, 3);

    const { GET } = await import("../src/app/api/runs/route");
    const response = await GET(
      new Request(
        "http://localhost:3000/api/runs?status=succeeded",
        { headers: { cookie: `po_session=${token}` } },
      ),
    );
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.runs).toHaveLength(1);
    expect(body.runs[0].status).toBe("succeeded");
  });

  it("returns empty list when user has no runs", async () => {
    const user = await createUser(db, "no-runs@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const { GET } = await import("../src/app/api/runs/route");
    const response = await GET(
      new Request("http://localhost:3000/api/runs", {
        headers: { cookie: `po_session=${token}` },
      }),
    );
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.runs).toHaveLength(0);
    expect(body.total).toBe(0);
  });
});

describe("GET /api/runs/[id]", () => {
  async function seedRunForDetail(userId: string, status: string = "succeeded") {
    await db.insert(templates).values({
      id: "cvpr2025",
      name: "CVPR 2025",
      venue: "CVPR",
      year: 2025,
      filesPath: "templates/cvpr2025",
      pageLimit: 8,
      columns: 2,
      bibliographyStyle: "ieeetr",
      requiredSections: ["abstract", "introduction"],
      anonymized: false,
      enabled: true,
      compileVerified: true,
    });
    await db.insert(byokKeys).values({
      userId,
      provider: "nvidia",
      cipherText: "c2VjcmV0",
      last4: "1234",
    });

    const [run] = await db
      .insert(runs)
      .values({
        userId,
        status: status as "queued" | "running" | "succeeded" | "failed",
        inputs: {
          topic: "detail test topic",
          template_id: "cvpr2025",
          provider: "nvidia",
        },
        outputs: { paper: "# My Paper" },
        createdAt: new Date(),
      })
      .returning({ id: runs.id });

    const [job] = await db
      .insert(jobs)
      .values({ runId: run!.id, status: "done", finishedAt: new Date() })
      .returning({ id: jobs.id });

    return { runId: run!.id, jobId: job!.id };
  }

  it("returns run details with job info", async () => {
    const user = await createUser(db, "run-detail@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const { runId, jobId } = await seedRunForDetail(user.id, "succeeded");

    const { GET } = await import("../src/app/api/runs/[id]/route");
    const response = await GET(
      new Request(`http://localhost:3000/api/runs/${runId}`, {
        headers: { cookie: `po_session=${token}` },
      }),
      { params: Promise.resolve({ id: runId }) },
    );

    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.run.id).toBe(runId);
    expect(body.run.status).toBe("succeeded");
    expect((body.run.inputs as Record<string, unknown>).topic).toBe("detail test topic");
    expect(body.run.outputs).toEqual({ paper: "# My Paper" });
    expect(body.job.id).toBe(jobId);
    expect(body.job.status).toBe("done");
  });

  it("returns 404 for nonexistent run", async () => {
    const user = await createUser(db, "no-detail@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const { GET } = await import("../src/app/api/runs/[id]/route");
    const response = await GET(
      new Request("http://localhost:3000/api/runs/00000000-0000-0000-0000-000000000000", {
        headers: { cookie: `po_session=${token}` },
      }),
      { params: Promise.resolve({ id: "00000000-0000-0000-0000-000000000000" }) },
    );

    expect(response.status).toBe(404);
    const body = await response.json();
    expect(body.error.code).toBe("not_found");
  });

  it("returns 404 for another user's run (IDOR)", async () => {
    const owner = await createUser(db, "owner-detail@example.com");
    const { token: ownerToken } = await createSession(db, { userId: owner.id, client, now: T0 });
    const { runId } = await seedRunForDetail(owner.id, "succeeded");

    const attacker = await createUser(db, "attacker-detail@example.com");
    const { token: attackerToken } = await createSession(db, { userId: attacker.id, client, now: T0 });

    const { GET } = await import("../src/app/api/runs/[id]/route");
    const response = await GET(
      new Request(`http://localhost:3000/api/runs/${runId}`, {
        headers: { cookie: `po_session=${attackerToken}` },
      }),
      { params: Promise.resolve({ id: runId }) },
    );

    expect(response.status).toBe(404);
  });

  it("returns 404 for invalid UUID", async () => {
    const user = await createUser(db, "invalid-uuid@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const { GET } = await import("../src/app/api/runs/[id]/route");
    const response = await GET(
      new Request("http://localhost:3000/api/runs/not-a-uuid", {
        headers: { cookie: `po_session=${token}` },
      }),
      { params: Promise.resolve({ id: "not-a-uuid" }) },
    );

    expect(response.status).toBe(404);
  });
});

describe("POST /api/runs/[id]/similarity", () => {
  async function seedRunForSimilarity(userId: string) {
    await db.insert(templates).values({
      id: "cvpr2025",
      name: "CVPR 2025",
      venue: "CVPR",
      year: 2025,
      filesPath: "templates/cvpr2025",
      pageLimit: 8,
      columns: 2,
      bibliographyStyle: "ieeetr",
      requiredSections: ["abstract", "introduction"],
      anonymized: false,
      enabled: true,
      compileVerified: true,
    });
    await db.insert(byokKeys).values({
      userId,
      provider: "nvidia",
      cipherText: "c2VjcmV0",
      last4: "1234",
    });

    const [run] = await db
      .insert(runs)
      .values({
        userId,
        status: "succeeded",
        inputs: {
          topic: "attention mechanisms for vision transformers",
          idea: { type: "text", content: "We propose a new attention mechanism for vision transformers." },
          experimental_log: { type: "text", content: "We trained on ImageNet and achieved good results." },
          template_id: "cvpr2025",
          provider: "nvidia",
        },
        outputs: { paper: "# Attention for Vision\n\nWe introduce a new attention mechanism..." },
        createdAt: new Date(),
      })
      .returning({ id: runs.id });

    return run!.id;
  }

  async function seedPaper() {
    const [paper] = await db
      .insert(papers)
      .values({
        id: "arxiv-2301.12345",
        source: "arxiv",
        sourceId: "2301.12345",
        title: "Attention Mechanisms for Vision Transformers",
        authors: ["Alice Smith", "Bob Jones"],
        abstract: "We propose attention mechanisms for vision transformers.",
        fullText: "We propose a new attention mechanism for vision transformers. We trained on ImageNet and achieved good results.",
        url: "https://arxiv.org/abs/2301.12345",
        fetchedAt: new Date(),
      })
      .returning({ id: papers.id });

    return paper!.id;
  }

  it("returns similarity results for a completed run", async () => {
    const user = await createUser(db, "similarity-user@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const runId = await seedRunForSimilarity(user.id);
    await seedPaper();

    const { POST } = await import("../src/app/api/runs/[id]/route");
    const response = await POST(
      request(`/api/runs/${runId}/similarity`, token, { method: "POST" }),
      { params: Promise.resolve({ id: runId }) },
    );

    expect(response.status).toBe(200);
    const body = await response.json();
    expect(body.runId).toBe(runId);
    expect(body.checked).toBeGreaterThan(0);
    expect(body.results).toHaveLength(1);
    expect(body.results[0].paperId).toBe("arxiv-2301.12345");
    expect(body.results[0].similarity).toBeGreaterThan(0);
  });

  it("returns 404 for nonexistent run", async () => {
    const user = await createUser(db, "no-run-user@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });

    const { POST } = await import("../src/app/api/runs/[id]/route");
    const response = await POST(
      request(
        "/api/runs/00000000-0000-0000-0000-000000000000/similarity",
        token,
        { method: "POST" },
      ),
      { params: Promise.resolve({ id: "00000000-0000-0000-0000-000000000000" }) },
    );

    expect(response.status).toBe(404);
  });

  it("returns 400 for run that is not succeeded", async () => {
    const user = await createUser(db, "queued-user@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const runId = await seedRunForSimilarity(user.id);
    // Override status to queued
    await db.update(runs).set({ status: "queued" }).where(eq(runs.userId, user.id));

    const { POST } = await import("../src/app/api/runs/[id]/route");
    const [run] = await db.select({ id: runs.id }).from(runs).where(eq(runs.userId, user.id)).limit(1);
    const response = await POST(
      request(`/api/runs/${run!.id}/similarity`, token, { method: "POST" }),
      { params: Promise.resolve({ id: run!.id }) },
    );

    expect(response.status).toBe(400);
  });

  it("returns 400 when no papers in corpus", async () => {
    const user = await createUser(db, "no-corpus-user@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const runId = await seedRunForSimilarity(user.id);

    const { POST } = await import("../src/app/api/runs/[id]/route");
    const response = await POST(
      request(`/api/runs/${runId}/similarity`, token, { method: "POST" }),
      { params: Promise.resolve({ id: runId }) },
    );

    expect(response.status).toBe(400);
    const body = await response.json();
    expect(body.error.code).toBe("no_corpus");
  });
});

describe("GET /api/templates", () => {
  async function seedTemplates() {
    await db.insert(templates).values([
      {
        id: "cvpr2025",
        name: "CVPR 2025",
        venue: "CVPR",
        year: 2025,
        filesPath: "templates/cvpr2025",
        pageLimit: 8,
        columns: 2,
        bibliographyStyle: "ieeetr",
        requiredSections: ["abstract", "introduction"],
        anonymized: false,
        enabled: true,
        compileVerified: true,
      },
      {
        id: "icml2025",
        name: "ICML 2025",
        venue: "ICML",
        year: 2025,
        filesPath: "templates/icml2025",
        pageLimit: 8,
        columns: 1,
        bibliographyStyle: "plain",
        requiredSections: ["abstract", "introduction"],
        anonymized: true,
        enabled: true,
        compileVerified: true,
      },
      {
        id: "acl2025",
        name: "ACL 2025",
        venue: "ACL",
        year: 2025,
        filesPath: "templates/acl2025",
        pageLimit: 8,
        columns: 1,
        bibliographyStyle: "acl_natbib",
        requiredSections: ["abstract", "introduction"],
        anonymized: true,
        enabled: false,
        compileVerified: false,
      },
    ]);
  }

  it("lists enabled templates only", async () => {
    await seedTemplates();
    const { GET } = await import("../src/app/api/templates/route");

    const response = await GET(new Request("http://localhost/api/templates"));
    expect(response.status).toBe(200);
    const body = await response.json();
    expect(Array.isArray(body.templates)).toBe(true);

    const enabledIds = body.templates.map((t: { id: string }) => t.id);
    expect(enabledIds).toContain("cvpr2025");
    expect(enabledIds).toContain("icml2025");
    expect(enabledIds).not.toContain("acl2025");

    const cvpr = body.templates.find((t: { id: string }) => t.id === "cvpr2025");
    expect(cvpr.name).toBe("CVPR 2025");
    expect(cvpr.venue).toBe("CVPR");
    expect(cvpr.year).toBe(2025);
    expect(cvpr.enabled).toBe(true);
    expect(cvpr.compileVerified).toBe(true);
    expect(Array.isArray(cvpr.requiredSections)).toBe(true);
  });
});

describe("route coverage", () => {
  const API_DIR = join(import.meta.dirname, "..", "src", "app", "api");
  const PUBLIC = new Set([
    "health/route.ts",
    "webhooks/razorpay/route.ts",
    "templates/route.ts",
    "waitlist/route.ts",
  ]);
  // Webhooks are authenticated by provider signature, not by session+Origin.
  const ORIGIN_EXEMPT = new Set(["webhooks/razorpay/route.ts"]);

  function routeFiles(dir: string): string[] {
    return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) return routeFiles(full);
      return entry.name === "route.ts" ? [full] : [];
    });
  }

  const files = routeFiles(API_DIR).map((file) => ({
    name: relative(API_DIR, file).replaceAll("\\", "/"),
    source: readFileSync(file, "utf8"),
  }));

  it("finds the routes it is meant to police", () => {
    expect(files.map((file) => file.name).sort()).toEqual([
      "account/byok/route.ts",
      "account/route.ts",
      "auth/[...nextauth]/route.ts",
      "health/route.ts",
      "providers/route.ts",
      "runs/[id]/events/route.ts",
      "runs/[id]/logs/route.ts",
      "runs/[id]/recheck/route.ts",
      "runs/[id]/resume/route.ts",
      "runs/[id]/route.ts",
      "runs/route.ts",
      "sessions/[id]/route.ts",
      "sessions/revoke-others/route.ts",
      "sessions/route.ts",
      "templates/[id]/route.ts",
      "templates/[id]/verify/route.ts",
      "templates/route.ts",
      "waitlist/route.ts",
      "webhooks/razorpay/route.ts",
    ]);
  });

  it("every authenticated route resolves a context through resolveContext()", () => {
    for (const file of files) {
      if (PUBLIC.has(file.name)) continue;
      // The auth catch-all authenticates by definition; it has no session yet.
      if (file.name === "auth/[...nextauth]/route.ts") continue;
      expect(file.source, `${file.name} must call resolveContext`).toContain("resolveContext(");
      expect(file.source, `${file.name} must not use the old requireSession`).not.toContain(
        "requireSession",
      );
    }
  });

  it("every state-changing handler calls assertSameOrigin()", () => {
    for (const file of files) {
      if (ORIGIN_EXEMPT.has(file.name)) continue;
      const handlers = file.source.match(/export async function (GET|POST|PUT|PATCH|DELETE)/g) ?? [];
      const changing = handlers.filter((handler) => !handler.endsWith("GET"));
      if (changing.length === 0) continue;
      expect(changing.length, `${file.name} has ${changing.join(", ")}`).toBeGreaterThan(0);
      expect(file.source, `${file.name} runs a state-changing handler without an Origin check`).toContain(
        "assertSameOrigin(",
      );
    }
  });
});
