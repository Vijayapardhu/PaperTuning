import { sessionPolicy } from "../env";

export const SESSION_COOKIE = "po_session";

export const sessionCookieOptions = {
  httpOnly: true,
  // Secure is unconditional: the product is HTTPS-only, localhost is treated as
  // a secure context by browsers, and curl does not care.
  secure: true,
  sameSite: "lax" as const,
  path: "/",
  maxAge: Math.floor(sessionPolicy.absoluteMs / 1000),
};
