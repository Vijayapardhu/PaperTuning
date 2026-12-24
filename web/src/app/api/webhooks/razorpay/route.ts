import { getDb } from "../../../../db/client";
import { errorResponse, HttpError, json } from "../../../../lib/http";
import {
  handleRazorpayEvent,
  verifyRazorpaySignature,
} from "../../../../billing/razorpay-webhook";
import { env } from "../../../../env";

export const dynamic = "force-dynamic";

export async function POST(request: Request): Promise<Response> {
  try {
    if (!env.razorpayWebhookSecret) {
      throw new HttpError(
        503,
        "webhook_not_configured",
        "RAZORPAY_WEBHOOK_SECRET is not configured",
      );
    }

    const signature = request.headers.get("x-razorpay-signature");
    const body = await request.text();

    if (!verifyRazorpaySignature(body, signature, env.razorpayWebhookSecret)) {
      throw new HttpError(401, "invalid_signature", "Razorpay webhook signature verification failed");
    }

    let event: unknown;
    try {
      event = JSON.parse(body);
    } catch {
      throw new HttpError(400, "invalid_json", "Webhook body must be valid JSON");
    }

    if (
      typeof event !== "object" ||
      event === null ||
      Array.isArray(event) ||
      typeof (event as Record<string, unknown>).event !== "string" ||
      typeof (event as Record<string, unknown>).id !== "string"
    ) {
      throw new HttpError(400, "invalid_body", "Webhook body must be a Razorpay event object");
    }

    await handleRazorpayEvent(getDb(), event as { id: string; event: string; payload?: Record<string, unknown>; created_at?: number });

    return json({ received: true }, 200);
  } catch (error) {
    return errorResponse(error);
  }
}
