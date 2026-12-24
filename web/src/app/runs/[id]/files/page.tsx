import { cookies } from "next/headers";
import { resolveContext } from "../../../../auth/context";

type Artifact = {
  id: string;
  kind: string;
  storagePath: string;
  sizeBytes: number;
  sha256: string | null;
  createdAt: string;
  downloadUrl: string;
};

type GateResult = {
  gate: string;
  ok: boolean;
  issues: Array<{ type: string; detail: string }>;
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

const ICON_BY_KIND: Record<string, string> = {
  pdf: "📄",
  tex: "📝",
  docx: "📘",
  bib: "📚",
  report: "📊",
  figure: "🖼️",
};

const LABEL_BY_KIND: Record<string, string> = {
  pdf: "PDF",
  tex: "LaTeX source",
  docx: "Word document",
  bib: "Bibliography",
  report: "Quality report",
  figure: "Figure",
};

export default async function RunFilesPage({
  searchParams,
}: {
  searchParams: { id?: string };
}) {
  const runId = searchParams.id;

  const ctx = await getUserContext();
  if (!ctx) {
    return (
      <div className="page">
        <h1>Run Files</h1>
        <p>
          Please <a href="/signin">sign in</a> to view run files.
        </p>
      </div>
    );
  }

  let run: {
    id: string;
    status: string;
    outputs: Record<string, unknown>;
  } | null = null;

  try {
    const cookieStore = await cookies();
    const token = cookieStore.get("po_session")?.value;
    const res = await fetch(`http://localhost:3000/api/runs/${runId}`, {
      headers: { cookie: `po_session=${token ?? ""}` },
      cache: "no-store",
    });
    if (res.status === 404) {
      return (
        <div className="page">
          <h1>Run Files</h1>
          <p>Run not found.</p>
          <a href="/runs" className="btn btn-primary">
            Back to runs
          </a>
        </div>
      );
    }
    if (!res.ok) {
      return (
        <div className="page">
          <h1>Run Files</h1>
          <div className="error-msg">Failed to load run.</div>
          <a href="/runs" className="btn btn-primary">
            Back to runs
          </a>
        </div>
      );
    }
    const data = await res.json();
    run = data.run;
  } catch {
    return (
      <div className="page">
        <h1>Run Files</h1>
        <div className="error-msg">Failed to load run files.</div>
        <a href="/runs" className="btn btn-primary">
          Back to runs
        </a>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="page">
        <h1>Run Files</h1>
        <div className="error-msg">Run not found or you don't have access.</div>
        <a href="/runs" className="btn btn-primary">
          Back to runs
        </a>
      </div>
    );
  }

  // Fetch artifacts from the API.
  let artifacts: Artifact[] = [];
  let artifactsError = "";
  try {
    const cookieStore = await cookies();
    const token = cookieStore.get("po_session")?.value;
    const res = await fetch(
      `http://localhost:3000/api/runs/${runId}/artifacts`,
      {
        headers: { cookie: `po_session=${token ?? ""}` },
        cache: "no-store",
      },
    );
    if (res.ok) {
      const data = await res.json();
      artifacts = data.artifacts || [];
    } else {
      artifactsError = "Failed to load artifact list.";
    }
  } catch {
    artifactsError = "Failed to load artifact list.";
  }

  const outputs = run.outputs as Record<string, unknown>;
  const isTerminal =
    run.status === "succeeded" || run.status === "failed" || run.status === "needs_review";

  // Group artifacts by kind.
  const byKind: Record<string, Artifact[]> = {};
  for (const a of artifacts) {
    const existing = byKind[a.kind];
    if (existing) {
      existing.push(a);
    } else {
      byKind[a.kind] = [a];
    }
  }

  // Extract gate results from outputs if available.
  const gateResults: GateResult[] = [];
  const gatesSummary = outputs.gates_summary as Record<string, unknown> | undefined;
  if (gatesSummary) {
    const gates = gatesSummary.gates as Record<string, unknown> | undefined;
    if (gates) {
      for (const [name, value] of Object.entries(gates)) {
        gateResults.push({
          gate: name,
          ok: value === true,
          issues: [],
        });
      }
    }
  }

  return (
    <div className="page">
      <nav style={{ marginBottom: 24 }}>
        <a href={`/runs/${runId}`} style={{ color: "var(--muted)", textDecoration: "none" }}>
          &larr; Back to run
        </a>
      </nav>

      <h1>Run Files</h1>
      <p>
        Run <code>{run.id.slice(0, 8)}…</code> — status{" "}
        <span
          style={{
            display: "inline-block",
            padding: "2px 8px",
            borderRadius: 12,
            fontSize: "0.75rem",
            fontWeight: 600,
            color: "white",
            backgroundColor:
              run.status === "succeeded"
                ? "var(--success)"
                : run.status === "failed"
                  ? "var(--danger)"
                  : "var(--text-subtle)",
          }}
        >
          {run.status}
        </span>
      </p>

      {run.status !== "succeeded" && run.status !== "needs_review" && (
        <div className="error-msg" style={{ marginBottom: 24 }}>
          Files are only available for completed runs. Current status: {run.status}
        </div>
      )}

      {/* Gate results summary */}
      {gateResults.length > 0 && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Quality Gates</h2>
          <ul style={{ paddingLeft: 24, listStyle: "none" }}>
            {gateResults.map((g) => (
              <li
                key={g.gate}
                style={{
                  marginBottom: 8,
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                }}
              >
                <span
                  style={{
                    display: "inline-block",
                    width: 10,
                    height: 10,
                    borderRadius: "50%",
                    backgroundColor: g.ok ? "var(--success)" : "var(--danger)",
                  }}
                />
                <span style={{ fontWeight: 500 }}>{g.gate}</span>
                <span
                  style={{
                    fontSize: "0.85rem",
                    color: g.ok ? "var(--success)" : "var(--danger)",
                    fontWeight: 600,
                  }}
                >
                  {g.ok ? "passed" : "failed"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Artifact downloads */}
      {artifacts.length > 0 && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Downloads</h2>
          <ul style={{ paddingLeft: 24, listStyle: "none" }}>
            {Object.entries(byKind).map(([kind, items]) => (
              <li key={kind} style={{ marginBottom: 16 }}>
                <h3 style={{ margin: "0 0 8px 0", fontSize: "0.9rem", color: "var(--muted)" }}>
                  {LABEL_BY_KIND[kind] || kind}
                </h3>
                {items.map((a) => (
                  <div
                    key={a.id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      marginBottom: 6,
                      padding: "6px 12px",
                      background: "var(--muted-bg)",
                      borderRadius: "6px",
                    }}
                  >
                    <span style={{ fontSize: "1.125rem" }}>
                      {ICON_BY_KIND[kind] || "📎"}
                    </span>
                    <span style={{ fontSize: "0.9rem", flex: 1 }}>
                      {a.storagePath.split("/").pop() ?? a.storagePath}
                    </span>
                    <span style={{ fontSize: "0.75rem", color: "var(--text-subtle)" }}>
                      {(a.sizeBytes / 1024).toFixed(1)} KB
                    </span>
                    <a
                      href={a.downloadUrl}
                      className="btn btn-primary"
                      style={{ padding: "4px 12px", fontSize: "0.85rem" }}
                      download
                    >
                      Download
                    </a>
                  </div>
                ))}
              </li>
            ))}
          </ul>
          {artifactsError && (
            <p style={{ color: "var(--danger)", fontSize: "0.85rem", marginTop: 8 }}>
              {artifactsError}
            </p>
          )}
        </div>
      )}

      {artifacts.length === 0 && isTerminal && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Downloads</h2>
          <p style={{ color: "var(--text-subtle)" }}>No artifacts registered for this run.</p>
        </div>
      )}

      {/* Raw outputs (collapsible-ish) */}
      <div className="card" style={{ marginTop: 24 }}>
        <h2>Raw Outputs</h2>
        <pre style={{ fontSize: "0.8rem", overflowX: "auto", background: "var(--muted-bg)", padding: "16px", borderRadius: "8px" }}>
          {JSON.stringify(outputs, null, 2)}
        </pre>
      </div>
    </div>
  );
}
