import pg from "pg";

const [mode, id, token] = process.argv.slice(2);
if (!mode || !id || !token) {
  throw new Error("usage: node sse-scenario.mjs <status|revoke> <runId> <sessionToken>");
}

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
const started = Date.now();
const stamp = () => `+${String(Date.now() - started).padStart(4, " ")}ms`;

const controller = new AbortController();
const response = await fetch(`http://localhost:3000/api/runs/${id}/events`, {
  headers: { cookie: `po_session=${token}` },
  signal: controller.signal,
});
console.log(`${stamp()} HTTP ${response.status} ${response.headers.get("content-type")}`);
if (mode === "revoke" && response.status !== 200) {
  throw new Error("stream did not open");
}

if (response.status === 200) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let fired = false;
  const deadline = setTimeout(() => {
    console.log(`${stamp()} client aborted after 8s`);
    controller.abort();
  }, 8_000);

  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) {
        console.log(`${stamp()} stream closed by server`);
        break;
      }
      for (const line of decoder.decode(value).split("\n")) {
        if (line.length > 0) console.log(`${stamp()} ${line}`);
      }
      if (!fired) {
        fired = true;
        if (mode === "status") {
          await pool.query("update runs set status = 'merged' where id = $1", [id]);
        } else {
          await pool.query(
            "update sessions set revoked_at = now() where id = encode(sha256($1::bytea), 'hex')",
            [Buffer.from(token, "utf8")],
          );
        }
      }
    }
  } catch (error) {
    if (error?.name !== "AbortError") throw error;
  } finally {
    clearTimeout(deadline);
  }
}

await pool.end();
