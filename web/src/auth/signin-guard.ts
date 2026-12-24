import { getDb } from "../db/client";
import { HttpError, json } from "../lib/http";
import { hitRateLimit, type RateLimitRule } from "../lib/rate-limit";
import { clientIpFrom, requestIdFrom } from "../lib/request";

// Magic links send email, so both dimensions are capped: one address cannot be
// flooded, and one host cannot spray many addresses.
export const SIGNIN_BY_EMAIL: RateLimitRule = { name: "signin-email", limit: 5, windowMs: 15 * 60_000 };
export const SIGNIN_BY_IP: RateLimitRule = { name: "signin-ip", limit: 30, windowMs: 15 * 60_000 };

/**
 * Rate limit gate for `POST /api/auth/signin*`. Returns a 429 response when a
 * bucket is exhausted, otherwise null and the handler proceeds.
 */
export async function enforceSigninRateLimits(request: Request): Promise<Response | null> {
  const requestId = requestIdFrom(request);
  const db = getDb();

  const form = await request.clone().formData().catch(() => {
    throw new HttpError(400, "invalid_body", "Sign-in requests must be form-encoded");
  });
  const email = String(form.get("email") ?? "").trim().toLowerCase();

  if (email !== "") {
    const byEmail = await hitRateLimit(db, SIGNIN_BY_EMAIL, email);
    if (!byEmail.allowed) return tooMany(byEmail.retryAfterSeconds, requestId);
  }

  const ip = clientIpFrom(request);
  if (ip !== null) {
    const byIp = await hitRateLimit(db, SIGNIN_BY_IP, ip);
    if (!byIp.allowed) return tooMany(byIp.retryAfterSeconds, requestId);
  }

  return null;
}

function tooMany(retryAfterSeconds: number, requestId: string): Response {
  return json(
    { error: { code: "rate_limited", message: "Too many sign-in attempts; retry later" } },
    429,
    { "retry-after": String(retryAfterSeconds), "x-request-id": requestId },
  );
}
