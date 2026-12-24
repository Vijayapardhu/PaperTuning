import { resolveContext } from "../../../../auth/context";
import { getDb } from "../../../../db/client";
import {
  jobs,
  papers,
  plans,
  runEvents,
  runSimilarity,
  runs,
  subscriptions,
  usageLedger,
} from "../../../../db/schema";
import { and, eq, gte, sql } from "drizzle-orm";
import { errorResponse, HttpError, json } from "../../../../lib/http";
import { assertSameOrigin } from "../../../../lib/request";
import { compareRunToCorpus } from "../../../../lib/similarity";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Allowance windows are calendar months in UTC. */
function periodStart(now: Date): Date {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1));
}

/** Derive a per-step status from the latest event for that step. */
function stepStatuses(
  events: Array<{ step: string | null; level: string | null; kind: string; createdAt: string | null }>,
): Record<string, { status: "pending" | "running" | "done" | "failed"; updatedAt: string | null }> {
  const latest: Record<string, { level: string | null; createdAt: string | null }> = {};
  for (const ev of events) {
    if (!ev.step) continue;
    latest[ev.step] = { level: ev.level, createdAt: ev.createdAt ? String(ev.createdAt) : null };
  }
  const result: Record<string, { status: "pending" | "running" | "done" | "failed"; updatedAt: string | null }> = {};
  for (const [step, info] of Object.entries(latest)) {
    if (info.level === "success") result[step] = { status: "done", updatedAt: info.createdAt };
    else if (info.level === "error") result[step] = { status: "failed", updatedAt: info.createdAt };
    else if (info.level === "info") result[step] = { status: "running", updatedAt: info.createdAt };
    else result[step] = { status: "pending", updatedAt: info.createdAt };
  }
  return result;
}

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const { id } = await context.params;

    if (!UUID.test(id)) {
      throw new HttpError(404, "not_found", "No such run");
    }

    const db = getDb();
    const [run] = await db
      .select({
        id: runs.id,
        userId: runs.userId,
        status: runs.status,
        inputs: runs.inputs,
        outputs: runs.outputs,
        failureClass: runs.failureClass,
        createdAt: runs.createdAt,
        startedAt: runs.startedAt,
        finishedAt: runs.finishedAt,
        scrubbedAt: runs.scrubbedAt,
      })
      .from(runs)
      .where(eq(runs.id, id))
      .limit(1);

    if (!run) {
      throw new HttpError(404, "not_found", "No such run");
    }

    if (run.userId !== ctx.userId) {
      throw new HttpError(404, "not_found", "No such run");
    }

    const [job] = await db
      .select({ id: jobs.id, status: jobs.status, attempts: jobs.attempts })
      .from(jobs)
      .where(eq(jobs.runId, run.id))
      .limit(1);

    const [existing] = await db
      .select({
        id: runSimilarity.id,
        runId: runSimilarity.runId,
        paperId: runSimilarity.paperId,
        similarity: runSimilarity.similarity,
        flaggedPassages: runSimilarity.flaggedPassages,
        checkedAt: runSimilarity.checkedAt,
      })
      .from(runSimilarity)
      .where(eq(runSimilarity.runId, run.id));

    const inputs = typeof run.inputs === "string" ? JSON.parse(run.inputs) : (run.inputs ?? {});
    const outputs = typeof run.outputs === "string" ? JSON.parse(run.outputs) : (run.outputs ?? {});

    // ---- Step statuses from run_events ----
    const stepRows = await db
      .select({
        seq: runEvents.seq,
        step: runEvents.step,
        level: runEvents.level,
        kind: runEvents.kind,
        message: runEvents.message,
        payload: runEvents.payload,
        createdAt: runEvents.createdAt,
      })
      .from(runEvents)
      .where(eq(runEvents.runId, run.id))
      .orderBy(runEvents.seq);
    const steps = stepStatuses(
      (stepRows as unknown) as Array<{ step: string | null; level: string | null; kind: string; createdAt: string | null }>,
    );

    // ---- Counts from events / outputs ----
    let papersFound = 0;
    let sectionsWritten = 0;
    let checksPassed = 0;
    let checksTotal = 0;
    for (const ev of (stepRows as unknown) as Array<{ kind: string; payload: unknown; message: string }>) {
      const payload = typeof ev.payload === "object" && ev.payload !== null ? ev.payload : {};
      const p = payload as Record<string, unknown>;
      if (ev.kind === "outline_ready" && Array.isArray(p.sections)) papersFound = Math.max(papersFound, 0);
      if (ev.kind === "papers_found" && typeof p.count === "number") papersFound = p.count;
      if (ev.kind === "section_written") sectionsWritten += 1;
      if (ev.kind === "gate" && p.ok === true) checksPassed += 1;
      if (ev.kind === "gate") checksTotal += 1;
    }

    // ---- Credit info from server entitlements ----
    const now = new Date();
    const since = periodStart(now);
    const [liveSub] = await db
      .select({ planId: subscriptions.planId })
      .from(subscriptions)
      .where(
        and(
          eq(subscriptions.userId, ctx.userId),
          eq(subscriptions.status, "active"),
        ),
      )
      .limit(1);
    const planId = liveSub?.planId ?? "free";
    const [planRow] = await db
      .select({ monthlyRuns: plans.monthlyRuns })
      .from(plans)
      .where(eq(plans.id, planId))
      .limit(1);
    const monthlyRuns = planRow?.monthlyRuns ?? 0;
    const [usage] = await db
      .select({ balance: sql<number>`coalesce(sum(${usageLedger.delta}), 0)::int` })
      .from(usageLedger)
      .where(
        and(
          eq(usageLedger.userId, ctx.userId),
          gte(usageLedger.createdAt, since),
        ),
      );
    const used = -(usage?.balance ?? 0);
    const remaining = Math.max(0, monthlyRuns - used);

    return json(
      {
        run: {
          id: run.id,
          status: run.status,
          inputs,
          outputs,
          failureClass: run.failureClass,
          createdAt: run.createdAt,
          startedAt: run.startedAt,
          finishedAt: run.finishedAt,
          scrubbedAt: run.scrubbedAt,
        },
        job: job
          ? {
              id: job.id,
              status: job.status,
              attempts: job.attempts,
            }
          : null,
        steps,
        counts: {
          papersFound,
          sectionsWritten,
          checksPassed,
          checksTotal,
        },
        credits: {
          plan: planId,
          monthlyRuns,
          used,
          remaining,
        },
        similarity: existing
          ? {
              similarity: existing.similarity,
              flaggedPassages: existing.flaggedPassages as Array<{ passage: string; paperPassage: string; score: number }>,
              checkedAt: existing.checkedAt,
            }
          : null,
      },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const { id } = await context.params;

    if (!UUID.test(id)) {
      throw new HttpError(404, "not_found", "No such run");
    }

    const db = getDb();
    const [run] = await db
      .select({
        id: runs.id,
        userId: runs.userId,
        status: runs.status,
        inputs: runs.inputs,
        outputs: runs.outputs,
      })
      .from(runs)
      .where(eq(runs.id, id))
      .limit(1);

    if (!run) {
      throw new HttpError(404, "not_found", "No such run");
    }

    if (run.userId !== ctx.userId) {
      throw new HttpError(404, "not_found", "No such run");
    }

    if (run.status !== "succeeded") {
      throw new HttpError(400, "not_ready", "Run must be completed before similarity check");
    }

    const inputs = typeof run.inputs === "string" ? JSON.parse(run.inputs) : (run.inputs ?? {});
    const outputs = typeof run.outputs === "string" ? JSON.parse(run.outputs) : (run.outputs ?? {});

    const runTextParts: string[] = [];
    if (inputs.topic) runTextParts.push(String(inputs.topic));
    if (inputs.idea) {
      if (typeof inputs.idea === "object" && inputs.idea.type === "text") {
        runTextParts.push(inputs.idea.content);
      } else if (typeof inputs.idea === "string") {
        runTextParts.push(inputs.idea);
      }
    }
    if (inputs.experimental_log) {
      if (typeof inputs.experimental_log === "object" && inputs.experimental_log.type === "text") {
        runTextParts.push(inputs.experimental_log.content);
      } else if (typeof inputs.experimental_log === "string") {
        runTextParts.push(inputs.experimental_log);
      }
    }
    if (outputs.output_dir) runTextParts.push(String(outputs.output_dir));

    const runText = runTextParts.join(" ").trim();

    if (!runText) {
      throw new HttpError(400, "no_content", "Run has no text content to compare");
    }

    const paperResult = await db
      .select({
        id: papers.id,
        title: papers.title,
        fullText: papers.fullText,
      })
      .from(papers);

    const paperRows = (paperResult as Array<{ id: string; title: string; fullText: string | null }>).filter(
      (p) => p.fullText && p.fullText.length > 0,
    ) as Array<{ id: string; title: string; fullText: string }>;

    if (paperRows.length === 0) {
      throw new HttpError(400, "no_corpus", "No papers in similarity corpus yet");
    }

    const results = compareRunToCorpus(runText, paperRows);

    await db.delete(runSimilarity).where(eq(runSimilarity.runId, run.id));

    const inserted = await db
      .insert(runSimilarity)
      .values(
        results.map((r) => ({
          runId: run.id,
          paperId: r.paperId,
          similarity: r.similarity,
          flaggedPassages: r.flaggedPassages as Array<{ passage: string; paperPassage: string; score: number }>,
        }))
      )
      .returning();

    return json(
      {
        runId: run.id,
        checked: results.length,
        results: results.map((r) => ({
          paperId: r.paperId,
          paperTitle: r.paperTitle,
          similarity: r.similarity,
          flaggedPassages: r.flaggedPassages,
        })),
      },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}
