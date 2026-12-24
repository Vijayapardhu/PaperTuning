"use client";

import { useState } from "react";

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

const ICON: Record<string, string> = {
  run: "🚀",
  outline_ready: "🗺️",
  papers_found: "📄",
  section_written: "✍️",
  compile_succeeded: "🖨️",
  gate: "✅",
  figure_ready: "🖼️",
  citation_verified: "🔗",
};

const LEVEL_COLOR: Record<string, string> = {
  info: "var(--text)",
  success: "var(--success)",
  warn: "var(--warning)",
  error: "var(--danger)",
};

export function ActivityFeed({ events }: { events: FeedEvent[] }) {
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  // Newest first.
  const ordered = [...events].sort((a, b) => (b.seq ?? 0) - (a.seq ?? 0));

  const isExpanded = (seq: number) => expanded.has(seq);
  const toggle = (seq: number) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(seq)) next.delete(seq);
      else next.add(seq);
      return next;
    });
  };

  if (ordered.length === 0) {
    return (
      <div
        style={{
          border: "1px solid var(--border)",
          borderRadius: "var(--radius-md)",
          padding: "var(--space-6)",
          textAlign: "center",
          color: "var(--text-muted)",
        }}
      >
        <p>No activity yet.</p>
      </div>
    );
  }

  return (
    <div
      style={{
        border: "1px solid var(--border)",
        borderRadius: "var(--radius-md)",
        overflow: "hidden",
      }}
    >
      {ordered.map((ev) => {
        const open = isExpanded(ev.seq ?? -1);
        const time = ev.createdAt
          ? new Date(ev.createdAt).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
            })
          : "";
        const levelColor = LEVEL_COLOR[ev.level ?? "info"] ?? "var(--text)";
        return (
          <div
            key={ev.seq}
            style={{
              borderBottom: open ? "none" : "1px solid var(--border)",
              padding: open ? "var(--space-4)" : "var(--space-3) var(--space-4)",
              cursor: "pointer",
              background: open ? "var(--bg-subtle)" : "var(--bg)",
              transition: "background var(--dur-base) var(--ease)",
            }}
            onClick={() => toggle(ev.seq ?? -1)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                toggle(ev.seq ?? -1);
              }
            }}
          >
            <div style={{ display: "flex", alignItems: "start", gap: "var(--space-3)" }}>
              <span
                style={{
                  fontSize: "1.2em",
                  lineHeight: 1,
                  marginTop: 2,
                  display: "inline-block",
                }}
                aria-hidden="true"
              >
                {ICON[ev.kind] ?? "•"}
              </span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "baseline",
                    gap: "var(--space-2)",
                    marginBottom: 2,
                  }}
                >
                  <span
                    style={{
                      fontSize: "var(--text-sm)",
                      fontWeight: 600,
                      color: levelColor,
                    }}
                  >
                    {ev.message}
                  </span>
                  <span
                    style={{
                      fontSize: "var(--text-xs)",
                      color: "var(--text-subtle)",
                    }}
                  >
                    {time}
                  </span>
                </div>
                {open && ev.payload && Object.keys(ev.payload).length > 0 && (
                  <ExpandableData payload={ev.payload} kind={ev.kind} />
                )}
              </div>
              <span
                style={{
                  fontSize: "1.2em",
                  color: open ? "var(--accent)" : "var(--text-subtle)",
                  transition: "transform var(--dur-base) var(--ease)",
                  transform: open ? "rotate(90deg)" : "rotate(0deg)",
                }}
                aria-hidden="true"
              >
                ▸
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ExpandableData({
  payload,
  kind,
}: {
  payload: Record<string, unknown>;
  kind: string;
}) {
  if (kind === "papers_found" && payload.papers) {
    const papers = payload.papers as Array<{ title: string; year: number; venue: string }>;
    return (
      <div
        style={{
          marginTop: "var(--space-3)",
          padding: "var(--space-3)",
          background: "var(--bg)",
          border: "1px solid var(--border)",
          borderRadius: "var(--radius-sm)",
        }}
      >
        <div
          style={{
            fontSize: "var(--text-xs)",
            fontWeight: 600,
            color: "var(--text-subtle)",
            marginBottom: "var(--space-2)",
          }}
        >
          Papers
        </div>
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: 0,
            display: "grid",
            gap: "var(--space-2)",
          }}
        >
          {papers.slice(0, 20).map((p, i) => (
            <li
              key={i}
              style={{
                fontSize: "var(--text-sm)",
                padding: "var(--space-1) 0",
                borderBottom: "1px solid var(--bg-muted)",
              }}
            >
              {p.title} ({p.year}) — {p.venue}
            </li>
          ))}
        </ul>
      </div>
    );
  }

  if (kind === "gate" && payload.issues) {
    const issues = payload.issues as Array<{ type: string; detail: string }>;
    return (
      <div
        style={{
          marginTop: "var(--space-3)",
          padding: "var(--space-3)",
          background: "var(--bg)",
          border: "1px solid var(--border)",
          borderRadius: "var(--radius-sm)",
        }}
      >
        <div
          style={{
            fontSize: "var(--text-xs)",
            fontWeight: 600,
            color: "var(--text-subtle)",
            marginBottom: "var(--space-2)",
          }}
        >
          Issues
        </div>
        <ul
          style={{
            listStyle: "none",
            padding: 0,
            margin: 0,
            display: "grid",
            gap: "var(--space-2)",
          }}
        >
          {issues.slice(0, 10).map((iss, i) => (
            <li
              key={i}
              style={{
                fontSize: "var(--text-sm)",
                padding: "var(--space-1) 0",
                borderBottom: "1px solid var(--bg-muted)",
                color: "var(--danger)",
              }}
            >
              {iss.type}: {iss.detail}
            </li>
          ))}
        </ul>
      </div>
    );
  }

  // Generic: show payload keys/values.
  const entries = Object.entries(payload);
  if (entries.length === 0) return null;
  return (
    <div
      style={{
        marginTop: "var(--space-3)",
        padding: "var(--space-3)",
        background: "var(--bg-subtle)",
        border: "1px solid var(--border)",
        borderRadius: "var(--radius-sm)",
      }}
    >
      <dl
        style={{
          margin: 0,
          display: "grid",
          gridTemplateColumns: "140px 1fr",
          gap: "var(--space-2)",
          fontSize: "var(--text-xs)",
        }}
      >
        {entries.map(([k, v]) => (
          <div key={k} style={{ display: "contents" }}>
            <div style={{ color: "var(--text-subtle)", fontWeight: 500 }}>
              {humanizeKey(k)}
            </div>
            <div>
              {typeof v === "object" ? JSON.stringify(v) : String(v)}
            </div>
          </div>
        ))}
      </dl>
    </div>
  );
}

function humanizeKey(k: string): string {
  return k
    .split(/_|(?=[A-Z])/)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}
