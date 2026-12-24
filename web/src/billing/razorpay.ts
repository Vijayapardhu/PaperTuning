import { env } from "../env";
import { HttpError } from "../lib/http";

export type BillingClient = {
  /** Cancels an active Razorpay subscription; throws when Razorpay refuses. */
  cancelSubscription(providerSubscriptionId: string): Promise<void>;
};

export function razorpayClient(
  keys: { id: string; secret: string } = { id: env.razorpayKeyId, secret: env.razorpayKeySecret },
): BillingClient {
  return {
    async cancelSubscription(providerSubscriptionId: string): Promise<void> {
      if (keys.id === "" || keys.secret === "") {
        throw new HttpError(
          503,
          "billing_not_configured",
          "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required to cancel a subscription",
        );
      }

      let response: Response;
      try {
        response = await fetch(
          `https://api.razorpay.com/v1/subscriptions/${encodeURIComponent(providerSubscriptionId)}/cancel`,
          {
            method: "POST",
            headers: {
              authorization: `Basic ${Buffer.from(`${keys.id}:${keys.secret}`).toString("base64")}`,
              "content-type": "application/json",
            },
            body: JSON.stringify({ cancel_at_cycle_end: 0 }),
            signal: AbortSignal.timeout(10_000),
          },
        );
      } catch {
        throw new HttpError(502, "billing_unreachable", "Razorpay could not be reached");
      }

      if (!response.ok) {
        throw new HttpError(
          502,
          "billing_cancel_failed",
          `Razorpay cancel returned HTTP ${response.status}`,
        );
      }
    },
  };
}
