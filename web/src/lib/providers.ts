import { HttpError } from "./http";

type ProviderSpec = {
  baseUrl: string;
  auth: "bearer" | "x-api-key" | "x-goog-api-key" | "query-key";
  rejectsKey: number[];
};

/** Everything from Group 2 plus the Group-1 rows that probe as plain OpenAI-compatible. */
const SPECS: Record<string, ProviderSpec> = {
  tokenrouter: { baseUrl: "https://api.tokenrouter.io/v1", auth: "bearer", rejectsKey: [401, 403] },
  openrouter: { baseUrl: "https://openrouter.ai/api/v1", auth: "bearer", rejectsKey: [401, 403] },
  vercel_ai_gateway: { baseUrl: "https://ai-gateway.vercel.sh/v1", auth: "bearer", rejectsKey: [401, 403] },
  portkey: { baseUrl: "https://api.portkey.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  helicone: { baseUrl: "https://ai-gateway.helicone.ai/ai", auth: "bearer", rejectsKey: [401, 403] },
  requesty: { baseUrl: "https://router.requesty.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  huggingface_router: { baseUrl: "https://router.huggingface.co/v1", auth: "bearer", rejectsKey: [401, 403] },
  openai: { baseUrl: "https://api.openai.com/v1", auth: "bearer", rejectsKey: [401, 403] },
  nvidia_nim: { baseUrl: "https://integrate.api.nvidia.com/v1", auth: "bearer", rejectsKey: [401, 403] },
  groq: { baseUrl: "https://api.groq.com/openai/v1", auth: "bearer", rejectsKey: [401, 403] },
  together: { baseUrl: "https://api.together.xyz/v1", auth: "bearer", rejectsKey: [401, 403] },
  fireworks: { baseUrl: "https://api.fireworks.ai/inference/v1", auth: "bearer", rejectsKey: [401, 403] },
  mistral: { baseUrl: "https://api.mistral.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  deepseek: { baseUrl: "https://api.deepseek.com/v1", auth: "bearer", rejectsKey: [401, 403] },
  xai: { baseUrl: "https://api.x.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  cerebras: { baseUrl: "https://api.cerebras.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  sambanova: { baseUrl: "https://api.sambanova.ai/v1", auth: "bearer", rejectsKey: [401, 403] },
  deepinfra: { baseUrl: "https://api.deepinfra.com/v1/openai", auth: "bearer", rejectsKey: [401, 403] },
  novita: { baseUrl: "https://api.novita.ai/v3/openai", auth: "bearer", rejectsKey: [401, 403] },
  hyperbolic: { baseUrl: "https://api.hyperbolic.xyz/v1", auth: "bearer", rejectsKey: [401, 403] },
  nebius: { baseUrl: "https://api.tokenfactory.nebius.com/v1", auth: "bearer", rejectsKey: [401, 403] },
  alibaba_intl: { baseUrl: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", auth: "bearer", rejectsKey: [401, 403] },
  alibaba_cn: { baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1", auth: "bearer", rejectsKey: [401, 403] },
  anthropic: { baseUrl: "https://api.anthropic.com/v1", auth: "x-api-key", rejectsKey: [401] },
  gemini: { baseUrl: "https://generativelanguage.googleapis.com/v1beta", auth: "query-key", rejectsKey: [400, 401, 403] },
};

// Cloudflare's gateway URL is templated per user ({account},{gateway}); it is not
// in SPECS and must be supplied slug-validated at enable time.
export const SUPPORTED_PROVIDERS = Object.keys(SPECS);

function authHeader(auth: string, key: string): Record<string, string> {
  if (auth === "bearer") return { Authorization: `Bearer ${key}` };
  if (auth === "x-api-key") return { "x-api-key": key };
  if (auth === "x-goog-api-key") return { "x-goog-api-key": key };
  if (auth === "query-key") return {}; // key is appended to the URL as a query param
  throw new HttpError(500, "unsupported_auth", `auth style ${auth} is not implemented`);
}

function modelsUrl(spec: ProviderSpec, key: string): string {
  const u = new URL(spec.baseUrl);
  u.pathname = u.pathname.replace(/\/+$/, "") + "/models";
  if (spec.auth === "query-key") u.searchParams.set("key", key);
  return u.toString();
}

function chatUrl(spec: ProviderSpec): string {
  const u = new URL(spec.baseUrl);
  u.pathname = u.pathname.replace(/\/+$/, "") + "/chat/completions";
  return u.toString();
}

/** Returns the HTTP status code, or null on network failure. */
async function fetchStatus(
  url: string,
  headers: Record<string, string>,
  body: string | undefined,
  method: "GET" | "POST",
  fetchImpl: typeof fetch,
): Promise<number | null> {
  try {
    const res = await fetchImpl(url, {
      method,
      headers,
      ...(body === undefined ? {} : { body }),
      signal: AbortSignal.timeout(10_000),
    });
    return res.status;
  } catch {
    return null;
  }
}

export async function probeProvider(
  provider: string,
  key: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{ modelList: boolean; badKey: boolean; completion: boolean }> {
  const spec = SPECS[provider];
  if (!spec) throw new HttpError(400, "unknown_provider", `"provider" must be one of ${SUPPORTED_PROVIDERS.join(", ")}`);

  const listStatus = await fetchStatus(modelsUrl(spec, key), authHeader(spec.auth, key), undefined, "GET", fetchImpl);
  const badKeyStatus = await fetchStatus(
    modelsUrl(spec, key),
    authHeader(spec.auth, "bad_key"),
    undefined,
    "GET",
    fetchImpl,
  );
  const completionStatus = await fetchStatus(
    chatUrl(spec),
    { ...authHeader(spec.auth, key), "Content-Type": "application/json" },
    JSON.stringify({ model: "probe", messages: [{ role: "user", content: "hi" }], max_tokens: 5 }),
    "POST",
    fetchImpl,
  );

  return {
    modelList: listStatus === 200,
    badKey: badKeyStatus !== null && spec.rejectsKey.includes(badKeyStatus),
    completion: completionStatus === 200,
  };
}
