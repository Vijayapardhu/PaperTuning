import pg from "pg";

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
const email = "e2e@example.com";

for (const query of [
  `select email, name, status, email_verified_at from users where email = $1`,
  `select count(*)::int as sessions_alive from sessions join users on users.id = sessions.user_id where users.email = $1 and sessions.revoked_at is null`,
  `select count(*)::int as byok_keys from byok_keys join users on users.id = byok_keys.user_id where users.email = $1`,
  `select count(*)::int as runs_kept from runs join users on users.id = runs.user_id where users.email = $1`,
  `select count(*)::int as artifacts_kept from artifacts join users on users.id = artifacts.user_id where users.email = $1`,
]) {
  const { rows } = await pool.query(query, [email]);
  console.log(JSON.stringify(rows[0]));
}

await pool.end();
