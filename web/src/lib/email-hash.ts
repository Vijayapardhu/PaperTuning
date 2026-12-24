import crypto from "node:crypto";
import { env } from "../env";

/**
 * Irreversibly hashes an email address with the server-side pepper. Used as a
 * tombstone when an account is closed: the plaintext email is never retained,
 * and the hash prevents the same email from re-registering.
 */
export function emailTombstone(email: string): string {
  return crypto
    .createHash("sha256")
    .update(email.toLowerCase().trim() + env.emailPepper.toString("hex"), "utf8")
    .digest("hex");
}
