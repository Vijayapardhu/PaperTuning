"use client";

import { useState, useEffect } from "react";

type TechnicalLogProps = {
  runId: string;
};

export function TechnicalLog({ runId }: TechnicalLogProps) {
  const [lines, setLines] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        const res = await fetch(`/api/runs/${runId}/logs`, {
          headers: { origin: window.location.origin },
          cache: "no-store",
        });
        if (!res.ok) {
          setError(`Failed to load technical log (${res.status})`);
          return;
        }
        const data = await res.json();
        if (mounted) setLines(data.lines ?? []);
      } catch {
        if (mounted) setError("Failed to load technical log");
      } finally {
        if (mounted) setLoading(false);
      }
    }
    load();
    return () => {
      mounted = false;
    };
  }, [runId]);

  const text = lines.join("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Clipboard unavailable; ignore.
    }
  };
  const download = () => {
    const blob = new Blob([text], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `run-${runId.slice(0, 8)}-technical.log`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  if (loading) {
    return (
      <div style={{ padding: "var(--space-4)", color: "var(--text-muted)" }}>
        <span className="spinner" /> Loading technical log…
      </div>
    );
  }

  if (error) {
    return (
      <div
        style={{
          padding: "var(--space-4)",
          color: "var(--danger)",
          fontSize: "var(--text-xs)",
        }}
      >
        {error}
      </div>
    );
  }

  return (
    <div
      style={{
        border: "1px solid var(--border)",
        borderRadius: "var(--radius-md)",
        overflow: "hidden",
        marginTop: "var(--space-6)",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "var(--space-3) var(--space-4)",
          background: "var(--bg-subtle)",
          borderBottom: "1px solid var(--border)",
          cursor: "pointer",
        }}
        onClick={() => setOpen((o) => !o)}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setOpen((o) => !o);
          }
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-2)" }}>
          <span style={{ fontSize: "1.2em", lineHeight: 1 }} aria-hidden="true">
            🪵
          </span>
          <span style={{ fontWeight: 600, fontSize: "var(--text-sm)" }}>
            Technical log ({lines.length} line{lines.length !== 1 ? "s" : ""})
          </span>
        </div>
        <span
          style={{
            fontSize: "1.2em",
            color: "var(--text-subtle)",
            transition: "transform var(--dur-base) var(--ease)",
            transform: open ? "rotate(180deg)" : "rotate(0deg)",
          }}
          aria-hidden="true"
        >
          ⋁
        </span>
      </div>
      {open && (
        <div style={{ padding: "var(--space-4)" }}>
          <div
            style={{
              display: "flex",
              gap: "var(--space-2)",
              marginBottom: "var(--space-3)",
              flexWrap: "wrap",
            }}
          >
            <button
              onClick={copy}
              className="btn btn-outline"
              style={{ padding: "4px 10px", fontSize: "var(--text-xs)" }}
              disabled={text.length === 0}
            >
              Copy
            </button>
            <button
              onClick={download}
              className="btn btn-outline"
              style={{ padding: "4px 10px", fontSize: "var(--text-xs)" }}
              disabled={text.length === 0}
            >
              Download
            </button>
          </div>
          <div
            style={{
              background: "#0b1020",
              color: "#e2e8f0",
              borderRadius: "var(--radius-sm)",
              padding: "var(--space-3)",
              fontFamily: "var(--font-mono)",
              fontSize: "var(--text-xs)",
              lineHeight: 1.5,
              overflowX: "auto",
              maxHeight: 400,
              overflowY: "auto",
              whiteSpace: "pre-wrap",
            }}
          >
            {text || "(no technical lines yet)"}
          </div>
        </div>
      )}
    </div>
  );
}
