import { and, eq } from "drizzle-orm";
import { resolveContext } from "../../../../auth/context";
import { byokKeys } from "../../../../db/schema";
import { getDb } from "../../../../db/client";
import { encryptSecret, lastFour } from "../../../../lib/byok";
import { errorResponse, HttpError, json, readJson, requireString } from "../../../../lib/http";
import { validateProviderKey } from "../../../../lib/provider-keys";
import { assertSameOrigin } from "../../../../lib/request";

export const dynamic = "force-dynamic";

const MIN_KEY_LENGTH = 8;

function providerFrom(body: unknown): string {
  return requireString(body, "provider");
}

function rejectClientSuppliedLast4(body: unknown): void {
  if (typeof body === "object" && body !== null && "last4" in body) {
    throw new HttpError(
      400,
      "client_supplied_last4",
      "last4 is derived from the key by the server and must not be sent",
    );
  }
}

export async function PUT(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const body = await readJson(request);
    rejectClientSuppliedLast4(body);
    const provider = providerFrom(body);
    const key = requireString(body, "key").trim();
    if (key.length < MIN_KEY_LENGTH) {
      throw new HttpError(400, "invalid_key", `"key" must be at least ${MIN_KEY_LENGTH} characters`);
    }

    // Nothing is written until the provider confirms the key works.
    await validateProviderKey(provider, key);

    const derivedLast4 = lastFour(key);
    await getDb()
      .insert(byokKeys)
      .values({
        userId: ctx.userId,
        provider,
        cipherText: encryptSecret(key),
        last4: derivedLast4,
      })
      .onConflictDoUpdate({
        target: [byokKeys.userId, byokKeys.provider],
        set: { cipherText: encryptSecret(key), last4: derivedLast4, createdAt: new Date() },
      });

    return json({ provider, last4: derivedLast4 }, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}

export async function DELETE(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const body = await readJson(request);
    rejectClientSuppliedLast4(body);
    const provider = providerFrom(body);
    const removed = await getDb()
      .delete(byokKeys)
      .where(and(eq(byokKeys.userId, ctx.userId), eq(byokKeys.provider, provider)))
      .returning({ id: byokKeys.id });
    if (removed.length !== 1) {
      throw new HttpError(404, "not_found", `No stored key for provider ${provider}`);
    }
    return json({ provider, deleted: true }, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
