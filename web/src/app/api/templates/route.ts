import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, rm, stat, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { resolveContext } from "../../../auth/context";
import { getDb } from "../../../db/client";
import { templates } from "../../../db/schema";
import { eq } from "drizzle-orm";
import { errorResponse, HttpError, json } from "../../../lib/http";
import { assertSameOrigin } from "../../../lib/request";

export const dynamic = "force-dynamic";

// The repository root is one level up from web/ (same convention as runs/inputs.ts).
const REPO_ROOT = join(process.cwd(), "..");
const HELPER_PATH = join(REPO_ROOT, "scripts", "extract_template_zip.py");
const PYTHON_BIN = process.env.PAPER_PYTHON_BIN ?? "python";
const MAX_ZIP_BYTES = 25 * 1024 * 1024;

const TEMPLATE_COLUMNS = {
  id: templates.id,
  name: templates.name,
  venue: templates.venue,
  year: templates.year,
  filesPath: templates.filesPath,
  previewImage: templates.previewImage,
  pageLimit: templates.pageLimit,
  columns: templates.columns,
  bibliographyStyle: templates.bibliographyStyle,
  requiredSections: templates.requiredSections,
  anonymized: templates.anonymized,
  enabled: templates.enabled,
  compileVerified: templates.compileVerified,
} as const;

function requireAdmin(ctx: { role: string; userId: string }): void {
  if (ctx.role !== "admin") {
    throw new HttpError(403, "admin_required", "Only an admin can manage templates");
  }
}

function isSlug(value: string): boolean {
  return /^[a-z][a-z0-9-]*$/.test(value);
}

function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function parseOptionalPositiveInt(value: FormDataEntryValue | null, field: string): number | null {
  if (value === null || (typeof value === "string" && value.trim() === "")) return null;
  if (typeof value !== "string" || !/^\d+$/.test(value.trim())) {
    throw new HttpError(400, "invalid_body", `"${field}" must be a positive whole number`);
  }
  const n = Number.parseInt(value.trim(), 10);
  if (!Number.isInteger(n) || n <= 0) {
    throw new HttpError(400, "invalid_body", `"${field}" must be a positive whole number`);
  }
  return n;
}

function runHelper(args: string[]): Promise<{ stdout: string; stderr: string }> {
  return new Promise((resolvePromise, rejectPromise) => {
    execFile(PYTHON_BIN, args, { timeout: 120_000, maxBuffer: 4 * 1024 * 1024 }, (err, stdout, stderr) => {
      if (err) {
        rejectPromise({ stdout: String(stdout ?? ""), stderr: String(stderr ?? err.message) });
        return;
      }
      resolvePromise({ stdout: String(stdout ?? ""), stderr: String(stderr ?? "") });
    });
  });
}

export async function GET(request: Request): Promise<Response> {
  try {
    const adminView = new URL(request.url).searchParams.get("admin") === "1";
    const db = getDb();

    const base = db.select(TEMPLATE_COLUMNS).from(templates);
    let rows;
    if (adminView) {
      const ctx = await resolveContext(request);
      requireAdmin(ctx);
      rows = await base.orderBy(templates.name);
    } else {
      rows = await base.where(eq(templates.enabled, true)).orderBy(templates.name);
    }

    return json(
      { templates: rows.map((r) => ({ ...r, requiredSections: r.requiredSections ?? [] })) },
      200,
    );
  } catch (error) {
    return errorResponse(error);
  }
}

/**
 * Admin template upload: multipart form with `file` (template .zip) plus
 * name/venue/year and optional page_limit/columns/bibliography_style.
 * The zip is extracted by scripts/extract_template_zip.py into
 * templates/<slug>/ and registered disabled + unverified; an admin must
 * run the compile check and only then enable it.
 */
export async function POST(request: Request): Promise<Response> {
  let destDir: string | null = null;
  let extracted = false;
  let zipPath: string | null = null;
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    requireAdmin(ctx);

    const formData = await request.formData();
    const file = formData.get("file");
    const name = formData.get("name");
    const venue = formData.get("venue");
    const yearRaw = formData.get("year");

    if (!(file instanceof File) || file.size === 0) {
      throw new HttpError(400, "invalid_body", `"file" (template zip) is required`);
    }
    if (file.size > MAX_ZIP_BYTES) {
      throw new HttpError(413, "payload_too_large", "Template zip exceeds 25 MB");
    }
    if (typeof name !== "string" || name.trim() === "") {
      throw new HttpError(400, "invalid_body", `"name" is required`);
    }
    if (typeof venue !== "string" || venue.trim() === "") {
      throw new HttpError(400, "invalid_body", `"venue" is required`);
    }
    const year = parseOptionalPositiveInt(yearRaw, "year");
    if (year === null) {
      throw new HttpError(400, "invalid_body", `"year" is required and must be positive`);
    }
    const pageLimit = parseOptionalPositiveInt(formData.get("page_limit"), "page_limit");
    const columns = parseOptionalPositiveInt(formData.get("columns"), "columns") ?? 2;
    const bibRaw = formData.get("bibliography_style");
    const bibliographyStyle =
      typeof bibRaw === "string" && bibRaw.trim() !== "" ? bibRaw.trim() : "plain";

    const slug = slugify(name.trim());
    if (!isSlug(slug)) {
      throw new HttpError(400, "invalid_body", `Template name "${name}" does not produce a valid slug`);
    }

    const db = getDb();
    const [existing] = await db
      .select({ id: templates.id })
      .from(templates)
      .where(eq(templates.id, slug))
      .limit(1);
    if (existing) {
      throw new HttpError(409, "template_exists", `Template "${slug}" already exists`);
    }

    destDir = join(REPO_ROOT, "templates", slug);
    try {
      await stat(destDir);
      throw new HttpError(409, "template_exists", `Template directory "${slug}" already exists on disk`);
    } catch (error) {
      if ((error as NodeJS.ErrnoException)?.code !== "ENOENT") throw error;
    }

    const uploadsDir = join(REPO_ROOT, "templates", "_uploads");
    await mkdir(uploadsDir, { recursive: true });
    zipPath = join(uploadsDir, `${slug}-${randomUUID()}.zip`);
    await writeFile(zipPath, Buffer.from(await file.arrayBuffer()));

    const helperArgs = [
      HELPER_PATH,
      "--zip", zipPath,
      "--dest", destDir,
      "--name", name.trim(),
      "--venue", venue.trim(),
      "--year", String(year),
      "--columns", String(columns),
      "--bib-style", bibliographyStyle,
    ];
    if (pageLimit !== null) helperArgs.push("--page-limit", String(pageLimit));

    let extraction: unknown;
    try {
      const { stdout } = await runHelper(helperArgs);
      extracted = true;
      const lastLine = stdout.trim().split("\n").filter(Boolean).pop() ?? "{}";
      extraction = JSON.parse(lastLine);
    } catch (failure) {
      const stderr = (failure as { stderr?: string })?.stderr ?? "extraction failed";
      let message = "Template zip extraction failed";
      try {
        message = (JSON.parse(stderr.trim().split("\n").pop() ?? "{}") as { error?: string }).error ?? message;
      } catch {
        /* keep default message */
      }
      throw new HttpError(400, "invalid_template_zip", message);
    }

    const [created] = await db
      .insert(templates)
      .values({
        id: slug,
        name: name.trim(),
        venue: venue.trim(),
        year,
        filesPath: `templates/${slug}`,
        previewImage: null,
        pageLimit,
        columns,
        bibliographyStyle,
        requiredSections: [],
        anonymized: false,
        enabled: false,
        compileVerified: false,
      })
      .returning();

    return json({ template: created, extraction }, 201, { "x-request-id": ctx.requestId });
  } catch (error) {
    if (destDir && extracted) {
      await rm(destDir, { recursive: true, force: true }).catch(() => undefined);
    }
    return errorResponse(error);
  } finally {
    if (zipPath) await rm(zipPath, { force: true }).catch(() => undefined);
  }
}
