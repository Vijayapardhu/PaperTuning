import { resolveContext } from "../../../../../auth/context";
import { getDb } from "../../../../../db/client";
import { runLogs, runs } from "../../../../../db/schema";
import { eq, and } from "drizzle-orm";
import { errorResponse, HttpError, json } from "../../../../../lib/http";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const { id } = await context.params;
    if (!UUID.test(id)) throw new HttpError(404, "not_found", "No such run");

    const db = getDb();
    const [run] = await db
      .select({ id: runs.id, userId: runs.userId })
      .from(runs)
      .where(and(eq(runs.id, id), eq(runs.userId, ctx.userId)))
      .limit(1);
    if (!run) throw new HttpError(404, "not_found", "No such run");

    const rows = await db
      .select({ seq: runLogs.seq, message: runLogs.message, ts: runLogs.ts })
      .from(runLogs)
      .where(eq(runLogs.runId, id))
      .orderBy(runLogs.seq);

    return json(
      {
        lines: rows.map((r) => `[${new Date(r.ts).toISOString()}] ${r.message}\n`),
      },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}
