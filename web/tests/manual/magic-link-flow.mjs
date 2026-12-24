// End-to-end magic-link login against the running dev server.
// Captures the email with a throwaway SMTP server on 127.0.0.1:1025.
import net from "node:net";
import pg from "pg";

const BASE = "http://localhost:3000";
const EMAIL = "magic@example.com";

function startSmtpCapture() {
  const received = [];
  const waiting = [];
  const nextMessage = () =>
    new Promise((resolve) => {
      const queued = received.shift();
      if (queued) resolve(queued);
      else waiting.push(resolve);
    });

  const deliver = (message) => {
    const resolver = waiting.shift();
    if (resolver) resolver(message);
    else received.push(message);
  };

  const server = net.createServer((socket) => {
    socket.setEncoding("utf8");
    socket.write("220 paper-orchestra-test ESMTP\r\n");
    let buffer = "";
    let inData = false;
    let message = "";

    socket.on("data", (chunk) => {
      buffer += chunk;
      for (;;) {
        const idx = buffer.indexOf("\r\n");
        if (idx === -1) break;
        const line = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);

        if (inData) {
          if (line === ".") {
            inData = false;
            deliver(message);
            socket.write("250 OK queued\r\n");
          } else {
            message += `${line}\n`;
          }
          continue;
        }

        const verb = line.slice(0, 4).toUpperCase();
        if (verb === "EHLO") socket.write("250-paper-orchestra-test\r\n250 8BITMIME\r\n");
        else if (verb === "HELO") socket.write("250 paper-orchestra-test\r\n");
        else if (verb === "DATA") {
          inData = true;
          message = "";
          socket.write("354 go ahead\r\n");
        } else if (verb === "QUIT") {
          socket.write("221 bye\r\n");
          socket.end();
        } else socket.write("250 OK\r\n");
      }
    });
  });

  return new Promise((resolve) => {
    server.listen(1025, "127.0.0.1", () => resolve({ server, received, nextMessage }));
  });
}

const cookiesOf = (response) =>
  (response.headers.getSetCookie?.() ?? []).map((c) => c.split(";")[0]).join("; ");

async function login(smtp, presentedCookie) {
  const csrfResponse = await fetch(`${BASE}/api/auth/csrf`);
  const jar = cookiesOf(csrfResponse);
  const { csrfToken } = await csrfResponse.json();

  const email = smtp.nextMessage();
  const signin = await fetch(`${BASE}/api/auth/signin/nodemailer`, {
    method: "POST",
    redirect: "manual",
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      origin: "http://localhost:3000",
      cookie: presentedCookie ? `${jar}; po_session=${presentedCookie}` : jar,
    },
    body: new URLSearchParams({ email: EMAIL, csrfToken, callbackUrl: "/" }),
  });
  console.log(`  POST signin -> ${signin.status} ${signin.headers.get("location") ?? ""}`);

  const message = await Promise.race([
    email,
    new Promise((_, reject) => setTimeout(() => reject(new Error("no email captured")), 10_000)),
  ]);
  const unwrapped = message.replace(/=\n/g, "").replace(/=3D/gi, "=");
  const link = unwrapped.match(/http:\/\/localhost:3000\/api\/auth\/callback\/[^\s"'<>]+/)?.[0];
  if (!link) throw new Error("no callback link in email");

  const callback = await fetch(link, { redirect: "manual", headers: { cookie: jar } });
  const allSetCookie = callback.headers.getSetCookie?.() ?? [];
  const setCookie = allSetCookie.find((c) => c.startsWith("po_session="));
  if (!setCookie) throw new Error(`callback returned ${callback.status} without po_session`);
  console.log(`  GET callback -> ${callback.status} ${callback.headers.get("location") ?? ""}`);
  console.log(`  FULL Set-Cookie: ${JSON.stringify(allSetCookie)}`);
  return setCookie.split(";")[0].replace("po_session=", "");
}

async function sessionIds(cookie) {
  const response = await fetch(`${BASE}/api/sessions`, { headers: { cookie: `po_session=${cookie}` } });
  if (response.status !== 200) return { status: response.status, ids: [] };
  const body = await response.json();
  return { status: response.status, ids: body.sessions.map((s) => `${s.id.slice(0, 12)}… current=${s.current}`) };
}

const pool = new pg.Pool({ connectionString: "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev" });
await pool.query("delete from users where email = $1", [EMAIL]);

const smtp = await startSmtpCapture();

console.log("first login (new user)");
const first = await login(smtp, null);
console.log(`  /api/sessions: ${JSON.stringify(await sessionIds(first))}`);

console.log("second login while presenting the first cookie");
const second = await login(smtp, first);
console.log(`  old cookie: ${JSON.stringify(await sessionIds(first))}`);
console.log(`  new cookie: ${JSON.stringify(await sessionIds(second))}`);

const { rows } = await pool.query(
  `select count(*)::int as alive,
          bool_or(revoked_at is not null) as any_revoked
   from sessions join users on users.id = sessions.user_id
   where users.email = $1`,
  [EMAIL],
);
console.log(`db: ${JSON.stringify(rows[0])}`);

smtp.server.close();
await pool.end();

