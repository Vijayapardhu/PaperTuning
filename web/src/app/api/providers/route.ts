import { resolveContext } from "../../../auth/context";
import { getDb } from "../../../db/client";
import { providers } from "../../../db/schema";
import { eq } from "drizzle-orm";
import type * as schema from "../../../db/schema";
import { errorResponse, HttpError, json, readJson, requireString } from "../../../lib/http";
import { assertSameOrigin } from "../../../lib/request";

export const dynamic = "force-dynamic";

type ProviderAuth = typeof schema.providerAuth extends { enumValues: readonly (infer V)[] }
  ? V
  : never;

function requireAdmin(ctx: { role: string; userId: string }): void {
  if (ctx.role !== "admin") {
    throw new HttpError(403, "admin_required", "Only an admin can manage providers");
  }
}

function isSlug(value: string): boolean {
  return /^[a-z][a-z0-9-]*$/.test(value);
}

function isValidAuth(value: string): value is ProviderAuth {
  return ["bearer", "x-api-key", "x-goog-api-key", "query-key"].includes(value as ProviderAuth);
}

function isHttps(value: string): boolean {
  return /^https:\/\//.test(value);
}

export async function POST(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    requireAdmin(ctx);

    const body = await readJson(request);
    if (typeof body !== "object" || body === null || Array.isArray(body)) {
      throw new HttpError(400, "invalid_body", "Request body must be a JSON object");
    }

    const obj = body as Record<string, unknown>;

    const id = requireString(obj, "id");
    if (!isSlug(id)) {
      throw new HttpError(400, "invalid_body", `"id" must be a slug: lowercase letters, digits, hyphens, starting with a letter`);
    }

    const name = requireString(obj, "name");
    const baseUrl = requireString(obj, "baseUrl");
    if (!isHttps(baseUrl)) {
      throw new HttpError(400, "invalid_body", `"baseUrl" must be an https URL`);
    }

    const auth = requireString(obj, "auth");
    if (!isValidAuth(auth)) {
      throw new HttpError(400, "invalid_body", `"auth" must be one of: bearer, x-api-key, x-goog-api-key, query-key`);
    }

    const routingDynamic = obj.routing_dynamic === true;

    const db = getDb();
    const [existing] = await db.select({ id: providers.id }).from(providers).where(eq(providers.id, id)).limit(1);
    if (existing) {
      throw new HttpError(409, "provider_exists", `Provider "${id}" already exists`);
    }

    const [created] = await db
      .insert(providers)
      .values({
        id,
        name,
        baseUrl,
        auth,
        routingDynamic,
        enabled: false,
        verified: false,
      })
      .returning();

    return json(
      { provider: created },
      201,
      { "x-request-id": ctx.requestId },
    );
  } catch (error) {
    return errorResponse(error);
  }
}
