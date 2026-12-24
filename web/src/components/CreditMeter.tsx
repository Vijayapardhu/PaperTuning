"use client";

type CreditMeterProps = {
  plan?: string;
  monthlyRuns?: number;
  used?: number;
  remaining?: number;
  compact?: boolean;
};

export function CreditMeter({
  plan,
  monthlyRuns = 0,
  used = 0,
  remaining,
  compact = false,
}: CreditMeterProps) {
  const shownRemaining =
    remaining !== undefined ? remaining : Math.max(0, monthlyRuns - used);
  const pct = monthlyRuns > 0 ? Math.min(100, Math.round((used / monthlyRuns) * 100)) : 0;

  const label = compact
    ? `${shownRemaining} credit${shownRemaining !== 1 ? "s" : ""} left`
    : `${shownRemaining} of ${monthlyRuns} monthly credit${monthlyRuns !== 1 ? "s" : ""} used`;

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-2)",
        fontSize: compact ? "var(--text-xs)" : "var(--text-sm)",
        color: "var(--text-muted)",
      }}
    >
      <span
        style={{
          fontWeight: 600,
          color: "var(--text)",
        }}
      >
        {plan ?? "Free"}
      </span>
      <div
        style={{
          width: compact ? 48 : 60,
          height: 6,
          background: "var(--bg-subtle)",
          borderRadius: "var(--radius-sm)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: "100%",
            background:
              pct > 80 ? "var(--danger)" : pct > 50 ? "var(--warning)" : "var(--accent)",
            transition: "width var(--dur-base) var(--ease)",
            width: `${pct}%`,
          }}
        />
      </div>
      <span title={label} style={{ whiteSpace: "nowrap" }}>
        {label}
      </span>
    </div>
  );
}
