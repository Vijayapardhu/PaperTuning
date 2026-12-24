import type { Provider } from "next-auth/providers";
import NextAuth from "next-auth";
import GitHub from "next-auth/providers/github";
import Google from "next-auth/providers/google";
import Nodemailer from "next-auth/providers/nodemailer";
import { cookies } from "next/headers";
import { env, sessionPolicy } from "../env";
import { getDb } from "../db/client";
import { orchestraAdapter } from "./adapter";
import { SESSION_COOKIE, sessionCookieOptions } from "./cookies";
import { assertLinkingAllowed, providerAssertsVerifiedEmail } from "./linking";
import { revokeSessionByToken } from "./session-core";

export const { handlers, auth, signIn, signOut } = NextAuth({
  adapter: orchestraAdapter(),
  secret: env.authSecret,
  trustHost: true,
  session: {
    strategy: "database",
    maxAge: Math.floor(sessionPolicy.absoluteMs / 1000),
  },
  cookies: {
    sessionToken: { name: SESSION_COOKIE, options: sessionCookieOptions },
  },
  providers: [
    Google({
      clientId: env.googleId,
      clientSecret: env.googleSecret,
      allowDangerousEmailAccountLinking: true,
    }),
    GitHub({
      clientId: env.githubId,
      clientSecret: env.githubSecret,
      allowDangerousEmailAccountLinking: true,
    }),
    // Auth.js declares Nodemailer's `server` as required while its generic
    // Provider type accepts `undefined`; the cast papers over that upstream
    // mismatch. The env layer guarantees EMAIL_SERVER is a non-empty string.
    Nodemailer({ server: env.emailServer, from: env.emailFrom }) as Provider,
  ],
  callbacks: {
    async signIn({ user, account, profile }) {
      if (!account) throw new Error("signIn callback invoked without an account");

      const db = getDb();

      // Every login rotates: whatever cookie was presented dies here.
      const presented = (await cookies()).get(SESSION_COOKIE)?.value;
      if (presented) await revokeSessionByToken(db, presented);

      await assertLinkingAllowed(db, {
        provider: account.provider,
        providerAccountId: account.providerAccountId,
        email: user.email,
        providerAssertedVerifiedEmail: providerAssertsVerifiedEmail(account.provider, profile),
      });
      return true;
    },
  },
});
