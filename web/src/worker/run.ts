import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { sql, eq } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type * as schema from "../db/schema";
import { humanizeText } from "../lib/humanize";
import { runs } from "../db/schema";

type Db = NodePgDatabase<typeof schema>;

const execFileAsync = promisify(execFile);

// The CLI lives at the repo root; the process runs from there so it can import
// the `methods` package.
const CLI_PATH = process.env.PAPER_CLI_PATH ?? "paper_writing_cli.py";
const CLI_TIMEOUT_MS = 300_000; // 5 minutes

export type RunResult = "succeeded" | "failed";

/**
 * Recursively walk a JSON object and humanize all string values. Plain objects
 * and arrays are traversed recursively; non-string values are left unchanged.
 */
function humanizeOutputs(value: unknown): unknown {
  if (typeof value === "string") {
    return humanizeText(value, { substitutionRate: 1 });
  }
  if (Array.isArray(value)) {
    return value.map((item) => humanizeOutputs(item));
  }
  if (value !== null && typeof value === "object") {
    const result: Record<string, unknown> = {};
    for (const [key, val] of Object.entries(value as Record<string, unknown>)) {
      result[key] = humanizeOutputs(val);
    }
    return result;
  }
  return value;
}

/**
 * Runs `paper_writing_cli.py` as a subprocess for a claimed job, updating the
 * run and job rows as it goes. Returns the final run status.
 *
 * Required inputs: `raw_materials_dir`, `latex_template_dir`.
 * Optional inputs: `output_dir` (defaults to `runs/<runId>`).
 */
export async function executeRun(
  db: Db,
  jobId: string,
  runId: string,
  inputs: Record<string, unknown>,
  now: Date = new Date(),
): Promise<RunResult> {
  const rawMaterialsDir = inputs.raw_materials_dir as string | undefined;
  const latexTemplateDir = inputs.latex_template_dir as string | undefined;
  const outputDir = (inputs.output_dir as string | undefined) ?? `runs/${runId}`;

  if (!rawMaterialsDir || !latexTemplateDir) {
    throw new Error(
      `run ${runId}: inputs must include raw_materials_dir and latex_template_dir`,
    );
  }

  // Mark the run running.
  await db.execute(sql`
    UPDATE runs SET status = 'running', started_at = ${now} WHERE id = ${runId}
  `);

  let status: RunResult;
  const finishedAt = new Date();

  try {
    await execFileAsync("python", [
      CLI_PATH,
      "--raw_materials_dir",
      rawMaterialsDir,
      "--latex_template_dir",
      latexTemplateDir,
      "--output_dir",
      outputDir,
    ], { timeout: CLI_TIMEOUT_MS });
    status = "succeeded";
  } catch {
    status = "failed";
  }

  await db.execute(sql`
    UPDATE runs
    SET status = ${status},
        finished_at = ${finishedAt},
        failure_class = ${status === "failed" ? "platform" : null}
    WHERE id = ${runId}
  `);

  await db.execute(sql`
    UPDATE jobs
    SET status = ${status === "succeeded" ? "done" : "failed"}, finished_at = ${finishedAt}
    WHERE id = ${jobId}
  `);

  // Humanize run outputs after a successful run. Outputs are scanned recursively
  // and all string values are humanized using rule-based text transformation.
  if (status === "succeeded") {
    const [runRow] = await db
      .select({ outputs: runs.outputs })
      .from(runs)
      .where(eq(runs.id, runId))
      .limit(1);

    if (runRow && runRow.outputs) {
      const outputs = runRow.outputs as Record<string, unknown>;
      const humanized = humanizeOutputs(outputs) as Record<string, unknown>;
      await db
        .update(runs)
        .set({ outputs: humanized })
        .where(eq(runs.id, runId));
    }
  }

  return status;
}
