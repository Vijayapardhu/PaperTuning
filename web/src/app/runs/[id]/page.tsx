"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { StatusPill } from "../../../components/StatusPill";
import { StatusIcon } from "../../../components/StatusIcon";
import { CreditMeter } from "../../../components/CreditMeter";
import { RunTimeline } from "../../../components/RunTimeline";
import { ActivityFeed } from "../../../components/ActivityFeed";
import { SummaryCards } from "../../../components/SummaryCards";
import { TechnicalLog } from "../../../components/TechnicalLog";

type Run = {
  id: string;
  status: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  failureClass: string | null;
  createdAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  scrubbedAt: string | null;
};

type Job = {
  id: string;
  status: string;
  attempts: number;
} | null;

type Steps = Record<
  string,
  { status: "pending" | "running" | "done" | "failed"; updatedAt: string | null }
>;

type Counts = {
  papersFound: number;
  sectionsWritten: number;
  checksPassed: number;
  checksTotal: number;
};

type Credits = {
  plan: string;
  monthlyRuns: number;
  used: number;
  remaining: number;
};

type RunDetail = {
  run: Run;
  job: Job;
  steps: Steps;
  counts: Counts;
  credits: Credits;
  similarity: {
    similarity: number;
    flaggedPassages: Array<{ passage: string; paperPassage: string; score: number }>;
    checkedAt: string | null;
  } | null;
};

type FeedEvent = {
  seq: number;
  step: string | null;
  level: string | null;
  kind: string;
  message: string;
  payload: Record<string, unknown>;
  createdAt: string | null;
  eventId?: number;
};

const HUMAN_STATUS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  needs_review: "Needs review",
};

const STEP_TITLE: Record<string, string> = {
  outline: "Outline",
  literature: "Literature review",
  section_writing: "Writing",
  content_refinement: "Refinement",
  compile: "Compile",
  plagiarism: "Plagiarism",
  fact_check: "Fact check",
  number_consistency: "Numbers",
  references: "References",
  boilerplate: "Boilerplate",
  pdf_audit: "PDF audit",
};

export default function RunDetailPage({
  searchParams,
}: {
  searchParams: { id?: string };
}) {
  const [data, setData] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<FeedEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);
  const [ariaLive, setAriaLive] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const mountedRef = useRef(false);

  const runId = searchParams.id;

  const loadRun = useCallback(async () => {
    if (!runId) return;
    try {
      const res = await fetch(`/api/runs/${runId}`, {
        headers: { origin: window.location.origin },
        cache: "no-store",
      });
      if (!res.ok) {
        if (res.status === 404) {
          setError("Run not found");
        } else {
          setError("Failed to load run");
        }
        return;
      }
      const data = (await res.json()) as RunDetail;
      if (mountedRef.current) setData(data);
    } catch {
      if (mountedRef.current) setError("Failed to load run");
    }
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    mountedRef.current = true;
    loadRun();

    const reconnectSSE = (delay = 0) => {
      setReconnecting(delay > 0);
      return new Promise<void>((resolve) => {
        setTimeout(() => {
          const es = new EventSource(`/api/runs/${runId}/events`, {
            withCredentials: true,
          });
          eventSourceRef.current = es;

          es.onopen = () => {
            setReconnecting(false);
            setConnected(true);
            resolve();
          };

          es.onmessage = (event) => {
            try {
              const data = JSON.parse(event.data);
              if (!mountedRef.current) return;

              // Status updates (server-sent "status" and "run_ended").
              if (data.status) {
                setData((d) =>
                  d ? { ...d, run: { ...d.run, status: data.status } } : d,
                );
              }
              if (data.run_ended) {
                setData((d) =>
                  d ? { ...d, run: { ...d.run, status: data.run_ended.status } } : d,
                );
                setConnected(false);
                es.close();
              }

              // Session revoked → stop streaming.
              if (data.session_revoked) {
                setError("Your session is no longer valid. Please sign in again.");
                setConnected(false);
                es.close();
                return;
              }

              // New events (one per step/gate).
              if (
                typeof data.eventId === "number" &&
                typeof data.message === "string"
              ) {
                const entry: FeedEvent = {
                  seq: data.eventId,
                  step: data.step ?? null,
                  level: data.level ?? null,
                  kind: String(data.type ?? "event"),
                  message: data.message,
                  payload: (data.payload as Record<string, unknown>) ?? {},
                  createdAt: data.createdAt ?? null,
                  eventId: data.eventId,
                };
                setEvents((prev) => {
                  if (prev.some((e) => e.seq === entry.seq)) return prev;
                  const next = [...prev, entry].sort((a, b) => b.seq - a.seq);
                  // aria-live announcement for new step-level events.
                  if (entry.step) {
                    setAriaLive(
                      `${entry.message} — ${new Date(
                        entry.createdAt ?? Date.now(),
                      ).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}`,
                    );
                    setTimeout(() => setAriaLive(null), 3000);
                  }
                  return next;
                });
              }
            } catch {
              // Ignore parse errors.
            }
          };

          es.onerror = () => {
            es.close();
            setConnected(false);
            if (mountedRef.current) setReconnecting(true);
            // EventSource will retry automatically; we don't close permanently.
          };
        }, delay);
      });
    };

    reconnectSSE();

    return () => {
      mountedRef.current = false;
      setReconnecting(false);
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
    };
  }, [runId, loadRun]);

  const run = data?.run;
  const job = data?.job;
  const steps = data?.steps ?? {};
  const counts = data?.counts ?? { papersFound: 0, sectionsWritten: 0, checksPassed: 0, checksTotal: 0 };
  const credits = data?.credits ?? { plan: "Free", monthlyRuns: 0, used: 0, remaining: 0 };

  if (error) {
    return (
      <div className="page" role="alert">
        <h1>Run Not Found</h1>
        <p>{error}</p>
        <a href="/runs" className="btn btn-primary">
          Back to runs
        </a>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="page" aria-label="Loading run">
        <h1>Run {runId}</h1>
        <div className="loading" aria-live="polite">
          <span className="spinner" /> Loading…
        </div>
      </div>
    );
  }

  const inputs = run.inputs as Record<string, unknown>;
  const outputs = run.outputs as Record<string, unknown>;
  const isTerminal =
    run.status === "succeeded" || run.status === "failed" || run.status === "needs_review";
  const started = run.startedAt ? new Date(run.startedAt).getTime() : null;
  const finished = run.finishedAt ? new Date(run.finishedAt).getTime() : null;
  const elapsedMs =
    started && finished ? finished - started : started ? Date.now() - started : 0;
  const elapsed = elapsedMs > 0 ? fmtElapsed(elapsedMs) : "—";

  const failure = (outputs.failure as Record<string, unknown> | undefined) ?? {};
  const creditRefunded = failure.credit_refunded === true;
  const failureCode = String(failure.code ?? "");
  const userMessage = String(failure.user_message ?? "");

  // What to do next on failure.
  const nextSteps =
    failureCode === "user_byok"
      ? "Fix your API key in account settings, then resume."
      : failureCode === "user_input"
        ? "Fix your inputs, then resume."
        : failureCode === "run_stalled" || failureCode === "run_timeout" || failureCode === "pipeline_failed"
          ? "The platform had an issue. Your credit was refunded—resume to retry."
          : "Resume to retry from the last checkpoint.";

  const canResume = run.status === "failed" || run.status === "needs_review";

  const handleResume = async () => {
    if (!runId) return;
    setRetrying(true);
    setRetryError(null);
    try {
      const res = await fetch(`/api/runs/${runId}/resume`, {
        method: "POST",
        headers: { origin: window.location.origin },
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        setRetryError(
          body?.error?.message ?? "Could not resume this run",
        );
        return;
      }
      window.location.reload();
    } catch {
      setRetryError("Could not resume this run");
    } finally {
      setRetrying(false);
    }
  };

  const handleRecheck = async () => {
    if (!runId) return;
    setRetrying(true);
    setRetryError(null);
    try {
      const res = await fetch(`/api/runs/${runId}/recheck`, {
        method: "POST",
        headers: { origin: window.location.origin },
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        setRetryError(body?.error?.message ?? "Could not re-check gates");
        return;
      }
      window.location.reload();
    } catch {
      setRetryError("Could not re-check gates");
    } finally {
      setRetrying(false);
    }
  };

  const gateResults = events.filter((e) => e.kind === "gate");
  const citationsVerified =
    gateResults.find((e) => (e.payload.gate as string) === "references")
      ?.payload.ok === true
      ? 1
      : 0;

  return (
    <div className="page">
      {ariaLive && (
        <div role="status" aria-live="polite" className="sr-only">
          {ariaLive}
        </div>
      )}

      <nav style={{ marginBottom: "var(--space-4)" }}>
        <a href="/runs" style={{ color: "var(--muted)", textDecoration: "none" }}>
          &larr; Back to runs
        </a>
      </nav>

      {/* Header */}
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: "var(--space-3)",
          marginBottom: "var(--space-6)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-3)" }}>
          <h1>
            {inputs.topic ? String(inputs.topic) : "Paper run"}
            <span style={{ marginLeft: "var(--space-2)", fontSize: "var(--text-xs)" }}>{run.id.slice(0, 8)}…</span>
          </h1>
          <StatusPill
            status={run.status}
            label={HUMAN_STATUS[run.status]}
          />
        </div>
        <div style={{ display: "flex", alignItems: "baseline", gap: "var(--space-4)", flexWrap: "wrap" }}>
          <span style={{ fontWeight: 600 }}>{elapsed}</span>
          {started && (
            <span style={{ fontSize: "var(--text-xs)", color: "var(--text-muted)" }}>
              started {new Date(run.startedAt!).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <CreditMeter
            plan={credits.plan}
            monthlyRuns={credits.monthlyRuns}
            used={credits.used}
            remaining={credits.remaining}
            compact
          />
          {creditRefunded && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "var(--space-1)",
                fontSize: "var(--text-xs)",
                fontWeight: 600,
                color: "var(--success)",
              }}
              aria-label="Credit refunded: platform error"
            >
              <StatusIcon status="succeeded" aria-label="Refunded" />
              Credit refunded: platform error
            </span>
          )}
          {connected ? (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "var(--space-1)",
                fontSize: "var(--text-xs)",
                color: "var(--success)",
              }}
            >
              <span
                style={{ width: 8, height: 8, borderRadius: "50%", backgroundColor: "var(--success)", display: "inline-block" }} />
              Live
            </span>
          ) : reconnecting ? (
            <span style={{ fontSize: "var(--text-xs)", color: "var(--warning)" }}>
              Reconnecting…
            </span>
          ) : null}
        </div>
      </div>

      {/* Summary cards */}
      <SummaryCards
        papersFound={counts.papersFound}
        citationsVerified={citationsVerified}
        sectionsWritten={counts.sectionsWritten}
        checksPassed={counts.checksPassed}
        checksTotal={counts.checksTotal}
      />

      {/* Main two-column layout */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 340px", gap: "var(--space-6)" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-6)" }}>
          <RunTimeline steps={steps} startedAt={run.startedAt} finishedAt={run.finishedAt} />

          <section
            style={{
              border: "1px solid var(--border)",
              borderRadius: "var(--radius-md)",
              padding: "var(--space-6)",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "baseline",
                gap: "var(--space-2)",
                marginBottom: "var(--space-4)",
              }}
            >
              <h2 style={{ fontSize: "var(--text-md)", margin: 0 }}>Activity</h2>
              <span style={{ fontSize: "var(--text-xs)", color: "var(--text-muted)" }}>{events.length} event{events.length !== 1 ? "s" : ""}</span>
            </div>
            <ActivityFeed events={events} />
          </section>
        </div>

        <aside style={{ display: "flex", flexDirection: "column", gap: "var(--space-6)" }}>
          {/* Terminal outcome */}
          {isTerminal && (
            <section
              style={{
                border: "1px solid var(--border)",
                borderRadius: "var(--radius-md)",
                padding: "var(--space-6)",
              }}
            >
              <h2 style={{ fontSize: "var(--text-md)", margin: "0 0 var(--space-4) 0" }}>
                {run.status === "succeeded" ? "Paper ready" : run.status === "needs_review" ? "Draft ready" : "Run failed"}
              </h2>
              {run.status === "succeeded" ? (
                <>
                  <p style={{ color: "var(--text-muted)", marginBottom: "var(--space-4)" }}>
                    Your paper passed all quality checks and is ready to download.
                  </p>
                  <a
                    href={`/runs/${run.id}/files`}
                    className="btn btn-primary"
                    style={{ width: "100%" }}
                  >
                    View files &rarr;
                  </a>
                  <a
                    href={`/runs/${run.id}/report`}
                    className="btn btn-outline"
                    style={{ width: "100%", marginTop: "var(--space-2)" }}
                  >
                    Quality report &rarr;
                  </a>
                </>
              ) : run.status === "needs_review" ? (
                <>
                  <p style={{ color: "var(--text-muted)", marginBottom: "var(--space-4)" }}>
                    Writing finished but one or more quality gates failed. You get one free
                    gates-only re-check.
                  </p>
                  <button
                    onClick={handleRecheck}
                    disabled={retrying}
                    className="btn btn-primary"
                    style={{ width: "100%" }}
                  >
                    {retrying ? "Re-checking…" : "Re-check gates"}
                  </button>
                  <a
                    href={`/runs/${run.id}/files`}
                    className="btn btn-outline"
                    style={{ width: "100%", marginTop: "var(--space-2)" }}
                  >
                    View draft files &rarr;
                  </a>
                  {retryError && (
                    <p style={{ color: "var(--danger)", fontSize: "var(--text-xs)", marginTop: "var(--space-2)" }}>
                      {retryError}
                    </p>
                  )}
                </>
              ) : (
                <>
                  <p style={{ color: "var(--text-muted)", marginBottom: "var(--space-4)" }}>
                    {userMessage || "The run could not be completed."}
                  </p>
                  <p style={{ fontSize: "var(--text-xs)", color: "var(--text-subtle)", marginBottom: "var(--space-4)" }}>
                    {nextSteps}
                  </p>
                  {creditRefunded && (
                    <div
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "var(--space-1)",
                        fontSize: "var(--text-xs)",
                        color: "var(--success)",
                        marginBottom: "var(--space-3)",
                      }}
                      aria-label="Credit refunded"
                    >
                      <StatusIcon status="succeeded" aria-label="Refunded" />
                      1 credit refunded
                    </div>
                  )}
                  <button
                    onClick={handleResume}
                    disabled={retrying || !canResume}
                    className="btn btn-primary"
                    style={{ width: "100%" }}
                  >
                    {retrying ? "Resuming…" : "Resume from checkpoint"}
                  </button>
                  <a href="/runs/new" className="btn btn-outline" style={{ width: "100%", marginTop: "var(--space-2)" }}>
                    Start a new run
                  </a>
                  {retryError && (
                    <p style={{ color: "var(--danger)", fontSize: "var(--text-xs)", marginTop: "var(--space-2)" }}>
                      {retryError}
                    </p>
                  )}
                </>
              )}
            </section>
          )}

          {/* Technical log */}
          <TechnicalLog runId={run.id} />
        </aside>
      </div>
    </div>
  );
}

function fmtElapsed(ms: number): string {
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem}s`;
}
