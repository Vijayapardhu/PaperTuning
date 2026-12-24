import { resolveContext } from "../../../auth/context";
import { getDb } from "../../../db/client";
import { templates, byokKeys, runs } from "../../../db/schema";
import { eq, and, sql } from "drizzle-orm";
import { errorResponse, HttpError, json } from "../../../lib/http";
import { assertSameOrigin } from "../../../lib/request";
import { startRun } from "../../../runs/start";
import { saveRunInputs } from "../../../runs/inputs";

export const dynamic = "force-dynamic";

const MAX_FILE_BYTES = 5 * 1024 * 1024; // 5 MB per file
const MAX_FILES = 10;

const ALLOWED_IDEA_TYPES = ["text/markdown", "text/plain", "application/markdown"];
const ALLOWED_LOG_TYPES = ["text/markdown", "text/plain", "application/markdown"];
const ALLOWED_FIGURE_TYPES = ["image/png", "image/jpeg", "image/jpg", "application/pdf"];

function sanitizeFilename(name: string): string {
  // Keep only alphanumerics, dots, dashes, underscores. No path separators.
  return name.replace(/[^a-zA-Z0-9._-]/g, "_").replace(/\.+/g, ".");
}

export async function POST(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);

    const formData = await request.formData();

    const topic = formData.get("topic");
    const paperTitle = formData.get("paper_title");
    const ideaText = formData.get("idea_text");
    const ideaFile = formData.get("idea_file");
    const experimentalLogText = formData.get("experimental_log_text");
    const experimentalLogFile = formData.get("experimental_log_file");
    const figures = formData.getAll("figures");
    const templateId = formData.get("template_id");
    const provider = formData.get("provider");
    const model = formData.get("model");
    const targetPagesRaw = formData.get("target_pages");

    // ---- validate required scalar fields ----
    if (typeof topic !== "string" || topic.trim() === "") {
      throw new HttpError(400, "invalid_body", `"topic" is required and must be a non-empty string`);
    }
    if (typeof templateId !== "string" || templateId.trim() === "") {
      throw new HttpError(400, "invalid_body", `"template_id" is required`);
    }
    if (typeof provider !== "string" || provider.trim() === "") {
      throw new HttpError(400, "invalid_body", `"provider" is required`);
    }

    // ---- validate template exists and is enabled ----
    const db = getDb();
    const [template] = await db
      .select({
        id: templates.id,
        enabled: templates.enabled,
        compileVerified: templates.compileVerified,
        pageLimit: templates.pageLimit,
      })
      .from(templates)
      .where(eq(templates.id, templateId))
      .limit(1);
    if (!template) {
      throw new HttpError(400, "invalid_body", `Template "${templateId}" does not exist`);
    }
    if (!template.enabled) {
      throw new HttpError(400, "invalid_body", `Template "${templateId}" is not enabled`);
    }
    if (!template.compileVerified) {
      throw new HttpError(400, "invalid_body", `Template "${templateId}" has not been compile-verified`);
    }

    // ---- validate optional target_pages (total length incl. references) ----
    let targetPages: number | null = null;
    if (typeof targetPagesRaw === "string" && targetPagesRaw.trim() !== "") {
      if (!/^\d+$/.test(targetPagesRaw.trim())) {
        throw new HttpError(400, "invalid_body", `"target_pages" must be a whole number between 1 and 30`);
      }
      const n = Number.parseInt(targetPagesRaw.trim(), 10);
      if (!Number.isInteger(n) || n < 1 || n > 30) {
        throw new HttpError(400, "invalid_body", `"target_pages" must be a whole number between 1 and 30`);
      }
      if (template.pageLimit !== null && n > template.pageLimit) {
        throw new HttpError(
          400,
          "target_pages_exceed_limit",
          `Template "${templateId}" allows at most ${template.pageLimit} pages including references`,
        );
      }
      targetPages = n;
    }

    // ---- validate provider matches a user BYOK key ----
    const [key] = await db
      .select({ provider: byokKeys.provider })
      .from(byokKeys)
      .where(and(eq(byokKeys.userId, ctx.userId), eq(byokKeys.provider, provider)))
      .limit(1);
    if (!key || key.provider !== provider) {
      throw new HttpError(
        400,
        "invalid_body",
        `No verified BYOK key for provider "${provider}" found for your account`,
      );
    }

    // ---- validate idea: text or file, not both ----
    let idea: { type: "text"; content: string } | { type: "file"; filename: string } | null = null;
    const hasIdeaText = typeof ideaText === "string" && ideaText.trim() !== "";
    const hasIdeaFile = ideaFile instanceof File;
    if (hasIdeaText && hasIdeaFile) {
      throw new HttpError(400, "invalid_body", "Provide either idea text or an idea file, not both");
    }
    if (!hasIdeaText && !hasIdeaFile) {
      throw new HttpError(400, "invalid_body", "Either idea text or an idea file is required");
    }
    if (hasIdeaText) {
      idea = { type: "text", content: ideaText };
    } else {
      const file = ideaFile as File;
      if (file.size > MAX_FILE_BYTES) {
        throw new HttpError(413, "payload_too_large", "idea_file exceeds 5 MB");
      }
      if (!ALLOWED_IDEA_TYPES.includes(file.type)) {
        throw new HttpError(400, "invalid_body", `idea_file type "${file.type}" is not allowed`);
      }
      idea = { type: "file", filename: sanitizeFilename(file.name) };
    }

    // ---- validate experimental_log: text or file, not both ----
    let experimentalLog:
      | { type: "text"; content: string }
      | { type: "file"; filename: string }
      | null = null;
    const hasLogText =
      typeof experimentalLogText === "string" && experimentalLogText.trim() !== "";
    const hasLogFile = experimentalLogFile instanceof File;
    if (hasLogText && hasLogFile) {
      throw new HttpError(
        400,
        "invalid_body",
        "Provide either experimental log text or a file, not both",
      );
    }
    if (!hasLogText && !hasLogFile) {
      throw new HttpError(
        400,
        "invalid_body",
        "Either experimental log text or a file is required",
      );
    }
    if (hasLogText) {
      experimentalLog = { type: "text", content: experimentalLogText };
    } else {
      const file = experimentalLogFile as File;
      if (file.size > MAX_FILE_BYTES) {
        throw new HttpError(413, "payload_too_large", "experimental_log_file exceeds 5 MB");
      }
      if (!ALLOWED_LOG_TYPES.includes(file.type)) {
        throw new HttpError(
          400,
          "invalid_body",
          `experimental_log_file type "${file.type}" is not allowed`,
        );
      }
      experimentalLog = { type: "file", filename: sanitizeFilename(file.name) };
    }

    // ---- validate figures (optional) ----
    let figuresList: Array<{ filename: string }> = [];
    if (figures.length > 0) {
      if (figures.length > MAX_FILES) {
        throw new HttpError(400, "invalid_body", `Maximum ${MAX_FILES} figures allowed`);
      }
      for (const f of figures) {
        const file = f as File;
        if (file.size > MAX_FILE_BYTES) {
          throw new HttpError(413, "payload_too_large", `Figure "${file.name}" exceeds 5 MB`);
        }
        if (!ALLOWED_FIGURE_TYPES.includes(file.type)) {
          throw new HttpError(
            400,
            "invalid_body",
            `Figure "${file.name}" type "${file.type}" is not allowed`,
          );
        }
        figuresList.push({ filename: sanitizeFilename(file.name) });
      }
    }

    // ---- model is optional ----
    const modelStr = typeof model === "string" && model.trim() !== "" ? model : null;

    // ---- start the run (creates run, ledger, job in one transaction) ----
    const result = await startRun(getDb(), {
      userId: ctx.userId,
      inputs: {
        topic: topic.trim(),
        paper_title: typeof paperTitle === "string" && paperTitle.trim() !== "" ? paperTitle.trim() : null,
        idea,
        experimental_log: experimentalLog,
        figures: figuresList,
        template_id: templateId,
        target_pages: targetPages,
        provider,
        model: modelStr,
      },
      now: new Date(),
    });

    // ---- save uploaded files to runs/<runId>/inputs/ ----
    await saveRunInputs(getDb(), result.runId, {
      ideaFile: hasIdeaFile ? (ideaFile as File) : null,
      ideaText: hasIdeaText ? ideaText : null,
      experimentalLogFile: hasLogFile ? (experimentalLogFile as File) : null,
      experimentalLogText: hasLogText ? experimentalLogText : null,
      figures: figuresList.map((_, i) => figures[i] as File),
    });

    return json(result, 202, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}

export async function GET(request: Request): Promise<Response> {
  try {
    const ctx = await resolveContext(request);

    const { searchParams } = new URL(request.url);
    const statusFilter = searchParams.get("status");
    const page = Math.max(1, parseInt(searchParams.get("page") ?? "1", 10));
    const pageSize = Math.min(
      50,
      Math.max(1, parseInt(searchParams.get("page_size") ?? "20", 10)),
    );
    const offset = (page - 1) * pageSize;

    const db = getDb();

    const whereConditions = [eq(runs.userId, ctx.userId)];
    if (statusFilter && ["queued", "running", "succeeded", "needs_review", "failed"].includes(statusFilter)) {
      whereConditions.push(eq(runs.status, statusFilter as "queued" | "running" | "succeeded" | "failed"));
    }

    const [rows, countRows] = await Promise.all([
      db
        .select({
          id: runs.id,
          status: runs.status,
          inputs: runs.inputs,
          outputs: runs.outputs,
          createdAt: runs.createdAt,
          startedAt: runs.startedAt,
          finishedAt: runs.finishedAt,
          failureClass: runs.failureClass,
          scrubbedAt: runs.scrubbedAt,
        })
        .from(runs)
        .where(and(...whereConditions))
        .orderBy(runs.createdAt)
        .limit(pageSize)
        .offset(offset),
      db
        .select({ count: sql`count(*)::int` })
        .from(runs)
        .where(and(...whereConditions)),
    ]);

    const total = Number(countRows[0]?.count ?? 0);

    return json(
      {
        runs: rows.map((r) => {
          const inputs = typeof r.inputs === "string" ? JSON.parse(r.inputs) : (r.inputs ?? {});
          return {
            id: r.id,
            status: r.status,
            topic: (inputs as Record<string, unknown>)?.topic ?? "",
            templateId: (inputs as Record<string, unknown>)?.template_id ?? "",
            provider: (inputs as Record<string, unknown>)?.provider ?? "",
            createdAt: r.createdAt,
            startedAt: r.startedAt,
            finishedAt: r.finishedAt,
            failureClass: r.failureClass,
            scrubbedAt: r.scrubbedAt,
          };
        }),
        page,
        pageSize,
        total,
      },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}
