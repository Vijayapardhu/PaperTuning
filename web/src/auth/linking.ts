import { sql } from "drizzle-orm";
import type { NodePgDatabase } from "drizzle-orm/node-postgres";
import type { Profile } from "next-auth";
import type * as schema from "../db/schema";
import { accounts, users } from "../db/schema";

type Db = NodePgDatabase<typeof schema>;

/**
 * The single definition of "may this provider sign-in attach to an existing
 * identity". Everything else calls this; there is no second code path.
 *
 * Allowed:
 *  - the provider account is already linked (returning user, nothing to link);
 *  - no user owns this email (a signup, not a link);
 *  - the provider asserted that it verified control of the mailbox.
 *
 * Everything else throws. GitHub never asserts verification, so GitHub can
 * create an identity but cannot be linked onto somebody else's.
 */
export async function assertLinkingAllowed(
  db: Db,
  input: {
    provider: string;
    providerAccountId: string;
    email: string | null | undefined;
    providerAssertedVerifiedEmail: boolean;
  },
): Promise<void> {
  const [linked] = await db
    .select({ userId: accounts.userId })
    .from(accounts)
    .where(
      sql`${accounts.provider} = ${input.provider} and ${accounts.providerAccountId} = ${input.providerAccountId}`,
    )
    .limit(1);
  if (linked) return;

  if (!input.email) {
    throw new Error(`provider ${input.provider} returned no email address`);
  }

  const [owner] = await db
    .select({ id: users.id })
    .from(users)
    .where(sql`lower(${users.email}) = lower(${input.email})`)
    .limit(1);
  if (!owner) return;

  if (!input.providerAssertedVerifiedEmail) {
    throw new Error(
      `refusing to link a ${input.provider} account to ${owner.id}: the provider did not assert a verified email address`,
    );
  }
}

/**
 * Google (OIDC) reports `email_verified`. GitHub's profile carries no such
 * claim. The magic-link provider proves mailbox control by delivering the link.
 */
export function providerAssertsVerifiedEmail(
  provider: string,
  profile: Profile | undefined,
): boolean {
  if (provider === "nodemailer") return true;
  if (provider === "google") return profile?.["email_verified"] === true;
  return false;
}
