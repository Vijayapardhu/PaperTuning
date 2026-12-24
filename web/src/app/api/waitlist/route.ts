import { and, eq, sql } from "drizzle-orm";
import { getDb } from "../../../db/client";
import { rateLimits } from "../../../db/schema";
import { waitlist } from "../../../db/schema";
import { hitRateLimit } from "../../../lib/rate-limit";
import { errorResponse, HttpError, json, readJson } from "../../../lib/http";
import { assertSameOrigin } from "../../../lib/request";

export const dynamic = "force-dynamic";

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function clientIp(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded)   return forwarded?.split(",")[0]?.trim() || "unknown";
  const real = request.headers.get("x-real-ip");
  if (real) return real;
  return "unknown";
}


export async function POST(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const db = getDb();
    const ip = clientIp(request);

    // Rate limit per email and per IP (hashed buckets, never stored raw).
    let emailSubject = "unknown";
    let body: { email?: unknown; source?: unknown } = {};
    try {
      body = (await readJson(request)) as { email?: unknown; source?: unknown };
    } catch {
      // read past the body so rate-limit key can still be computed below.
    }
    if (typeof body.email === "string") emailSubject = body.email;

    const emailLimit = await hitRateLimit(
      db,
      { name: "waitlist_email", limit: 5, windowMs: 60_000 },
      emailSubject,
    );
    const ipLimit = await hitRateLimit(
      db,
      { name: "waitlist_ip", limit: 10, windowMs: 60_000 },
      ip,
    );
    if (!emailLimit.allowed || !ipLimit.allowed) {
      throw new HttpError(
        429,
        "rate_limited",
        "Too many waitlist signups. Try again later.",
      );
    }

    // Validate email.
    if (typeof body.email !== "string" || !EMAIL.test(body.email.trim())) {
      throw new HttpError(
        400,
        "invalid_body",
        `"email" is required and must be a valid email address`,
      );
    }
    const email = body.email.trim().toLowerCase();
    const source =
      typeof body.source === "string" && body.source.trim() !== ""
        ? body.source.trim()
        : "landing";

    // Idempotent: re-signing the same email is a no-op (already on the list).
    const existing = await db
      .select({ id: waitlist.id })
      .from(waitlist)
      .where(sql`lower(${waitlist.email}) = ${email}`)
      .limit(1);
    if (existing.length > 0) {
      return json({ ok: true, alreadyOnList: true }, 200);
    }

    const [row] = await db
      .insert(waitlist)
      .values({ email, source, createdAt: new Date() })
      .returning({ id: waitlist.id, email: waitlist.email, createdAt: waitlist.createdAt });
    if (!row) throw new HttpError(500, "waitlist_insert_failed", "Could not add you to the waitlist");

    return json(
      { ok: true, alreadyOnList: false, id: row.id, email: row.email },
      201,
    );
  } catch (error) {
    return errorResponse(error);
  }
}
