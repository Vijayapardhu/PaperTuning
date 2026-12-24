import { cookies } from "next/headers";
import { resolveContext } from "../../auth/context";

type Run = {
  id: string;
  status: string;
  topic: string;
  templateId: string;
  provider: string;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  failureClass: string | null;
  scrubbedAt: string | null;
};

async function getUserContext() {
  const cookieStore = await cookies();
  const token = cookieStore.get("po_session")?.value;
  if (!token) return null;
  try {
    const request = new Request("http://localhost:3000/", {
      headers: { cookie: `po_session=${token}` },
    });
    return await resolveContext(request);
  } catch {
    return null;
  }
}

async function fetchRuns(
  userId: string,
  page: number,
  pageSize: number,
  status?: string,
): Promise<{ runs: Run[]; page: number; pageSize: number; total: number }> {
  const url = new URL("http://localhost:3000/api/runs");
  url.searchParams.set("page", String(page));
  url.searchParams.set("page_size", String(pageSize));
  if (status) url.searchParams.set("status", status);

  const cookieStore = await cookies();
  const token = cookieStore.get("po_session")?.value;
  const res = await fetch(url, {
    headers: { cookie: `po_session=${token ?? ""}` },
    cache: "no-store",
  });
  if (!res.ok) throw new Error("Failed to load runs");
  return res.json();
}

function statusBadge(status: string): React.ReactNode {
  const colors: Record<string, string> = {
    queued: "var(--text-subtle)",
    running: "var(--accent)",
    succeeded: "var(--success)",
    failed: "var(--danger)",
  };
  return (
    <span
      style={{
        display: "inline-block",
        padding: "2px 8px",
        borderRadius: 12,
        fontSize: "0.75rem",
        fontWeight: 600,
        color: "white",
        backgroundColor: colors[status] || "var(--text-subtle)",
      }}
    >
      {status}
    </span>
  );
}

export default async function RunsPage({
  searchParams,
}: {
  searchParams: { page?: string; status?: string; page_size?: string };
}) {
  const page = Math.max(1, parseInt(searchParams.page ?? "1", 10));
  const pageSize = Math.min(50, Math.max(1, parseInt(searchParams.page_size ?? "20", 10)));
  const statusFilter = searchParams.status ?? "";

  const ctx = await getUserContext();
  if (!ctx) {
    return (
      <div className="page">
        <h1>Runs</h1>
        <p>
          Please <a href="/signin">sign in</a> to view your runs.
        </p>
      </div>
    );
  }

  let data: { runs: Run[]; page: number; pageSize: number; total: number };
  try {
    data = await fetchRuns(ctx.userId, page, pageSize, statusFilter || undefined);
  } catch {
    return (
      <div className="page">
        <h1>Runs</h1>
        <div className="error-msg">Failed to load runs. Please try again later.</div>
      </div>
    );
  }

  const totalPages = Math.ceil(data.total / pageSize);

  return (
    <div className="page">
      <h1>Runs</h1>

      <form
        action="/runs"
        method="get"
        style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 16 }}
      >
        <span style={{ fontWeight: 600, color: "var(--muted)" }}>
          {data.total} run{data.total !== 1 ? "s" : ""}
        </span>
        <select
          name="status"
          defaultValue={statusFilter}
          className="border border-border rounded px-3 py-2"
        >
          <option value="">All statuses</option>
          <option value="queued">Queued</option>
          <option value="running">Running</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
        </select>
        <input type="hidden" name="page" value="1" />
        <button type="submit" className="btn btn-primary">
          Filter
        </button>
        <a href="/runs/new" className="btn btn-primary" style={{ marginLeft: "auto" }}>
          New Run
        </a>
      </form>

      {data.runs.length === 0 ? (
        <div className="empty-state">
          <h2>No runs yet</h2>
          <p>
            Start your first run to generate a paper.{" "}
            <a href="/runs/new">Create a run &rarr;</a>
          </p>
        </div>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse", marginBottom: 24 }}>
          <thead>
            <tr style={{ textAlign: "left", borderBottom: "2px solid var(--border)" }}>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Run ID
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Topic
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Status
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Template
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Provider
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Created
              </th>
              <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                Actions
              </th>
            </tr>
          </thead>
          <tbody>
            {data.runs.map((run) => (
              <tr key={run.id} style={{ borderBottom: "1px solid var(--border)" }}>
                <td style={{ padding: "12px 8px", fontFamily: "monospace", fontSize: "0.85rem" }}>
                  {run.id.slice(0, 8)}…
                </td>
                <td style={{ padding: "12px 8px" }}>{run.topic}</td>
                <td style={{ padding: "12px 8px" }}>{statusBadge(run.status)}</td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem" }}>{run.templateId}</td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem" }}>{run.provider}</td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                  {new Date(run.createdAt).toLocaleString()}
                </td>
                <td style={{ padding: "12px 8px" }}>
                  <a
                    href={`/runs/${run.id}`}
                    className="btn btn-outline"
                    style={{ padding: "6px 12px", fontSize: "0.85rem" }}
                  >
                    View
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {totalPages > 1 && (
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 24 }}>
          {page > 1 && (
            <a
              href={`/runs?page=${page - 1}${statusFilter ? `&status=${statusFilter}` : ""}`}
              className="btn btn-outline"
            >
              Prev
            </a>
          )}
          <span style={{ fontSize: "0.875rem", color: "var(--muted)" }}>
            Page {page} of {totalPages}
          </span>
          {page < totalPages && (
            <a
              href={`/runs?page=${page + 1}${statusFilter ? `&status=${statusFilter}` : ""}`}
              className="btn btn-outline"
            >
              Next
            </a>
          )}
        </div>
      )}
    </div>
  );
}
