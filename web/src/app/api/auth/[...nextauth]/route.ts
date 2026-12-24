import { handlers } from "../../../../auth/auth";
import { enforceSigninRateLimits } from "../../../../auth/signin-guard";
import { errorResponse } from "../../../../lib/http";
import { assertSameOrigin } from "../../../../lib/request";
import type { NextRequest } from "next/server";

export const { GET } = handlers;

export async function POST(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    if (new URL(request.url).pathname.startsWith("/api/auth/signin")) {
      const limited = await enforceSigninRateLimits(request);
      if (limited) return limited;
    }
    return await handlers.POST(request as NextRequest);
  } catch (error) {
    return errorResponse(error);
  }
}
