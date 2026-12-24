"use client";

/**
 * StatusIcon renders a status using both a glyph and an accessible label so
 * status is never conveyed by color alone.
 */
type StatusIconProps = {
  status: string;
  "aria-label"?: string;
};

const GLYPH: Record<string, string> = {
  queued: "⏳",
  running: "⟳",
  succeeded: "✓",
  failed: "✗",
  needs_review: "⚠",
};

const LABEL: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  needs_review: "Needs review",
};

export function StatusIcon({ status, "aria-label": ariaLabel }: StatusIconProps) {
  return (
    <span
      aria-label={ariaLabel ?? LABEL[status] ?? status}
      style={{ fontSize: "1.1em", lineHeight: 1 }}
    >
      {GLYPH[status] ?? "•"}
    </span>
  );
}
