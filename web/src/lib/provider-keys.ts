import { HttpError } from "./http";

type ProviderSpec = {
  url: (key: string) => string;
  method: "GET" | "POST";
  headers: (key: string) => Record<string, string>;
  body?: string;
  /** Statuses that mean "this key is not accepted", not "the provider is down". */
  rejectsKey: number[];
};

// The cheapest documented call that authenticates the key. Listing models is
// enough for OpenAI; NVIDIA's list endpoint is public, so its embeddings
// endpoint (403 on a bad key) is used instead; Gemini answers 400
// API_KEY_INVALID, which is also an auth answer rather than a server fault.
const SPECS: Record<string, ProviderSpec> = {
  nvidia: {
    url: () => "https://integrate.api.nvidia.com/v1/embeddings",
    method: "POST",
    headers: (key) => ({ authorization: `Bearer ${key}`, "content-type": "application/json" }),
    body: JSON.stringify({ model: "nvidia/nv-embedqa-e5-v5", input: ["ok"] }),
    rejectsKey: [401, 403],
  },
  openai: {
    url: () => "https://api.openai.com/v1/models",
    method: "GET",
    headers: (key) => ({ authorization: `Bearer ${key}` }),
    rejectsKey: [401, 403],
  },
  gemini: {
    url: (key) =>
      `https://generativelanguage.googleapis.com/v1beta/models?key=${encodeURIComponent(key)}`,
    method: "GET",
    headers: () => ({}),
    rejectsKey: [400, 401, 403],
  },
};

export const SUPPORTED_PROVIDERS = Object.keys(SPECS);

/**
 * Proves the key works before it is stored. Only the status code is inspected;
 * the response body is never read, logged, or persisted.
 */
export async function validateProviderKey(
  provider: string,
  key: string,
  fetchImpl: typeof fetch = fetch,
): Promise<void> {
  const spec = SPECS[provider];
  if (!spec) {
    throw new HttpError(400, "invalid_provider", `"provider" must be one of ${SUPPORTED_PROVIDERS.join(", ")}`);
  }

  let status: number;
  try {
    const response = await fetchImpl(spec.url(key), {
      method: spec.method,
      headers: spec.headers(key),
      ...(spec.body === undefined ? {} : { body: spec.body }),
      signal: AbortSignal.timeout(10_000),
    });
    status = response.status;
  } catch {
    throw new HttpError(502, "provider_unreachable", `${provider} key check could not reach the provider`);
  }

  if (status === 200) return;
  if (spec.rejectsKey.includes(status)) {
    throw new HttpError(400, "invalid_key", `${provider} rejected the key`);
  }
  throw new HttpError(502, "provider_validation_failed", `${provider} key check returned HTTP ${status}`);
}
