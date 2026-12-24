import crypto from "node:crypto";
import pg from "pg";

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
const client = await pool.connect();

const hash = (token) => crypto.createHash("sha256").update(token).digest("hex");

try {
  await client.query("begin");
  await client.query("delete from users where email = $1", ["e2e@example.com"]);
  const { rows: [user] } = await client.query(
    "insert into users (email, name) values ($1, $2) returning id",
    ["e2e@example.com", "E2E User"],
  );

  const tokenA = crypto.randomBytes(32).toString("base64url");
  const tokenB = crypto.randomBytes(32).toString("base64url");
  for (const token of [tokenA, tokenB]) {
    await client.query(
      `insert into sessions (id, user_id, last_seen_at, expires_at, ip, user_agent)
       values ($1, $2, now(), now() + interval '24 hours', '127.0.0.1', $3)`,
      [hash(token), user.id, "curl/8.14.1 (scenario)"],
    );
  }

  const {
    rows: [run],
  } = await client.query(
    "insert into runs (user_id, status) values ($1, 'queued') returning id",
    [user.id],
  );

  await client.query("commit");
  console.log(JSON.stringify({ userId: user.id, runId: run.id, sessionA: tokenA, sessionB: tokenB, sessionAId: hash(tokenA), sessionBId: hash(tokenB) }, null, 2));
} catch (error) {
  await client.query("rollback");
  throw error;
} finally {
  client.release();
  await pool.end();
}
