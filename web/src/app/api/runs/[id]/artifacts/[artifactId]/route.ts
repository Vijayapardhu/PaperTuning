import { resolveContext } from "../../../../../../auth/context";
import { getDb } from "../../../../../../db/client";
import { artifacts } from "../../../../../../db/schema";
import { eq, and } from "drizzle-orm";
import { errorResponse, HttpError } from "../../../../../../lib/http";
import { existsSync, statSync, createReadStream } from "fs";
import { join } from "path";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** GET /api/runs/[id]/artifacts/[artifactId]/download — download a single artifact. */
export async function GET(
  request: Request,
  context: { params: Promise<{ id: string; artifactId: string }> },
): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const { id: runId, artifactId } = await context.params;
    if (!UUID.test(runId)) throw new HttpError(404, "not_found", "No such run");
    if (!UUID.test(artifactId)) throw new HttpError(404, "not_found", "No such artifact");

    const db = getDb();
    const [row] = await db
      .select({
        id: artifacts.id,
        storagePath: artifacts.storagePath,
        sizeBytes: artifacts.sizeBytes,
        sha256: artifacts.sha256,
      })
      .from(artifacts)
      .where(
        and(
          eq(artifacts.id, artifactId),
          eq(artifacts.runId, runId),
          eq(artifacts.userId, ctx.userId),
        ),
      )
      .limit(1);

    if (!row) throw new HttpError(404, "not_found", "Artifact not found");

    // Next.js/Turbopack __dirname is unreliable; use process.cwd() (web/ dir)
    // and go up one level to reach the repo root where storage_path is relative to.
    const repoRoot = join(process.cwd(), "..");
    const absPath = join(repoRoot, row.storagePath);
    if (!existsSync(absPath)) {
      throw new HttpError(404, "not_found", "Artifact file not found on disk");
    }

    const stat = statSync(absPath);
    const stream = createReadStream(absPath);

    const ext = row.storagePath.split(".").pop()?.toLowerCase() ?? "";
    const contentType =
      ext === "pdf" ? "application/pdf"
      : ext === "tex" ? "text/x-tex"
      : ext === "docx" ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
      : ext === "bib" ? "application/x-bibtex"
      : ext === "json" ? "application/json"
      : "application/octet-stream";

    const fileName = row.storagePath.split("/").pop() ?? "download";

    return new Response(stream as unknown as ReadableStream, {
      status: 200,
      headers: {
        "content-type": contentType,
        "content-length": String(stat.size),
        "content-disposition": `attachment; filename="${fileName}"`,
        "x-request-id": ctx.requestId,
      },
    });
  } catch (error) {
    return errorResponse(error);
  }
}
