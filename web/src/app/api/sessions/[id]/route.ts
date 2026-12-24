import { resolveContext } from "../../../../auth/context";
import { revokeSession } from "../../../../auth/session-core";
import { getDb } from "../../../../db/client";
import { errorResponse, HttpError, json } from "../../../../lib/http";
import { assertSameOrigin } from "../../../../lib/request";

export const dynamic = "force-dynamic";

const SESSION_ID = /^[0-9a-f]{64}$/;

export async function DELETE(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const { id } = await context.params;

    // Shape checks and ownership produce the same 404: an attacker must not be
    // able to tell "exists but not yours" from "does not exist".
    if (!SESSION_ID.test(id)) {
      throw new HttpError(404, "not_found", "No such session");
    }
    const revoked = await revokeSession(getDb(), id, ctx.userId);
    if (!revoked) throw new HttpError(404, "not_found", "No such session");
    return json({ revoked: true, id }, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
