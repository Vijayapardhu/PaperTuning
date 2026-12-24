"use client";

import { useState, useEffect, useCallback } from "react";

type Template = {
  id: string;
  name: string;
  venue: string;
  year: number;
  filesPath: string;
  pageLimit: number | null;
  columns: number;
  bibliographyStyle: string;
  enabled: boolean;
  compileVerified: boolean;
};

async function apiFetch(path: string, init?: RequestInit): Promise<any> {
  const res = await fetch(path, {
    ...init,
    headers: { origin: window.location.origin, ...(init?.headers ?? {}) },
    credentials: "include",
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body?.error?.message || `Request failed (${res.status})`);
  }
  return body;
}

export default function AdminTemplatesPage() {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [error, setError] = useState<string>("");
  const [notice, setNotice] = useState<string>("");
  const [busyId, setBusyId] = useState<string>("");

  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [venue, setVenue] = useState("");
  const [year, setYear] = useState("2025");
  const [pageLimit, setPageLimit] = useState("");
  const [columns, setColumns] = useState("2");
  const [bibStyle, setBibStyle] = useState("plain");
  const [uploading, setUploading] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await apiFetch("/api/templates?admin=1");
      setTemplates(data.templates || []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load templates");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    setUploading(true);
    setError("");
    setNotice("");
    try {
      if (!file) throw new Error("Choose a template zip file");
      const formData = new FormData();
      formData.append("file", file);
      formData.append("name", name.trim());
      formData.append("venue", venue.trim());
      formData.append("year", year.trim());
      if (pageLimit.trim()) formData.append("page_limit", pageLimit.trim());
      if (columns.trim()) formData.append("columns", columns.trim());
      formData.append("bibliography_style", bibStyle.trim() || "plain");
      const body = await apiFetch("/api/templates", { method: "POST", body: formData });
      setNotice(
        `Template "${body.template?.id}" uploaded (disabled, unverified). Run the compile check, then enable it.`,
      );
      setFile(null);
      setName("");
      setVenue("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleVerify(id: string) {
    setBusyId(id);
    setError("");
    setNotice("");
    try {
      const body = await apiFetch(`/api/templates/${id}/verify`, { method: "POST" });
      setNotice(
        body.ok
          ? `Template "${id}" passed the compile check.`
          : `Template "${id}" FAILED the compile check. See server log tail in the response.`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Compile check failed");
    } finally {
      setBusyId("");
    }
  }

  async function handleToggle(id: string, enabled: boolean) {
    setBusyId(id);
    setError("");
    setNotice("");
    try {
      await apiFetch(`/api/templates/${id}`, {
        method: "PATCH",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed");
    } finally {
      setBusyId("");
    }
  }

  return (
    <div className="page">
      <h1>Admin · Templates</h1>
      <p>
        Upload a LaTeX template zip (containing a main .tex with{" "}
        <code>\documentclass</code>). It is extracted to <code>templates/&lt;slug&gt;/</code>,
        registered disabled, and must pass the compile check before it can be enabled
        for users.
      </p>

      {error && (
        <div className="error-msg" style={{ marginBottom: 16 }}>
          {error}
        </div>
      )}
      {notice && (
        <div style={{ marginBottom: 16, color: "var(--muted)" }}>{notice}</div>
      )}

      <form onSubmit={handleUpload} className="card" style={{ padding: 24, marginBottom: 24 }}>
        <div className="form-group">
          <label htmlFor="tpl_file">Template zip <span style={{ color: "var(--danger)" }}>*</span></label>
          <input
            id="tpl_file"
            type="file"
            accept=".zip,application/zip"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>

        <div style={{ marginTop: 16, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
          <div className="form-group">
            <label htmlFor="tpl_name">Name <span style={{ color: "var(--danger)" }}>*</span></label>
            <input
              id="tpl_name"
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., IEEE Conference 2019"
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
          <div className="form-group">
            <label htmlFor="tpl_venue">Venue <span style={{ color: "var(--danger)" }}>*</span></label>
            <input
              id="tpl_venue"
              type="text"
              required
              value={venue}
              onChange={(e) => setVenue(e.target.value)}
              placeholder="e.g., IEEEtran conference"
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
          <div className="form-group">
            <label htmlFor="tpl_year">Year <span style={{ color: "var(--danger)" }}>*</span></label>
            <input
              id="tpl_year"
              type="number"
              min={1}
              required
              value={year}
              onChange={(e) => setYear(e.target.value)}
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
          <div className="form-group">
            <label htmlFor="tpl_limit">Page limit incl. references (optional)</label>
            <input
              id="tpl_limit"
              type="number"
              min={1}
              value={pageLimit}
              onChange={(e) => setPageLimit(e.target.value)}
              placeholder="e.g., 6"
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
          <div className="form-group">
            <label htmlFor="tpl_columns">Columns</label>
            <input
              id="tpl_columns"
              type="number"
              min={1}
              value={columns}
              onChange={(e) => setColumns(e.target.value)}
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
          <div className="form-group">
            <label htmlFor="tpl_bib">Bibliography style</label>
            <input
              id="tpl_bib"
              type="text"
              value={bibStyle}
              onChange={(e) => setBibStyle(e.target.value)}
              className="w-full border border-border rounded px-3 py-2"
            />
          </div>
        </div>

        <div style={{ marginTop: 20 }}>
          <button type="submit" className="btn btn-primary" disabled={uploading || !file}>
            {uploading ? "Uploading…" : "Upload & extract template"}
          </button>
        </div>
      </form>

      <div className="card" style={{ padding: 24 }}>
        <h2 style={{ marginTop: 0 }}>Templates</h2>
        {templates.length === 0 && <p style={{ color: "var(--muted)" }}>No templates yet.</p>}
        {templates.map((t) => (
          <div
            key={t.id}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "10px 0",
              borderTop: "1px solid var(--border)",
            }}
          >
            <div style={{ flex: 1 }}>
              <strong>{t.name}</strong>{" "}
              <span style={{ color: "var(--muted)" }}>
                ({t.venue} {t.year}) · {t.filesPath}
                {t.pageLimit != null ? ` · max ${t.pageLimit} pp.` : ""} · {t.columns} col ·{" "}
                {t.bibliographyStyle}
              </span>
              <div style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
                enabled: {t.enabled ? "yes" : "no"} · compile-verified:{" "}
                {t.compileVerified ? "yes" : "no"}
              </div>
            </div>
            <button
              type="button"
              className="btn"
              disabled={busyId === t.id}
              onClick={() => handleVerify(t.id)}
            >
              {busyId === t.id ? "Working…" : "Run compile check"}
            </button>
            <button
              type="button"
              className="btn"
              disabled={busyId === t.id}
              onClick={() => handleToggle(t.id, !t.enabled)}
            >
              {t.enabled ? "Disable" : "Enable"}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
