import { resolveContext } from "../../../../auth/context";
import { getDb } from "../../../../db/client";
import { templates } from "../../../../db/schema";
import { eq } from "drizzle-orm";
import { errorResponse, HttpError, json, readJson } from "../../../../lib/http";
import { assertSameOrigin } from "../../../../lib/request";

export const dynamic = "force-dynamic";

function requireAdmin(ctx: { role: string; userId: string }): void {
  if (ctx.role !== "admin") {
    throw new HttpError(403, "admin_required", "Only an admin can manage templates");
  }
}

/** Enable/disable a template. Enabling requires compileVerified (schema rule). */
export async function PATCH(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    requireAdmin(ctx);
    const { id } = await params;

    const body = await readJson(request);
    if (typeof body !== "object" || body === null || Array.isArray(body)) {
      throw new HttpError(400, "invalid_body", "Request body must be a JSON object");
    }
    const enabled = (body as Record<string, unknown>).enabled;
    if (typeof enabled !== "boolean") {
      throw new HttpError(400, "invalid_body", `"enabled" must be a boolean`);
    }

    const db = getDb();
    const [row] = await db
      .select({ id: templates.id, compileVerified: templates.compileVerified })
      .from(templates)
      .where(eq(templates.id, id))
      .limit(1);
    if (!row) {
      throw new HttpError(404, "template_not_found", `Template "${id}" does not exist`);
    }
    if (enabled && !row.compileVerified) {
      throw new HttpError(
        409,
        "compile_not_verified",
        "Run the compile check before enabling this template",
      );
    }

    const [updated] = await db
      .update(templates)
      .set({ enabled })
      .where(eq(templates.id, id))
      .returning();
    return json({ template: updated }, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
