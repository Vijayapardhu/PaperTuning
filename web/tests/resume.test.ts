import { eq } from "drizzle-orm";
import { afterAll, afterEach, beforeEach, describe, expect, it } from "vitest";
import { POST as resumeRoute } from "../src/app/api/runs/[id]/resume/route";
import { resumeRun } from "../src/runs/resume";
import { createSession } from "../src/auth/session-core";
import { closeDb } from "../src/db/client";
import { jobs, runs, usageLedger } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "198.51.100.30", userAgent: "vitest" };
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

type RunStatus = "queued" | "running" | "succeeded" | "failed";

async function seedRun(userId: string, status: RunStatus = "failed") {
  const [run] = await db
    .insert(runs)
    .values({
      userId,
      status,
      failureClass: status === "failed" ? "platform" : null,
      inputs: { topic: "t", template_id: "cvpr2025", provider: "nvidia" },
      finishedAt: status === "failed" || status === "succeeded" ? new Date() : null,
    })
    .returning({ id: runs.id });

  // jobs.status is queued|running|done|failed — a succeeded run has a done job.
  const jobStatus = status === "succeeded" ? "done" : status;
  const [job] = await db
    .insert(jobs)
    .values({
      runId: run!.id,
      status: jobStatus,
      finishedAt: jobStatus === "done" || jobStatus === "failed" ? new Date() : null,
    })
    .returning({ id: jobs.id });

  return { runId: run!.id, jobId: job!.id };
}

function request(
  path: string,
  token: string,
  init: { method?: string; origin?: string | null } = {},
): Request {
  const headers: Record<string, string> = { cookie: `po_session=${token}` };
  if (init.method && init.method !== "GET") {
    if (init.origin !== null) headers.origin = init.origin ?? APP_ORIGIN;
  }
  return new Request(`http://localhost:3000${path}`, {
    method: init.method ?? "GET",
    headers,
  });
}

describe("resumeRun", () => {
  it("flips a failed run and its job back to queued in one transaction", async () => {
    const user = await createUser(db, "resume-unit@example.com");
    const { runId, jobId } = await seedRun(user.id, "failed");

    const result = await resumeRun(db, { userId: user.id, runId, now: T0 });
    expect(result).toEqual({ runId, jobId });

    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("queued");
    expect(run?.failureClass).toBeNull();
    expect(run?.finishedAt).toBeNull();

    const [job] = await db.select().from(jobs).where(eq(jobs.id, jobId));
    expect(job?.status).toBe("queued");
    expect(job?.lockedBy).toBeNull();
    expect(job?.lockedAt).toBeNull();
    expect(job?.finishedAt).toBeNull();
  });

  it("never writes to usage_ledger (the credit was already spent)", async () => {
    const user = await createUser(db, "resume-ledger@example.com");
    const { runId } = await seedRun(user.id, "failed");

    await resumeRun(db, { userId: user.id, runId, now: T0 });

    const rows = await db.select().from(usageLedger).where(eq(usageLedger.userId, user.id));
    expect(rows).toHaveLength(0);
  });

  it("rejects a run that is not failed", async () => {
    const user = await createUser(db, "resume-notfailed@example.com");
    const { runId } = await seedRun(user.id, "succeeded");

    await expect(resumeRun(db, { userId: user.id, runId, now: T0 })).rejects.toMatchObject({
      status: 409,
      code: "not_resumable",
    });
    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("succeeded");
  });

  it("treats another user's run as not found (IDOR)", async () => {
    const owner = await createUser(db, "resume-owner@example.com");
    const attacker = await createUser(db, "resume-attacker@example.com");
    const { runId } = await seedRun(owner.id, "failed");

    await expect(
      resumeRun(db, { userId: attacker.id, runId, now: T0 }),
    ).rejects.toMatchObject({ status: 404, code: "not_found" });
    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("failed");
  });

  it("rolls back the run when the job cannot be reset", async () => {
    const user = await createUser(db, "resume-rollback@example.com");
    const { runId, jobId } = await seedRun(user.id, "failed");
    // Force an inconsistent state: run failed, job done.
    await db.update(jobs).set({ status: "done" }).where(eq(jobs.id, jobId));

    await expect(resumeRun(db, { userId: user.id, runId, now: T0 })).rejects.toMatchObject({
      status: 409,
      code: "job_not_resumable",
    });
    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("failed");
    expect(run?.failureClass).toBe("platform");
  });
});

describe("POST /api/runs/[id]/resume", () => {
  it("requeues the caller's failed run and echoes a request id", async () => {
    const user = await createUser(db, "resume-route@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const { runId } = await seedRun(user.id, "failed");

    const response = await resumeRoute(
      request(`/api/runs/${runId}/resume`, token, { method: "POST" }),
      { params: Promise.resolve({ id: runId }) },
    );

    expect(response.status).toBe(202);
    expect(response.headers.get("x-request-id")).toMatch(/^[0-9a-f-]{36}$/);
    const body = await response.json();
    expect(body.runId).toBe(runId);
    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("queued");
  });

  it("rejects a cross-origin resume", async () => {
    const user = await createUser(db, "resume-csrf@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const { runId } = await seedRun(user.id, "failed");

    const response = await resumeRoute(
      request(`/api/runs/${runId}/resume`, token, {
        method: "POST",
        origin: "http://evil.example",
      }),
      { params: Promise.resolve({ id: runId }) },
    );
    expect(response.status).toBe(403);
    expect((await response.json()).error.code).toBe("cross_origin");
  });

  it("rejects a resume with no Origin header", async () => {
    const user = await createUser(db, "resume-noorigin@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const { runId } = await seedRun(user.id, "failed");

    const response = await resumeRoute(
      request(`/api/runs/${runId}/resume`, token, { method: "POST", origin: null }),
      { params: Promise.resolve({ id: runId }) },
    );
    expect(response.status).toBe(403);
    expect((await response.json()).error.code).toBe("origin_required");
  });

  it("returns 404 for another user's run", async () => {
    const owner = await createUser(db, "resume-route-owner@example.com");
    const attacker = await createUser(db, "resume-route-attacker@example.com");
    const { token } = await createSession(db, { userId: attacker.id, client, now: T0 });
    const { runId } = await seedRun(owner.id, "failed");

    const response = await resumeRoute(
      request(`/api/runs/${runId}/resume`, token, { method: "POST" }),
      { params: Promise.resolve({ id: runId }) },
    );
    expect(response.status).toBe(404);
    expect((await response.json()).error.code).toBe("not_found");
  });

  it("returns 409 for a run that is not failed", async () => {
    const user = await createUser(db, "resume-route-active@example.com");
    const { token } = await createSession(db, { userId: user.id, client, now: T0 });
    const { runId } = await seedRun(user.id, "succeeded");

    const response = await resumeRoute(
      request(`/api/runs/${runId}/resume`, token, { method: "POST" }),
      { params: Promise.resolve({ id: runId }) },
    );
    expect(response.status).toBe(409);
    expect((await response.json()).error.code).toBe("not_resumable");
  });
});
