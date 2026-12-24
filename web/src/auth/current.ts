import { headers } from "next/headers";

/**
 * Client metadata for a session row, used only at creation/sign-in. Request
 * identity and authorisation go through `resolveContext`.
 */
export async function getClientInfo(): Promise<{
  ip: string | null;
  userAgent: string | null;
}> {
  const store = await headers();
  const forwarded = store.get("x-forwarded-for");
  const realIp = store.get("x-real-ip");
  const candidate = forwarded ? (forwarded.split(",")[0] ?? "").trim() : realIp;
  return {
    ip: candidate === undefined || candidate === "" ? null : candidate,
    userAgent: store.get("user-agent"),
  };
}
