import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { cp, mkdtemp, readFile, rm, stat } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { resolveContext } from "../../../../../auth/context";
import { getDb } from "../../../../../db/client";
import { templates } from "../../../../../db/schema";
import { eq } from "drizzle-orm";
import { errorResponse, HttpError, json } from "../../../../../lib/http";
import { assertSameOrigin } from "../../../../../lib/request";

export const dynamic = "force-dynamic";

// The repository root is one level up from web/ (same convention as runs/inputs.ts).
const REPO_ROOT = join(process.cwd(), "..");
const PDFLATEX_BIN = process.env.PAPER_PDFLATEX_BIN ?? "pdflatex";
const BIBTEX_BIN = process.env.PAPER_BIBTEX_BIN ?? "bibtex";
const COMPILE_TIMEOUT_MS = 180_000;

function requireAdmin(ctx: { role: string; userId: string }): void {
  if (ctx.role !== "admin") {
    throw new HttpError(403, "admin_required", "Only an admin can manage templates");
  }
}

function run(
  cmd: string,
  args: string[],
  cwd: string,
): Promise<{ code: number; out: string }> {
  return new Promise((resolvePromise) => {
    execFile(
      cmd,
      args,
      { cwd, timeout: COMPILE_TIMEOUT_MS, maxBuffer: 8 * 1024 * 1024 },
      (err, stdout, stderr) => {
        const code = err ? (typeof err.code === "number" ? err.code : 1) : 0;
        resolvePromise({ code, out: `${stdout ?? ""}${stderr ?? ""}` });
      },
    );
  });
}

/**
 * Compile-check a template: copy its directory to a temp dir, run
 * pdflatex (plus bibtex when the aux file references a bibliography),
 * and record compileVerified based on a clean final pass producing
 * template.pdf. The stored template directory is never compiled in place.
 */
export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  let workDir: string | null = null;
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    requireAdmin(ctx);
    const { id } = await params;

    const db = getDb();
    const [row] = await db
      .select({ id: templates.id, filesPath: templates.filesPath })
      .from(templates)
      .where(eq(templates.id, id))
      .limit(1);
    if (!row) {
      throw new HttpError(404, "template_not_found", `Template "${id}" does not exist`);
    }

    const srcDir = join(REPO_ROOT, row.filesPath);
    const templateTex = join(srcDir, "template.tex");
    try {
      await stat(templateTex);
    } catch {
      throw new HttpError(400, "template_incomplete", "Template directory has no template.tex");
    }

    workDir = await mkdtemp(join(tmpdir(), `tpl-verify-${randomUUID()}-`));
    await cp(srcDir, workDir, { recursive: true });

    const pdflatexArgs = ["-interaction=nonstopmode", "-halt-on-error", "template.tex"];
    let last = await run(PDFLATEX_BIN, pdflatexArgs, workDir);

    if (last.code === 0) {
      let aux = "";
      try {
        aux = await readFile(join(workDir, "template.aux"), "utf-8");
      } catch {
        aux = "";
      }
      if (aux.includes("\\bibdata")) {
        await run(BIBTEX_BIN, ["template"], workDir); // best effort; pdflatex decides
      }
      last = await run(PDFLATEX_BIN, pdflatexArgs, workDir);
      if (last.code === 0) {
        last = await run(PDFLATEX_BIN, pdflatexArgs, workDir);
      }
    }

    let pdfOk = false;
    try {
      const st = await stat(join(workDir, "template.pdf"));
      pdfOk = st.size > 0;
    } catch {
      pdfOk = false;
    }
    const ok = last.code === 0 && pdfOk;

    await db
      .update(templates)
      .set({ compileVerified: ok })
      .where(eq(templates.id, id));

    return json(
      { ok, templateId: id, logTail: last.out.slice(-3000) },
      200,
      { "x-request-id": ctx.requestId },
    );
  } catch (error) {
    return errorResponse(error);
  } finally {
    if (workDir) await rm(workDir, { recursive: true, force: true }).catch(() => undefined);
  }
}
