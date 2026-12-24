import { resolveContext } from "../../../auth/context";
import { closeAccount } from "../../../account/close";
import { razorpayClient } from "../../../billing/razorpay";
import { getDb } from "../../../db/client";
import { errorResponse, json } from "../../../lib/http";
import { assertSameOrigin } from "../../../lib/request";

export const dynamic = "force-dynamic";

export async function DELETE(request: Request): Promise<Response> {
  try {
    assertSameOrigin(request);
    const ctx = await resolveContext(request);
    const result = await closeAccount(getDb(), ctx.userId, { billing: razorpayClient() });
    return json(result, 200, { "x-request-id": ctx.requestId });
  } catch (error) {
    return errorResponse(error);
  }
}
