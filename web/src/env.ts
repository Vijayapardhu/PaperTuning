// Every value the service needs is read and validated exactly once, here.
// A missing or malformed value throws at boot with the full list of problems;
// there are no defaults that silently change behaviour.
const problems: string[] = [];

function str(name: string): string {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === "") {
    problems.push(`${name} is missing`);
    return "";
  }
  return raw;
}

function int(name: string, min: number): number {
  const raw = str(name);
  if (raw === "") return 0;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < min) {
    problems.push(`${name} must be an integer >= ${min}, got ${JSON.stringify(raw)}`);
    return 0;
  }
  return n;
}

function base64Key(name: string): Buffer {
  const raw = str(name);
  if (raw === "") return Buffer.alloc(32);
  const key = Buffer.from(raw, "base64");
  if (key.length !== 32) {
    problems.push(`${name} must be 32 bytes encoded as base64 (got ${key.length} bytes)`);
  }
  return key;
}

/** Optional values are read here too, so nothing outside this file touches process.env. */
function optionalStr(name: string): string {
  const raw = process.env[name];
  return raw === undefined ? "" : raw.trim();
}

export const env = {
  databaseUrl: str("DATABASE_URL"),
  authSecret: str("AUTH_SECRET"),
  appUrl: str("APP_URL"),
  googleId: str("AUTH_GOOGLE_ID"),
  googleSecret: str("AUTH_GOOGLE_SECRET"),
  githubId: str("AUTH_GITHUB_ID"),
  githubSecret: str("AUTH_GITHUB_SECRET"),
  emailServer: str("EMAIL_SERVER"),
  emailFrom: str("EMAIL_FROM"),
  sessionIdleMinutes: int("SESSION_IDLE_MINUTES", 1),
  sessionAbsoluteHours: int("SESSION_ABSOLUTE_HOURS", 1),
  sseSessionCheckMs: int("SSE_SESSION_CHECK_MS", 250),
  byokKey: base64Key("BYOK_ENCRYPTION_KEY"),
  emailPepper: base64Key("EMAIL_PEPPER"),
  razorpayKeyId: optionalStr("RAZORPAY_KEY_ID"),
  razorpayKeySecret: optionalStr("RAZORPAY_KEY_SECRET"),
  razorpayWebhookSecret: optionalStr("RAZORPAY_WEBHOOK_SECRET"),
};

if (problems.length > 0) {
  throw new Error(`Invalid environment:\n  - ${problems.join("\n  - ")}`);
}

export const sessionPolicy = {
  idleMs: env.sessionIdleMinutes * 60_000,
  absoluteMs: env.sessionAbsoluteHours * 3_600_000,
};
