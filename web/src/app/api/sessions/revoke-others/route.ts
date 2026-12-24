import { resolveContext } from "../../../../auth/context";
import { revokeOtherSessions } from "../../../../auth/session-core";
import { getDb } from "../../../../db/client";
import { errorResponse, json } from "../../../../lib/http";
import { assertSameOrigin } from "../../../../lib/request";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const revoked = await revokeOtherSessions(getDb(), ctx.userId, ctx.sessionId);
    return json({ revoked }, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
