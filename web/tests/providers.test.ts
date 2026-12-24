import { describe, expect, it, vi } from "vitest";
import { probeProvider } from "../src/lib/providers";

describe("probeProvider", () => {
  it("reports modelList=true, badKey=false, completion=true when all pass", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 })) as unknown as typeof fetch;
    const result = await probeProvider("openai", "sk-test", fetchImpl);
    expect(result).toEqual({ modelList: true, badKey: false, completion: true });
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });

  it("reports badKey=true when the provider rejects a bad key with 401", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 401 })) as unknown as typeof fetch;
    const result = await probeProvider("openai", "sk-bad", fetchImpl);
    expect(result).toEqual({ modelList: false, badKey: true, completion: false });
  });

  it("reports modelList=false on a 500 (provider down, not a bad key)", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 500 })) as unknown as typeof fetch;
    const result = await probeProvider("openai", "sk-test", fetchImpl);
    expect(result.modelList).toBe(false);
    expect(result.badKey).toBe(false);
  });

  it("throws unknown_provider for a provider not in the catalog", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 })) as unknown as typeof fetch;
    await expect(probeProvider("not_a_provider", "key", fetchImpl)).rejects.toMatchObject({
      status: 400,
      code: "unknown_provider",
    });
  });

  it("uses the query-key auth style for gemini", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 })) as unknown as typeof fetch;
    await probeProvider("gemini", "AIza-test-key", fetchImpl);
    const firstUrl = ((fetchImpl as any).mock.calls[0][0]) as string;
    expect(firstUrl).toContain("key=AIza-test-key");
    expect(firstUrl).not.toContain("Authorization");
  });

  it("uses x-api-key header for anthropic", async () => {
    const fetchImpl = vi.fn(async () => new Response("{}", { status: 200 })) as unknown as typeof fetch;
    await probeProvider("anthropic", "sk-ant-test", fetchImpl);
    const headers = ((fetchImpl as any).mock.calls[0][1]?.headers) as Record<string, string>;
    expect(headers["x-api-key"]).toBe("sk-ant-test");
    expect(headers["Authorization"]).toBeUndefined();
  });
});
