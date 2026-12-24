import { resolveContext } from "../../../auth/context";
import { listActiveSessions } from "../../../auth/session-core";
import { getDb } from "../../../db/client";
import { deviceLabel } from "../../../lib/device";
import { errorResponse, json } from "../../../lib/http";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const rows = await listActiveSessions(getDb(), ctx.userId, ctx.sessionId);
    return json(
      {
        sessions: rows.map((row) => ({
          id: row.id,
          current: row.current,
          device: deviceLabel(row.userAgent),
          userAgent: row.userAgent,
          ip: row.ip,
          createdAt: row.createdAt,
          lastSeenAt: row.lastSeenAt,
          expiresAt: row.expiresAt,
        })),
      },
      200,
      { "x-request-id": ctx.requestId },
    );
  } catch (error) {
    return errorResponse(error);
  }
}
