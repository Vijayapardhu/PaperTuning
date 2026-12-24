"use client";

type StatusPillProps = {
  status: string;
  label?: string | undefined;
  size?: "sm" | "md";
};

const STATUS_CONFIG: Record<string, { bg: string; fg: string; dot: string }> = {
  queued: { bg: "var(--bg-muted)", fg: "var(--text-subtle)", dot: "var(--text-subtle)" },
  running: { bg: "var(--accent-soft)", fg: "var(--accent)", dot: "var(--accent)" },
  succeeded: { bg: "var(--success-soft)", fg: "var(--success)", dot: "var(--success)" },
  failed: { bg: "var(--danger-soft)", fg: "var(--danger)", dot: "var(--danger)" },
  needs_review: { bg: "var(--warning-soft)", fg: "var(--warning)", dot: "var(--warning)" },
};

export function StatusPill({ status, label, size = "md" }: StatusPillProps) {
  const cfg =
    STATUS_CONFIG[status] ??
    STATUS_CONFIG.queued ??
    { bg: "var(--bg-muted)", fg: "var(--text-subtle)", dot: "var(--text-subtle)" };
  const text = label ?? status.replace(/_/g, " ");
  const pad = size === "sm" ? "1px 7px" : "2px 8px";
  const fs = size === "sm" ? "0.7rem" : "0.75rem";

  return (
    <span
      aria-label={`${text}: ${status}`}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: pad,
        borderRadius: 9999,
        fontSize: fs,
        fontWeight: 600,
        color: cfg.fg,
        backgroundColor: cfg.bg,
        border: `1px solid ${cfg.dot}`,
      }}
    >
      <span
        aria-hidden="true"
        style={{
          display: "inline-block",
          width: 8,
          height: 8,
          borderRadius: "50%",
          backgroundColor: cfg.dot,
          boxShadow: `0 0 0 2px ${cfg.bg}`,
        }}
      />
      {text}
    </span>
  );
}
