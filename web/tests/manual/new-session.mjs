import crypto from "node:crypto";
import pg from "pg";

const email = process.argv[2];
if (!email) throw new Error("usage: node new-session.mjs <email>");

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
const token = crypto.randomBytes(32).toString("base64url");
const id = crypto.createHash("sha256").update(token).digest("hex");

const { rowCount } = await pool.query(
  `insert into sessions (id, user_id, last_seen_at, expires_at, ip, user_agent)
   select $1, id, now(), now() + interval '1 hour', '127.0.0.1', 'curl/8.14.1 (account-delete)'
   from users where email = $2`,
  [id, email],
);
if (rowCount !== 1) throw new Error(`no user with email ${email}`);

process.stdout.write(token);
await pool.end();
