import { writeFile, mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { runs, templates } from "../db/schema";
import { eq } from "drizzle-orm";

type Db = NodePgDatabase<typeof schema>;

// The repository root is one level up from web/.
const REPO_ROOT = join(process.cwd(), "..");

export interface RunInputsToSave {
  ideaFile: File | null;
  ideaText: string | null;
  experimentalLogFile: File | null;
  experimentalLogText: string | null;
  figures: File[];
}

/**
 * Saves uploaded run input files to `runs/<runId>/raw_materials/`
 * and updates the run's `inputs` column with server-derived storage paths.
 *
 * No client-supplied path is ever stored. All paths are derived from the run id.
 * Reads the current inputs from the DB (set by startRun) and merges in paths.
 */
export async function saveRunInputs(
  db: Db,
  runId: string,
  toSave: RunInputsToSave,
): Promise<void> {
  // Read current inputs from DB (set by startRun)
  const [run] = await db
    .select({ inputs: runs.inputs })
    .from(runs)
    .where(eq(runs.id, runId))
    .limit(1);
  if (!run) throw new Error(`saveRunInputs: run ${runId} not found`);

  const currentInputs = (run.inputs as Record<string, unknown>) ?? {};

  // Look up template files_path for latex_template_dir
  const [template] = await db
    .select({ filesPath: templates.filesPath })
    .from(templates)
    .where(eq(templates.id, String(currentInputs.template_id ?? "")))
    .limit(1);

  const rawDir = join(REPO_ROOT, "runs", runId, "raw_materials");
  const figuresDir = join(rawDir, "figures");

  await mkdir(rawDir, { recursive: true });
  await mkdir(figuresDir, { recursive: true });

  // Save idea
  let idea:
    | { type: "text"; content: string; filename?: string; storage_path?: string }
    | { type: "file"; filename: string; storage_path: string };
  if (toSave.ideaFile) {
    const buf = Buffer.from(await toSave.ideaFile.arrayBuffer());
    const safeName = sanitizeFilename(toSave.ideaFile.name);
    const path = join(rawDir, safeName);
    await writeFile(path, buf);
    idea = {
      type: "file",
      filename: safeName,
      storage_path: `runs/${runId}/raw_materials/${safeName}`,
    };
  } else {
    const safeName = "idea_sparse.md";
    const path = join(rawDir, safeName);
    await writeFile(path, toSave.ideaText ?? "");
    idea = {
      type: "text",
      content: toSave.ideaText ?? "",
      filename: safeName,
      storage_path: `runs/${runId}/raw_materials/${safeName}`,
    };
  }

  // Save experimental log
  let experimentalLog:
    | { type: "text"; content: string; filename?: string; storage_path?: string }
    | { type: "file"; filename: string; storage_path: string };
  if (toSave.experimentalLogFile) {
    const buf = Buffer.from(await toSave.experimentalLogFile.arrayBuffer());
    const safeName = sanitizeFilename(toSave.experimentalLogFile.name);
    const path = join(rawDir, safeName);
    await writeFile(path, buf);
    experimentalLog = {
      type: "file",
      filename: safeName,
      storage_path: `runs/${runId}/raw_materials/${safeName}`,
    };
  } else {
    const safeName = "experimental_log.md";
    const path = join(rawDir, safeName);
    await writeFile(path, toSave.experimentalLogText ?? "");
    experimentalLog = {
      type: "text",
      content: toSave.experimentalLogText ?? "",
      filename: safeName,
      storage_path: `runs/${runId}/raw_materials/${safeName}`,
    };
  }

  // Save figures
  const figures: Array<{ filename: string; storage_path: string }> = [];
  for (const file of toSave.figures) {
    const buf = Buffer.from(await file.arrayBuffer());
    const safeName = sanitizeFilename(file.name);
    const path = join(figuresDir, safeName);
    await writeFile(path, buf);
    figures.push({
      filename: safeName,
      storage_path: `runs/${runId}/raw_materials/figures/${safeName}`,
    });
  }

  // Merge everything into inputs and update DB
  await db
    .update(runs)
    .set({
      inputs: {
        ...currentInputs,
        idea,
        experimental_log: experimentalLog,
        figures,
        raw_materials_dir: `runs/${runId}/raw_materials`,
        latex_template_dir: template?.filesPath ?? "",
      },
    })
    .where(eq(runs.id, runId));
}

function sanitizeFilename(name: string): string {
  return name.replace(/[^a-zA-Z0-9._-]/g, "_").replace(/\.+/g, ".");
}
