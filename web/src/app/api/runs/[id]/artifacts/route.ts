import { resolveContext } from "../../../../../auth/context";
import { getDb } from "../../../../../db/client";
import { artifacts } from "../../../../../db/schema";
import { eq, and } from "drizzle-orm";
import { errorResponse, json } from "../../../../../lib/http";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** GET /api/runs/[id]/artifacts — list all downloadable artifacts for a run. */
export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const { id } = await context.params;
    if (!UUID.test(id)) throw new Error("not_found");

    const db = getDb();
    const rows = await db
      .select({
        id: artifacts.id,
        kind: artifacts.kind,
        storagePath: artifacts.storagePath,
        sizeBytes: artifacts.sizeBytes,
        sha256: artifacts.sha256,
        createdAt: artifacts.createdAt,
      })
      .from(artifacts)
      .where(and(eq(artifacts.runId, id), eq(artifacts.userId, ctx.userId)))
      .orderBy(artifacts.createdAt);

    return json(
      {
        artifacts: rows.map((r) => ({
          id: r.id,
          kind: r.kind,
          storagePath: r.storagePath,
          sizeBytes: Number(r.sizeBytes ?? 0),
          sha256: r.sha256 ?? null,
          createdAt: r.createdAt,
          downloadUrl: `/api/runs/${id}/artifacts/${r.id}/download`,
        })),
      },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}
