import { env } from "../env";
import { HttpError } from "./http";

const REQUEST_ID = /^[A-Za-z0-9._-]{8,64}$/;

/**
 * Correlation id for one request. A caller-supplied `x-request-id` is accepted
 * only if it is a safe token; anything else is rejected instead of being echoed
 * back into logs and response headers.
 */
export function requestIdFrom(request: Request): string {
  const raw = request.headers.get("x-request-id");
  if (raw === null) return crypto.randomUUID();
  if (!REQUEST_ID.test(raw)) {
    throw new HttpError(400, "invalid_request_id", "x-request-id must match [A-Za-z0-9._-]{8,64}");
  }
  return raw;
}

/**
 * CSRF defence for every state-changing route. Browsers always send `Origin` on
 * POST/PUT/PATCH/DELETE, so a missing header is a non-browser caller and is
 * refused rather than trusted (no "no Origin means same-origin" fallback).
 */
export function assertSameOrigin(request: Request): void {
  const origin = request.headers.get("origin");
  if (origin === null) {
    throw new HttpError(403, "origin_required", "State-changing requests must send an Origin header");
  }
  const expected = new URL(env.appUrl).origin;
  if (origin !== expected) {
    throw new HttpError(403, "cross_origin", `Origin ${origin} is not allowed`);
  }
}

/** First hop of x-forwarded-for, else x-real-ip, else null (no loopback guess). */
export function clientIpFrom(request: Request): string | null {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded !== null) {
    const first = (forwarded.split(",")[0] ?? "").trim();
    return first === "" ? null : first;
  }
  const real = request.headers.get("x-real-ip");
  return real === null || real.trim() === "" ? null : real.trim();
}
