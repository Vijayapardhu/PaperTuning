"use client";

import { useState, useEffect, useCallback } from "react";

type Template = {
  id: string;
  name: string;
  venue: string;
  year: number;
  pageLimit: number | null;
};

type ProviderKey = {
  provider: string;
  last4: string;
};

export default function NewRunPage() {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [providerKeys, setProviderKeys] = useState<ProviderKey[]>([]);
  const [selectedTemplate, setSelectedTemplate] = useState<string>("");
  const [selectedProvider, setSelectedProvider] = useState<string>("");
  const [model, setModel] = useState<string>("");
  const [targetPages, setTargetPages] = useState<string>("");
  const [topic, setTopic] = useState<string>("");
  const [ideaText, setIdeaText] = useState<string>("");
  const [experimentalLogText, setExperimentalLogText] = useState<string>("");
  const [ideaFile, setIdeaFile] = useState<File | null>(null);
  const [experimentalLogFile, setExperimentalLogFile] = useState<File | null>(null);
  const [figures, setFigures] = useState<File[]>([]);
  const [status, setStatus] = useState<"idle" | "submitting" | "success" | "error">("idle");
  const [error, setError] = useState<string>("");
  const [runId, setRunId] = useState<string | null>(null);

  useEffect(() => {
    fetchTemplates();
    fetchProviderKeys();
  }, []);

  async function fetchTemplates() {
    try {
      const res = await fetch("/api/templates", {
        headers: { origin: window.location.origin },
      });
      if (!res.ok) throw new Error("Failed to load templates");
      const data = await res.json();
      setTemplates(data.templates || []);
      if (data.templates && data.templates.length > 0) {
        setSelectedTemplate(data.templates[0].id);
      }
    } catch {
      setError("Failed to load templates. Please try again later.");
    }
  }

  async function fetchProviderKeys() {
    try {
      const res = await fetch("/api/account/byok", {
        headers: { origin: window.location.origin },
        credentials: "include",
      });
      if (!res.ok) {
        // Not authenticated or no keys - that's OK, user can still see the form
        setProviderKeys([]);
        return;
      }
      const data = await res.json();
      // The byok route returns keys; adapt based on actual response shape
      const keys: ProviderKey[] = Array.isArray(data) ? data : data.keys || [];
      setProviderKeys(keys);
      if (keys.length > 0) {
        setSelectedProvider(keys[0]!.provider);
      }
    } catch {
      setProviderKeys([]);
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setStatus("submitting");
    setError("");

    if (!topic.trim()) {
      setStatus("error");
      setError("Topic is required");
      return;
    }
    if (!selectedTemplate) {
      setStatus("error");
      setError("Template is required");
      return;
    }
    if (!selectedProvider) {
      setStatus("error");
      setError("Provider is required");
      return;
    }

    // Validate optional target pages (total length including references)
    let targetPagesValue: number | null = null;
    if (targetPages.trim() !== "") {
      const n = Number(targetPages.trim());
      if (!Number.isInteger(n) || n < 1 || n > 30) {
        setStatus("error");
        setError("Target pages must be a whole number between 1 and 30");
        return;
      }
      const tpl = templates.find((t) => t.id === selectedTemplate);
      if (tpl?.pageLimit != null && n > tpl.pageLimit) {
        setStatus("error");
        setError(
          `Template "${tpl.name}" allows at most ${tpl.pageLimit} pages including references`,
        );
        return;
      }
      targetPagesValue = n;
    }

    // Validate: idea text or file, not both
    const hasIdeaText = ideaText.trim() !== "";
    const hasIdeaFile = ideaFile !== null;
    if (hasIdeaText && hasIdeaFile) {
      setStatus("error");
      setError("Provide either idea text or an idea file, not both");
      return;
    }
    if (!hasIdeaText && !hasIdeaFile) {
      setStatus("error");
      setError("Either idea text or an idea file is required");
      return;
    }

    // Validate: experimental log text or file, not both
    const hasLogText = experimentalLogText.trim() !== "";
    const hasLogFile = experimentalLogFile !== null;
    if (hasLogText && hasLogFile) {
      setStatus("error");
      setError("Provide either experimental log text or a file, not both");
      return;
    }
    if (!hasLogText && !hasLogFile) {
      setStatus("error");
      setError("Either experimental log text or a file is required");
      return;
    }

    const formData = new FormData();
    formData.append("topic", topic.trim());
    if (hasIdeaText) formData.append("idea_text", ideaText.trim());
    if (hasIdeaFile) formData.append("idea_file", ideaFile);
    if (hasLogText) formData.append("experimental_log_text", experimentalLogText.trim());
    if (hasLogFile) formData.append("experimental_log_file", experimentalLogFile);
    figures.forEach((f) => formData.append("figures", f));
    formData.append("template_id", selectedTemplate);
    if (targetPagesValue !== null) formData.append("target_pages", String(targetPagesValue));
    formData.append("provider", selectedProvider);
    if (model.trim()) formData.append("model", model.trim());

    fetch("/api/runs", {
      method: "POST",
      headers: { origin: window.location.origin },
      body: formData,
    })
      .then(async (res) => {
        const body = await res.json();
        if (!res.ok) {
          throw new Error(body.error?.message || "Failed to start run");
        }
        setStatus("success");
        setRunId(body.runId);
      })
      .catch((err) => {
        setStatus("error");
        setError(err.message);
      });
  }

  return (
    <div className="page">
      <h1>New Run</h1>
      <p>
        Submit your research idea and experimental log to generate a paper.
        Files are uploaded and stored server-side under a run-specific directory.
      </p>

      {status === "error" && (
        <div className="error-msg" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}

      {status === "success" && (
        <div className="success-msg" style={{ marginBottom: 16 }}>
          Run started successfully! Run ID: <code>{runId}</code>{" "}
          <a href={`/runs/${runId}`} style={{ marginLeft: 8 }}>
            View run &rarr;
          </a>
        </div>
      )}

      {!status || status === "idle" || status === "submitting" ? (
        <form onSubmit={handleSubmit} className="card" style={{ padding: 24 }}>
          <div className="form-group">
            <label htmlFor="topic">Topic <span style={{ color: "var(--danger)" }}>*</span></label>
            <input
              id="topic"
              type="text"
              required
              value={topic}
              onChange={(e) => setTopic(e.target.value)}
              placeholder="e.g., Attention mechanisms for document layout analysis"
            />
          </div>

          <div className="form-group" style={{ marginTop: 20 }}>
            <label htmlFor="idea">Research Idea <span style={{ color: "var(--danger)" }}>*</span></label>
            <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginBottom: 8 }}>
              Provide either idea text or upload a file (Markdown or plain text, max 5 MB).
            </p>
            <textarea
              id="idea_text"
              rows={4}
              value={ideaText}
              onChange={(e) => {
                setIdeaText(e.target.value);
                setIdeaFile(null);
              }}
              placeholder="Paste your research idea here..."
              className="w-full border border-border rounded px-3 py-2"
            />
            <div style={{ marginTop: 8 }}>
              <label htmlFor="idea_file" style={{ display: "block", marginBottom: 4, fontSize: "0.85rem" }}>
                Or upload idea file:
              </label>
              <input
                id="idea_file"
                type="file"
                accept=".md,.txt"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    setIdeaFile(file);
                    setIdeaText("");
                  }
                }}
              />
            </div>
          </div>

          <div className="form-group" style={{ marginTop: 20 }}>
            <label htmlFor="experimental_log">Experimental Log <span style={{ color: "var(--danger)" }}>*</span></label>
            <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginBottom: 8 }}>
              Provide either experimental log text or upload a file (Markdown or plain text, max 5 MB).
            </p>
            <textarea
              id="experimental_log_text"
              rows={4}
              value={experimentalLogText}
              onChange={(e) => {
                setExperimentalLogText(e.target.value);
                setExperimentalLogFile(null);
              }}
              placeholder="Describe your experiments, methods, and results..."
              className="w-full border border-border rounded px-3 py-2"
            />
            <div style={{ marginTop: 8 }}>
              <label htmlFor="experimental_log_file" style={{ display: "block", marginBottom: 4, fontSize: "0.85rem" }}>
                Or upload experimental log file:
              </label>
              <input
                id="experimental_log_file"
                type="file"
                accept=".md,.txt"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) {
                    setExperimentalLogFile(file);
                    setExperimentalLogText("");
                  }
                }}
              />
            </div>
          </div>

          <div className="form-group" style={{ marginTop: 20 }}>
            <label htmlFor="figures">Figures (optional)</label>
            <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginBottom: 8 }}>
              Upload up to 10 figures (PNG, JPG, PDF, max 5 MB each).
            </p>
            <input
              id="figures"
              type="file"
              accept=".png,.jpg,.jpeg,.pdf"
              multiple
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                setFigures(files);
              }}
            />
          </div>

          <div style={{ marginTop: 20, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20 }}>
            <div className="form-group">
              <label htmlFor="template_id">Template <span style={{ color: "var(--danger)" }}>*</span></label>
              <select
                id="template_id"
                required
                value={selectedTemplate}
                onChange={(e) => setSelectedTemplate(e.target.value)}
                className="w-full border border-border rounded px-3 py-2"
              >
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.venue} {t.year})
                  </option>
                ))}
              </select>
            </div>

            <div className="form-group">
              <label htmlFor="provider">Provider <span style={{ color: "var(--danger)" }}>*</span></label>
              <select
                id="provider"
                required
                value={selectedProvider}
                onChange={(e) => setSelectedProvider(e.target.value)}
                className="w-full border border-border rounded px-3 py-2"
              >
                {providerKeys.map((k) => (
                  <option key={`${k.provider}-${k.last4}`} value={k.provider}>
                    {k.provider} ({k.last4})
                  </option>
                ))}
                {providerKeys.length === 0 && (
                  <option value="" disabled>
                    No BYOK keys found. Add one at /account/byok
                  </option>
                )}
              </select>
              {providerKeys.length === 0 && (
                <p style={{ fontSize: "0.85rem", color: "var(--danger)", marginTop: 6 }}>
                  You need a BYOK key to start a run. Add one first.
                </p>
              )}
            </div>
          </div>

          <div className="form-group" style={{ marginTop: 20 }}>
            <label htmlFor="model">Model (optional)</label>
            <input
              id="model"
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="e.g., nvidia/nemotron-3-ultra-550b-a55b"
              className="w-full border border-border rounded px-3 py-2"
            />
            <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 6 }}>
              Leave empty to use the template default.
            </p>
          </div>

          <div className="form-group" style={{ marginTop: 20 }}>
            <label htmlFor="target_pages">Target pages (including references, optional)</label>
            <input
              id="target_pages"
              type="number"
              min={1}
              max={30}
              step={1}
              value={targetPages}
              onChange={(e) => setTargetPages(e.target.value)}
              placeholder="e.g., 6"
              className="w-full border border-border rounded px-3 py-2"
            />
            <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 6 }}>
              {(() => {
                const tpl = templates.find((t) => t.id === selectedTemplate);
                if (tpl?.pageLimit != null) {
                  return `Total length including references. Template limit: ${tpl.pageLimit} pages.`;
                }
                return "Total length including references. Leave empty for the template default length.";
              })()}
            </p>
          </div>

          <div style={{ marginTop: 24 }}>
            <button
              type="submit"
              className="btn btn-primary"
              style={{ width: "100%", padding: "12px 24px" }}
              disabled={status === "submitting" || providerKeys.length === 0}
            >
              {status === "submitting" ? "Starting run…" : "Start Run"}
            </button>
          </div>
        </form>
      ) : null}
    </div>
  );
}
