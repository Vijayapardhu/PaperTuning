import { cookies } from "next/headers";
import { resolveContext } from "../../../../auth/context";

type GateResult = {
  name: string;
  ok: boolean;
  issueCount: number;
};

type RunOutputs = {
  gates_summary?: {
    ok: boolean;
    gates: Record<string, boolean>;
    issue_counts: Record<string, number>;
    artifact: Record<string, unknown>;
    tex: string;
  };
  [key: string]: unknown;
};

type SimilarityResult = {
  paperId: string;
  paperTitle: string;
  similarity: number;
  flaggedPassages: Array<{ passage: string; paperPassage: string; score: number }>;
};

type RunData = {
  id: string;
  status: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  failureClass: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  scrubbedAt: string | null;
  similarity: {
    similarity: number;
    flaggedPassages: Array<{ passage: string; paperPassage: string; score: number }>;
    checkedAt: string;
  } | null;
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

function statusBadge(status: string): React.ReactNode {
  const colors: Record<string, string> = {
    pass: "var(--success)",
    fail: "var(--danger)",
    warning: "var(--warning)",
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

const GATE_LABELS: Record<string, string> = {
  boilerplate: "Boilerplate",
  references: "References",
  pdf_audit: "PDF audit",
  plagiarism: "Plagiarism",
  number_consistency: "Number consistency",
  number_provenance: "Number provenance",
  fact_check: "Fact check",
  completeness: "Completeness",
};

export default async function RunReportPage({
  searchParams,
}: {
  searchParams: { id?: string };
}) {
  const runId = searchParams.id;

  const ctx = await getUserContext();
  if (!ctx) {
    return (
      <div className="page">
        <h1>Quality Report</h1>
        <p>
          Please <a href="/signin">sign in</a> to view quality reports.
        </p>
      </div>
    );
  }

  const cookieStore = await cookies();
  const token = cookieStore.get("po_session")?.value;

  let actualRun: RunData | null = null;
  try {
    const res2 = await fetch(`http://localhost:3000/api/runs/${runId}`, {
      headers: { cookie: `po_session=${token ?? ""}` },
      cache: "no-store",
    });
    if (res2.status === 404) {
      return (
        <div className="page">
          <h1>Quality Report</h1>
          <p>Run not found.</p>
          <a href="/runs" className="btn btn-primary">
            Back to runs
          </a>
        </div>
      );
    }
    if (!res2.ok) {
      return (
        <div className="page">
          <h1>Quality Report</h1>
          <div className="error-msg">Failed to load quality report.</div>
          <a href="/runs" className="btn btn-primary">
            Back to runs
          </a>
        </div>
      );
    }
    const data = await res2.json();
    actualRun = data.run as RunData;
  } catch {
    return (
      <div className="page">
        <h1>Quality Report</h1>
        <div className="error-msg">Failed to load quality report.</div>
        <a href="/runs" className="btn btn-primary">
          Back to runs
        </a>
      </div>
    );
  }

  if (!actualRun) {
    return (
      <div className="page">
        <h1>Quality Report</h1>
        <div className="error-msg">Run not found or you don't have access.</div>
        <a href="/runs" className="btn btn-primary">
          Back to runs
        </a>
      </div>
    );
  }

  const outputs = actualRun.outputs as RunOutputs;
  const gatesSummary = outputs.gates_summary;
  const checks: GateResult[] = gatesSummary
    ? Object.entries(gatesSummary.gates as Record<string, boolean>).map(
        ([name, ok]) => ({
          name: GATE_LABELS[name] ?? name,
          ok: ok === true,
          issueCount:
            (gatesSummary.issue_counts as Record<string, number>)[name] ?? 0,
        }),
      )
    : [];

  const hasAnyFail = checks.some((c) => !c.ok);
  const allPassed = checks.length > 0 && !hasAnyFail;
  const isReviewable =
    actualRun.status === "succeeded" || actualRun.status === "needs_review";

  return (
    <div className="page">
      <nav style={{ marginBottom: 24 }}>
        <a href={`/runs/${runId}`} style={{ color: "var(--muted)", textDecoration: "none" }}>
          &larr; Back to run
        </a>
      </nav>

      <h1>Quality Report</h1>
      <p>
        Run <code>{actualRun.id.slice(0, 8)}…</code> — status{" "}
        {statusBadge(actualRun.status)}
      </p>

      {!isReviewable && (
        <div className="error-msg" style={{ marginBottom: 24 }}>
          Quality report is only available for completed runs. Current status:{" "}
          {actualRun.status}
        </div>
      )}

      {/* Overall result banner */}
      {checks.length > 0 && isReviewable && (
        <div
          className="card"
          style={{
            marginBottom: 24,
            border: `1px solid ${allPassed ? "var(--success)" : "var(--danger)"}`,
            background: allPassed
              ? "rgba(var(--success-rgb), 0.1)"
              : "rgba(var(--danger-rgb), 0.1)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 12, padding: 16 }}>
            <span
              style={{
                display: "inline-block",
                width: 10,
                height: 10,
                borderRadius: "50%",
                backgroundColor: allPassed ? "var(--success)" : "var(--danger)",
              }}
            />
            <span style={{ fontWeight: 600, fontSize: "1.1rem" }}>
              {allPassed ? "All quality gates passed" : "One or more gates failed"}
            </span>
            <span
              style={{ marginLeft: "auto", fontSize: "0.85rem", color: "var(--muted)" }}
            >
              {checks.filter((c) => c.ok).length}/{checks.length} passed
            </span>
          </div>
        </div>
      )}

      {/* Gate checks table */}
      {checks.length > 0 && isReviewable && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Quality Checks</h2>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "2px solid var(--border)" }}>
                <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                  Check
                </th>
                <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                  Status
                </th>
                <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                  Issues
                </th>
              </tr>
            </thead>
            <tbody>
              {checks.map((check) => (
                <tr key={check.name} style={{ borderBottom: "1px solid var(--border)" }}>
                  <td style={{ padding: "12px 8px", fontWeight: 500 }}>
                    {check.name}
                  </td>
                  <td style={{ padding: "12px 8px" }}>
                    {statusBadge(check.ok ? "pass" : "fail")}
                  </td>
                  <td style={{ padding: "12px 8px", fontWeight: 600, color: check.ok ? "var(--success)" : "var(--danger)" }}>
                    {check.issueCount}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Artifact info */}
      {gatesSummary?.artifact && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Artifacts</h2>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <tbody>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <td style={{ padding: "12px 8px", fontWeight: 500, width: 140 }}>
                  Tex source
                </td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                  {String((gatesSummary.artifact as Record<string, unknown>)?.tex_path ?? "—")}
                </td>
              </tr>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <td style={{ padding: "12px 8px", fontWeight: 500 }}>Tex SHA256</td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem", fontFamily: "monospace", color: "var(--muted)" }}>
                  {String((gatesSummary.artifact as Record<string, unknown>)?.tex_sha256 ?? "—")}
                </td>
              </tr>
              <tr>
                <td style={{ padding: "12px 8px", fontWeight: 500 }}>PDF SHA256</td>
                <td style={{ padding: "12px 8px", fontSize: "0.85rem", fontFamily: "monospace", color: "var(--muted)" }}>
                  {String((gatesSummary.artifact as Record<string, unknown>)?.pdf_sha256 ?? "—")}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}

      {checks.length === 0 && isReviewable && (
        <div className="empty-state">
          <h2>No quality report available</h2>
          <p>
            This run doesn't have gate results yet. Quality reports are generated
            automatically when the run completes.
          </p>
        </div>
      )}

      {actualRun.similarity && (
        <div className="card" style={{ marginBottom: 24 }}>
          <h2>Similarity Check</h2>
          <p>
            This run's content was compared against{" "}
            {actualRun.similarity.similarity}% similarity against the paper corpus.
          </p>
          {actualRun.similarity.flaggedPassages.length > 0 && (
            <>
              <p style={{ marginBottom: 12 }}>Potentially matching passages:</p>
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ textAlign: "left", borderBottom: "2px solid var(--border)" }}>
                    <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                      Run Passage
                    </th>
                    <th style={{ padding: "12px 8px", fontSize: "0.85rem", color: "var(--muted)" }}>
                      Score
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {actualRun.similarity.flaggedPassages.map((fp, i) => (
                    <tr key={i} style={{ borderBottom: "1px solid var(--border)" }}>
                      <td style={{ padding: "12px 8px", fontSize: "0.85rem" }}>
                        {fp.passage}
                      </td>
                      <td style={{ padding: "12px 8px" }}>{fp.score}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {actualRun.similarity.flaggedPassages.length === 0 && (
            <p style={{ color: "var(--success)", fontSize: "0.9rem" }}>
              No significant similarity matches found.
            </p>
          )}
        </div>
      )}

      {hasAnyFail && isReviewable && (
        <div className="error-msg" style={{ marginTop: 24 }}>
          Some quality checks failed. Review the report above before submitting
          your paper.
        </div>
      )}
    </div>
  );
}
