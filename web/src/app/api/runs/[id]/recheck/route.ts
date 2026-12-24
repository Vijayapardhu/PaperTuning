import { resolveContext } from "../../../../../auth/context";
import { getDb } from "../../../../../db/client";
import { errorResponse, HttpError, json } from "../../../../../lib/http";
import { assertSameOrigin } from "../../../../../lib/request";
import { recheckRun } from "../../../../../runs/recheck";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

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

    const result = await recheckRun(getDb(), { userId: ctx.userId, runId: id });
    return json(result, 202, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
