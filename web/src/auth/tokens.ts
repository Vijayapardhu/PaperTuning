import { createHash, randomBytes } from "node:crypto";

const TOKEN_BYTES = 32;

// The cookie value. Never persisted.
export function newSessionToken(): string {
  return randomBytes(TOKEN_BYTES).toString("base64url");
}

// The primary key in `sessions`. A database dump yields hashes, not live tokens.
export function hashSessionToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}
