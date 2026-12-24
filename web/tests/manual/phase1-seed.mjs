// Phase 1 e2e seed: a user, a live session cookie, and a BYOK key encrypted
// with the worker's BYOK master key. The plaintext key is read from the repo
// .env and is never printed.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import pg from "pg";

const DATABASE_URL = process.env.DATABASE_URL ?? "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev";
const master = Buffer.from(process.env.BYOK_ENCRYPTION_KEY, "base64");
if (master.length !== 32) throw new Error("BYOK_ENCRYPTION_KEY must be 32 bytes base64");

function readNvidiaKey() {
  const envPath = path.resolve(process.cwd(), "..", ".env");
  const line = fs
    .readFileSync(envPath, "utf8")
    .split(/\r?\n/)
    .find((l) => l.startsWith("NVIDIA_API_KEY="));
  if (!line) throw new Error("NVIDIA_API_KEY not found in repo .env");
  return line.slice("NVIDIA_API_KEY=".length).trim();
}

function encryptSecret(plaintext) {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", master, iv);
  const ct = Buffer.concat([cipher.update(plaintext, "utf8"), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), ct]).toString("base64");
}

const pool = new pg.Pool({ connectionString: DATABASE_URL });
const client = await pool.connect();
try {
  const email = `phase1.${Date.now()}@example.com`;
  await client.query("begin");
  const {
    rows: [user],
  } = await client.query(
    "insert into users (email, name, email_verified_at) values ($1,$2,now()) returning id",
    [email, "Phase1 E2E"],
  );

  const token = crypto.randomBytes(32).toString("base64url");
  const sessionId = crypto.createHash("sha256").update(token).digest("hex");
  await client.query(
    `insert into sessions (id, user_id, last_seen_at, expires_at, ip, user_agent)
     values ($1,$2,now(),now()+interval '24 hours','127.0.0.1','phase1-e2e')`,
    [sessionId, user.id],
  );

  await client.query(
    `insert into providers (id, name, "baseUrl", auth, enabled, verified)
     values ('nvidia','NVIDIA','https://integrate.api.nvidia.com/v1','bearer',true,true)
     on conflict (id) do update set enabled=true, verified=true`,
  );

  const key = readNvidiaKey();
  await client.query(
    `insert into byok_keys (user_id, provider, cipher_text, last4)
     values ($1,'nvidia',$2,$3)`,
    [user.id, encryptSecret(key), key.slice(-4)],
  );

  await client.query("commit");
  console.log(JSON.stringify({ userId: user.id, email, token, tokenLen: token.length }));
} catch (e) {
  await client.query("rollback");
  throw e;
} finally {
  client.release();
  await pool.end();
}