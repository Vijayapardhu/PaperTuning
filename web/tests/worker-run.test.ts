import { execFile } from "node:child_process";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { executeRun } from "../src/worker/run";
import { closeDb } from "../src/db/client";
import { jobs, runs } from "../src/db/schema";
import { eq } from "drizzle-orm";
import { createUser, openTestDb, resetDatabase, type TestDb } from "./helpers";

vi.mock("node:child_process", () => ({
  execFile: vi.fn(),
}));

const T0 = new Date();

let db: TestDb;
let close: () => Promise<void>;
let userId: string;

beforeEach(async () => {
  if (!db) {
    const opened = openTestDb();
    db = opened.db;
    close = opened.close;
  }
  await resetDatabase(db);
  userId = (await createUser(db, "worker@example.com")).id;
  vi.mocked(execFile).mockReset();
});

afterEach(async () => {
  await closeDb();
});

afterAll(async () => {
  await close?.();
});

async function insertRun(
  overrides: Partial<{
    status: "queued" | "running" | "succeeded" | "failed";
    inputs: Record<string, unknown>;
    outputs: Record<string, unknown>;
  }> = {},
): Promise<{ runId: string; jobId: string }> {
  const [run] = await db
    .insert(runs)
    .values({
      userId,
      status: overrides.status ?? "queued",
      inputs: overrides.inputs ?? {
        raw_materials_dir: "/tmp/raw",
        latex_template_dir: "/tmp/template",
      },
      outputs: overrides.outputs ?? {},
    })
    .returning({ id: runs.id });
  if (!run) throw new Error("run insert returned no row");

  const [job] = await db
    .insert(jobs)
    .values({ runId: run.id, status: "queued" })
    .returning({ id: jobs.id });
  if (!job) throw new Error("job insert returned no row");

  return { runId: run.id, jobId: job.id };
}

describe("executeRun", () => {
  it("marks run succeeded and job done when the CLI exits 0", async () => {
    vi.mocked(execFile).mockImplementation(((...args: any[]) => {
      const cb = args[3] as (err: Error | null, stdout: string, stderr: string) => void;
      cb(null, "", "");
    }) as any);
    const { runId, jobId } = await insertRun();
    const status = await executeRun(db, jobId, runId, {
      raw_materials_dir: "/tmp/raw",
      latex_template_dir: "/tmp/template",
    });
    expect(status).toBe("succeeded");

    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("succeeded");
    expect(run?.startedAt).not.toBeNull();
    expect(run?.finishedAt).not.toBeNull();

    const [job] = await db.select().from(jobs).where(eq(jobs.id, jobId));
    expect(job?.status).toBe("done");
    expect(job?.finishedAt).not.toBeNull();
  });

  it("marks run failed and job failed when the CLI errors", async () => {
    vi.mocked(execFile).mockImplementation(((...args: any[]) => {
      const cb = args[3] as (err: Error | null, stdout: string, stderr: string) => void;
      cb(new Error("exit 1"), "", "");
    }) as any);
    const { runId, jobId } = await insertRun();
    const status = await executeRun(db, jobId, runId, {
      raw_materials_dir: "/tmp/raw",
      latex_template_dir: "/tmp/template",
    });
    expect(status).toBe("failed");

    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    expect(run?.status).toBe("failed");

    const [job] = await db.select().from(jobs).where(eq(jobs.id, jobId));
    expect(job?.status).toBe("failed");
  });

  it("throws when inputs are missing raw_materials_dir", async () => {
    const { runId, jobId } = await insertRun();
    await expect(
      executeRun(db, jobId, runId, { latex_template_dir: "/tmp/template" }),
    ).rejects.toThrow(/raw_materials_dir/);
  });

  it("throws when inputs are missing latex_template_dir", async () => {
    const { runId, jobId } = await insertRun();
    await expect(
      executeRun(db, jobId, runId, { raw_materials_dir: "/tmp/raw" }),
    ).rejects.toThrow(/latex_template_dir/);
  });

  it("passes output_dir from inputs when provided", async () => {
    vi.mocked(execFile).mockImplementation(((...args: any[]) => {
      const cb = args[3] as (err: Error | null, stdout: string, stderr: string) => void;
      cb(null, "", "");
    }) as any);
    const { runId, jobId } = await insertRun();
    await executeRun(db, jobId, runId, {
      raw_materials_dir: "/tmp/raw",
      latex_template_dir: "/tmp/template",
      output_dir: "/tmp/custom",
    });
    const calls = vi.mocked(execFile).mock.calls;
    expect(calls.length).toBeGreaterThan(0);
    const callArgs = calls[0]![1];
    expect(callArgs).toContain("--output_dir");
    expect(callArgs).toContain("/tmp/custom");
  });

  it("humanizes run outputs after a successful run", async () => {
    vi.mocked(execFile).mockImplementation(((...args: any[]) => {
      const cb = args[3] as (err: Error | null, stdout: string, stderr: string) => void;
      cb(null, "", "");
    }) as any);

    const { runId, jobId } = await insertRun({
      inputs: {
        raw_materials_dir: "/tmp/raw",
        latex_template_dir: "/tmp/template",
        topic: "AI-generated text detection",
      },
      outputs: {
        paper: "In conclusion, the results are significantly important. Furthermore, the approach is robust and seamless.",
        summary: "This paper presents a novel approach.",
      },
    });

    const status = await executeRun(db, jobId, runId, {
      raw_materials_dir: "/tmp/raw",
      latex_template_dir: "/tmp/template",
    });

    expect(status).toBe("succeeded");

    const [run] = await db.select().from(runs).where(eq(runs.id, runId));
    const outputs = run?.outputs as Record<string, unknown>;
    expect(outputs.paper).not.toContain("In conclusion");
    expect(outputs.paper).not.toContain("Furthermore");
    expect(outputs.paper).not.toContain("significantly");
    expect(outputs.paper).not.toContain("robust");
    expect(outputs.paper).not.toContain("seamless");
    expect((outputs.summary as string)).not.toContain("novel");
  });
});
