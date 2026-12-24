"use client";

import { useState } from "react";

export default function SigninPage() {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setStatus("sending");
    setError("");

    try {
      const csrfRes = await fetch("/api/auth/csrf");
      const { csrfToken } = await csrfRes.json();

      const res = await fetch("/api/auth/signin/nodemailer", {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          origin: window.location.origin,
        },
        body: new URLSearchParams({
          email,
          csrfToken,
          callbackUrl: "/welcome",
        }),
      });

      if (res.ok) {
        setStatus("sent");
      } else {
        setStatus("error");
        setError("Failed to send magic link. Please try again.");
      }
    } catch {
      setStatus("error");
      setError("Network error. Please try again.");
    }
  }

  return (
    <div className="page">
      <div style={{ maxWidth: 400, margin: "0 auto" }}>
        <h1>Sign in</h1>
        <p>
          Enter your email address. We&rsquo;ll send you a magic link to sign
          in. No password required.
        </p>

        {status === "error" && (
          <div className="error-msg">{error}</div>
        )}

        {status !== "sent" ? (
          <form onSubmit={handleSubmit} className="card" style={{ padding: 24 }}>
            <div className="form-group">
              <label htmlFor="email">Email address</label>
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <button
              className="btn btn-primary"
              style={{ width: "100%" }}
              disabled={status === "sending"}
            >
              {status === "sending" ? "Sending…" : "Send magic link"}
            </button>
          </form>
        ) : (
          <div className="card" style={{ padding: 24, textAlign: "center" }}>
            <p style={{ color: "var(--success)", fontWeight: 600 }}>
              Magic link sent!
            </p>
            <p>Check your inbox and click the link to sign in.</p>
            <p>
              The link will take you to your onboarding page where you can add
              your API key, choose a template, and start your first run.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
