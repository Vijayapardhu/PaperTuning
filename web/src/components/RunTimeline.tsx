"use client";

import { StatusIcon } from "./StatusIcon";

type StepStatus = {
  status: "pending" | "running" | "done" | "failed";
  updatedAt: string | null;
};

type RunTimelineProps = {
  steps: Record<string, StepStatus>;
  startedAt: string | null;
  finishedAt: string | null;
};

const GENERATION_LANE = [
  { key: "outline", title: "Outline" },
  { key: "literature", title: "Literature review" },
  { key: "section_writing", title: "Writing" },
  { key: "content_refinement", title: "Refinement" },
  { key: "compile", title: "Compile" },
];

const GATES_LANE = [
  { key: "plagiarism", title: "Plagiarism" },
  { key: "fact_check", title: "Fact check" },
  { key: "number_consistency", title: "Numbers" },
  { key: "references", title: "References" },
  { key: "boilerplate", title: "Boilerplate" },
  { key: "pdf_audit", title: "PDF audit" },
];

const STEP_ICON: Record<string, string> = {
  outline: "🗺️",
  literature: "📚",
  section_writing: "✍️",
  content_refinement: "✨",
  compile: "🖨️",
  plagiarism: "🔍",
  fact_check: "🔎",
  number_consistency: "🔢",
  references: "📖",
  boilerplate: "🧹",
  pdf_audit: "📄",
};

function humanize(key: string): string {
  return key
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

function elapsedMs(start: string | null, end: string | null): number {
  if (!start) return 0;
  const s = new Date(start).getTime();
  const e = end ? new Date(end).getTime() : Date.now();
  return Math.max(0, e - s);
}

function fmtElapsed(ms: number): string {
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem}s`;
}

function laneStatuses(
  lane: Array<{ key: string; title: string }>,
  steps: Record<string, StepStatus>,
): Array<{ key: string; title: string; status: StepStatus; index: number }> {
  return lane.map((step, i) => ({
    ...step,
    status: steps[step.key] ?? { status: "pending", updatedAt: null },
    index: i,
  }));
}

export function RunTimeline({
  steps,
  startedAt,
  finishedAt,
}: RunTimelineProps) {
  const gen = laneStatuses(GENERATION_LANE, steps);
  const gates = laneStatuses(GATES_LANE, steps);

  // Find the current (in-progress) step across both lanes.
  const all = [...gen, ...gates];
  const currentIndex = all.findIndex((s) => s.status.status === "running");

  const renderStep = (
    step: { key: string; title: string; status: StepStatus; index: number },
    laneStart: string | null,
  ) => {
    const st = step.status;
    const isCurrent = st.status === "running";
    const isDone = st.status === "done";
    const isFailed = st.status === "failed";

    // Elapsed: from this step's start (or lane start) to its updatedAt / now.
    const start = st.updatedAt ? new Date(st.updatedAt).getTime() : 0;
    const prev = all[step.index - 1];
    const laneBase =
      prev && prev.status.updatedAt ? new Date(prev.status.updatedAt).getTime() : 0;
    const base = Math.max(start, laneBase, startedAt ? new Date(startedAt).getTime() : 0);
    const end = isDone || isFailed ? (st.updatedAt ? new Date(st.updatedAt).getTime() : 0) : Date.now();
    const elapsed = fmtElapsed(Math.max(0, end - base));

    const doneAt = isDone || isFailed ? st.updatedAt : null;

    return (
      <div
        key={step.key}
        style={{
          display: "flex",
          alignItems: "center",
          gap: "var(--space-2)",
          padding: "var(--space-2) 0",
          borderBottom: "1px solid var(--border)",
          background: isCurrent ? "var(--accent-soft)" : "transparent",
          borderRadius: "var(--radius-sm)",
          transition: "background var(--dur-base) var(--ease)",
        }}
      >
        <span
          style={{
            width: 20,
            fontSize: "1.1em",
            lineHeight: 1,
          }}
          aria-hidden="true"
        >
          {STEP_ICON[step.key] ?? "•"}
        </span>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              display: "flex",
              alignItems: "baseline",
              gap: "var(--space-2)",
              fontWeight: isCurrent ? 700 : 500,
            }}
          >
            <span title={humanize(step.key)}>{step.title}</span>
            {isCurrent && (
              <span
                style={{
                  fontSize: "var(--text-xs)",
                  color: "var(--accent)",
                  fontWeight: 600,
                }}
                aria-label="Current step"
              >
                ⟳
              </span>
            )}
            {isFailed && (
              <span
                style={{
                  fontSize: "var(--text-xs)",
                  color: "var(--danger)",
                  fontWeight: 600,
                }}
                aria-label="Failed"
              >
                ✗
              </span>
            )}
            {isDone && (
              <span
                style={{
                  fontSize: "var(--text-xs)",
                  color: "var(--success)",
                  fontWeight: 600,
                }}
                aria-label="Done"
              >
                ✓
              </span>
            )}
          </div>
          <div
            style={{
              fontSize: "var(--text-xs)",
              color: "var(--text-subtle)",
              marginTop: 2,
            }}
          >
            {elapsed}
            {doneAt && ` • ${new Date(doneAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`}
          </div>
        </div>
        <StatusIcon status={st.status} aria-label={`${humanize(step.key)}: ${st.status}`} />
      </div>
    );
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "var(--space-6)" }}>
      <div
        style={{
          border: "1px solid var(--border)",
          borderRadius: "var(--radius-md)",
          padding: "var(--space-4)",
        }}
      >
        <div
          style={{
            fontSize: "var(--text-xs)",
            fontWeight: 600,
            textTransform: "uppercase",
            letterSpacing: "0.05em",
            color: "var(--text-subtle)",
            marginBottom: "var(--space-3)",
          }}
        >
          Generation
        </div>
        {gen.map((step) => renderStep(step, startedAt))}
      </div>
      <div
        style={{
          border: "1px solid var(--border)",
          borderRadius: "var(--radius-md)",
          padding: "var(--space-4)",
        }}
      >
        <div
          style={{
            fontSize: "var(--text-xs)",
            fontWeight: 600,
            textTransform: "uppercase",
            letterSpacing: "0.05em",
            color: "var(--text-subtle)",
            marginBottom: "var(--space-3)",
          }}
        >
          Quality gates
        </div>
        {gates.map((step) => renderStep(step, startedAt))}
      </div>
    </div>
  );
}
