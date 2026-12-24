import pg from "pg";

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
const { rows } = await pool.query(
  `select left(s.id, 10) as id, s.created_at, s.revoked_at, s.ip, s.user_agent
   from sessions s join users u on u.id = s.user_id
   where u.email = 'magic@example.com'
   order by s.created_at`,
);
console.table(rows);
await pool.end();
