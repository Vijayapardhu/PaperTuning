import { and, eq, gt } from "drizzle-orm";
import { resolveContext, sessionStillValid } from "../../../../../auth/context";
import { getDb } from "../../../../../db/client";
import { runs, runEvents } from "../../../../../db/schema";
import { env } from "../../../../../env";
import { errorResponse, HttpError } from "../../../../../lib/http";

export const dynamic = "force-dynamic";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  try {
    const ctx = await resolveContext(request);
    const { id } = await context.params;
    if (!UUID.test(id)) throw new HttpError(404, "not_found", "No such run");

    const db = getDb();
    const [run] = await db
      .select({ id: runs.id, status: runs.status })
      .from(runs)
      .where(and(eq(runs.id, id), eq(runs.userId, ctx.userId)))
      .limit(1);
    if (!run) throw new HttpError(404, "not_found", "No such run");

    const encoder = new TextEncoder();
    // Resume point: the browser resends the last id it saw as Last-Event-ID on
    // reconnect. Only events strictly after it are sent, so a reconnect never
    // repeats or skips an event.
    const resumeFrom = ((): number => {
      const header = request.headers.get("last-event-id");
      const query = new URL(request.url).searchParams.get("lastEventId");
      const raw = header ?? query;
      if (!raw) return 0;
      const value = Number(raw);
      return Number.isInteger(value) && value >= 0 ? value : 0;
    })();

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        let closed = false;
        let timer: ReturnType<typeof setTimeout> | undefined;
        let lastStatus: string = run.status;
        let lastEventId = resumeFrom;

        const send = (event: string, data: unknown, id?: number): void => {
          if (closed) return;
          try {
            const idLine = id === undefined ? "" : `id: ${id}\n`;
            controller.enqueue(
              encoder.encode(`${idLine}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`),
            );
          } catch {
            closed = true;
          }
        };
        const close = (): void => {
          if (closed) return;
          closed = true;
          if (timer) clearTimeout(timer);
          try {
            controller.close();
          } catch {
            // Already closed by the client.
          }
        };

        send("ready", { runId: run.id, status: lastStatus, requestId: ctx.requestId });

        const tick = async (): Promise<void> => {
          if (closed) return;
          try {
            // Same authority function as resolveContext, keyed by session id:
            // revocation, idle expiry and suspension all end the stream.
            if (!(await sessionStillValid(ctx.sessionId))) {
              send("session_revoked", { reason: "session is no longer valid" });
              close();
              return;
            }

            const [current] = await db
              .select({ status: runs.status })
              .from(runs)
              .where(eq(runs.id, run.id))
              .limit(1);
            if (!current) {
              send("run_deleted", { runId: run.id });
              close();
              return;
            }
            // Stream new per-run events (one row per quality gate) as default
            // SSE messages, so an EventSource onmessage handler receives them.
            const events = await db
              .select({
                id: runEvents.id,
                seq: runEvents.seq,
                step: runEvents.step,
                level: runEvents.level,
                kind: runEvents.kind,
                message: runEvents.message,
                payload: runEvents.payload,
                createdAt: runEvents.createdAt,
              })
              .from(runEvents)
              .where(and(eq(runEvents.runId, run.id), gt(runEvents.seq, lastEventId)))
              .orderBy(runEvents.seq)
              .limit(50);
            for (const ev of events) {
              lastEventId = ev.seq;
              send(
                "message",
                {
                  type: ev.kind,
                  step: ev.step,
                  level: ev.level,
                  runId: run.id,
                  eventId: ev.seq,
                  message: ev.message,
                  payload: ev.payload,
                  createdAt: ev.createdAt,
                },
                ev.seq,
              );
            }

            const TERMINAL = new Set(["succeeded", "failed", "needs_review"]);

            if (current.status !== lastStatus) {
              lastStatus = current.status;
              send("status", { runId: run.id, status: current.status });
              // Close the stream with a final event once the run reaches a
              // terminal state, so the client knows the feed is complete and
              // doesn't keep polling a finished run.
              if (TERMINAL.has(current.status)) {
                send(
                  "run_ended",
                  { runId: run.id, status: current.status },
                  lastEventId,
                );
                close();
                return;
              }
            } else if (!closed) {
              controller.enqueue(encoder.encode(": keepalive\n\n"));
            }
            timer = setTimeout(tick, env.sseSessionCheckMs);
          } catch {
            send("error", { message: "stream failed" });
            close();
          }
        };

        timer = setTimeout(tick, env.sseSessionCheckMs);

        request.signal.addEventListener("abort", () => {
          clearTimeout(timer);
          close();
        });
      },
    });

    return new Response(stream, {
      headers: {
        "content-type": "text/event-stream; charset=utf-8",
        "cache-control": "no-cache, no-transform",
        connection: "keep-alive",
        "x-accel-buffering": "no",
        "x-request-id": ctx.requestId,
      },
    });
  } catch (error) {
    return errorResponse(error);
  }
}
