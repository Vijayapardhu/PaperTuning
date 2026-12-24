/**
 * The run event stream: per-run sequence ids, user-readable messages, and a
 * Last-Event-ID reconnect that neither repeats nor skips an event.
 */
import { afterAll, beforeEach, describe, expect, it } from "vitest";

import { GET } from "../src/app/api/runs/[id]/events/route";
import { createSession } from "../src/auth/session-core";
import { runEvents, runs } from "../src/db/schema";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

const client = { ip: "203.0.113.9", userAgent: "Mozilla/5.0 Chrome/141.0 Safari/537.36" };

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

async function seedRun(): Promise<{ runId: string; cookie: string; userId: string }> {
  const user = await createUser(db, "stream@example.com", "Stream");
  const { token } = await createSession(db, { userId: user.id, client, now: new Date() });
  const [run] = await db
    .insert(runs)
    .values({
      userId: user.id,
      status: "running",
      inputs: { topic: "t", template_id: "cvpr2025", provider: "nvidia" },
    })
    .returning({ id: runs.id });
  return { runId: run!.id, cookie: `po_session=${token}`, userId: user.id };
}

const MESSAGES = [
  "Boilerplate text: passed",
  "References: passed",
  "PDF layout: failed — overfull",
  "Plagiarism: passed",
  "Fact check: passed",
];

async function seedEvents(runId: string, userId: string): Promise<void> {
  await db.insert(runEvents).values(
    MESSAGES.map((message, index) => ({
      runId,
      userId,
      seq: index + 1,
      kind: "gate",
      message,
      payload: { index },
    })),
  );
}

/** Read the SSE body until `want` message events have arrived, then abort. */
async function readStream(
  runId: string,
  cookie: string,
  want: number,
  lastEventId?: number,
  budgetMs = 8000,
): Promise<string> {
  const controller = new AbortController();
  const headers: Record<string, string> = { cookie };
  if (lastEventId !== undefined) headers["last-event-id"] = String(lastEventId);
  const request = new Request(`http://localhost/api/runs/${runId}/events`, {
    headers,
    signal: controller.signal,
  });
  const response = await GET(request, { params: Promise.resolve({ id: runId }) });
  expect(response.headers.get("content-type")).toContain("text/event-stream");

  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let text = "";
  const deadline = Date.now() + budgetMs;
  try {
    while (Date.now() < deadline) {
      const { value, done } = await reader.read();
      if (done) break;
      text += decoder.decode(value, { stream: true });
      const delivered = text.split("\n\n").filter((chunk) => chunk.includes("event: message"));
      if (delivered.length >= want) break;
    }
  } finally {
    controller.abort();
    await reader.cancel().catch(() => undefined);
  }
  return text;
}

function messageIds(body: string): number[] {
  return body
    .split("\n\n")
    .filter((chunk) => chunk.includes("event: message"))
    .map((chunk) => Number(/^id: (\d+)$/m.exec(chunk)?.[1] ?? -1));
}

describe("run event stream", () => {
  it("delivers events in order, with the per-run seq as the SSE id", async () => {
    const { runId, cookie, userId } = await seedRun();
    await seedEvents(runId, userId);

    const body = await readStream(runId, cookie, MESSAGES.length);
    expect(messageIds(body)).toEqual([1, 2, 3, 4, 5]);
    expect(body).toContain('"message":"References: passed"');
    expect(body).toContain('"type":"gate"');
  });

  it("resumes from Last-Event-ID with no gaps and no duplicates", async () => {
    const { runId, cookie, userId } = await seedRun();
    await seedEvents(runId, userId);

    const body = await readStream(runId, cookie, 2, 3);
    expect(messageIds(body)).toEqual([4, 5]);
    expect(body).not.toContain("Boilerplate text: passed");
  });

  it("sends nothing when the client already holds every event", async () => {
    const { runId, cookie, userId } = await seedRun();
    await seedEvents(runId, userId);

    const body = await readStream(runId, cookie, 1, 5, 900);
    expect(messageIds(body)).toEqual([]);
  });

  it("streams the failure event with its user-readable message", async () => {
    const { runId, cookie, userId } = await seedRun();
    await db.insert(runEvents).values({
      runId,
      userId,
      seq: 1,
      kind: "run",
      message: "A quality gate failed; the paper is not accepted.",
      payload: { status: "failed", code: "gate_failed" },
    });

    const body = await readStream(runId, cookie, 1);
    expect(messageIds(body)).toEqual([1]);
    expect(body).toContain("A quality gate failed; the paper is not accepted.");
  });

  it("does not stream another user's run", async () => {
    const { runId } = await seedRun();
    const other = await createUser(db, "other@example.com", "Other");
    const { token } = await createSession(db, {
      userId: other.id,
      client,
      now: new Date(),
    });
    const request = new Request(`http://localhost/api/runs/${runId}/events`, {
      headers: { cookie: `po_session=${token}` },
    });
    const response = await GET(request, { params: Promise.resolve({ id: runId }) });
    expect(response.status).toBe(404);
  });
});
