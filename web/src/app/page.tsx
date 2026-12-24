"use client";

import { useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  FileText,
  Microscope,
  Rocket,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

function IconBox({ icon: IconC }: { icon: typeof Rocket }) {
  return (
    <span className="icon-box">
      <IconC size={20} />
    </span>
  );
}

export default function LandingPage() {
  const [waitlist, setWaitlist] = useState<{
    status: "idle" | "submitting" | "done" | "error";
    message: string;
  }>({ status: "idle", message: "" });

  async function handleJoin(event: React.FormEvent) {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const input = form.elements.namedItem("email") as HTMLInputElement | null;
    const email = input?.value.trim() ?? "";
    setWaitlist({ status: "submitting", message: "" });

    try {
      const res = await fetch("/api/waitlist", {
        method: "POST",
        headers: { "content-type": "application/json", origin: window.location.origin },
        body: JSON.stringify({ email, source: "landing" }),
      });
      const body = (await res.json().catch(() => ({}))) as {
        ok?: boolean;
        alreadyOnList?: boolean;
        error?: { message?: string };
      };
      if (!res.ok) {
        setWaitlist({
          status: "error",
          message: body.error?.message || `Failed (${res.status})`,
        });
        return;
      }
      if (body.alreadyOnList) {
        setWaitlist({
          status: "done",
          message: "You are already on the list — we will be in touch.",
        });
        return;
      }
      setWaitlist({
        status: "done",
        message: "You are on the list. We will email you when Paper Orchestra opens.",
      });
      if (input) input.value = "";
    } catch {
      setWaitlist({
        status: "error",
        message: "Could not reach the server. Try again later.",
      });
    }
  }

  return (
    <div className="page">
      {/* Masthead */}
      <header className="masthead">
        <div className="masthead-left">
          <IconBox icon={Sparkles} />
          <a href="/" className="brand">
            Paper Orchestra
          </a>
        </div>
        <nav className="masthead-right">
          <a href="#how" className="nav-link">
            How it works
          </a>
          <a href="#waitlist" className="nav-link">
            Waitlist
          </a>
          <a href="/signin" className="btn btn-primary">
            Sign in
          </a>
        </nav>
      </header>

      {/* Hero — dark */}
      <section className="section section-dark hero-section">
        <div className="container hero-container">
          <div className="hero-icon-wrap">
            <IconBox icon={Rocket} />
          </div>
          <h1 className="hero-title">
            <span className="text-gradient">Write research papers.</span>
          </h1>
          <p className="hero-sub">
            Bring your own API keys, choose a vetted LaTeX template, and run the
            Paper Orchestra writing pipeline on your terms. Your data, your
            keys, your account.
          </p>
          <div className="hero-actions">
            <a href="/signin" className="btn btn-gradient">
              Get started
            </a>
            <a href="#waitlist" className="btn btn-ghost">
              Join waitlist
            </a>
          </div>
          <div className="stat-row">
            <div className="stat-card">
              <div className="stat-value">6</div>
              <div className="stat-label">Quality gates</div>
            </div>
            <div className="stat-card">
              <div className="stat-value">∞</div>
              <div className="stat-label">BYOK providers</div>
            </div>
            <div className="stat-card">
              <div className="stat-value">0</div>
              <div className="stat-label">Server keys stored</div>
            </div>
          </div>
        </div>
      </section>

      {/* What it does */}
      <section className="section section-alt" id="how">
        <div className="container">
          <div style={{ maxWidth: 760, margin: "0 auto", textAlign: "center" }}>
            <h2 className="section-head">What it does</h2>
            <p className="section-desc">
              Paper Orchestra turns a research idea and experimental log into a
              conference-ready LaTeX paper. It discovers and enriches candidate
              literature, writes introduction and related-work sections, runs
              plagiarism, fact-check, number-consistency, reference and boilerplate
              gates, and compiles a final PDF — all under your own BYOK LLM key,
              with a live credit ledger and a user-facing progress feed.
            </p>
          </div>
          <div className="feature-grid">
            <div className="feature-card-2 animate-fade-in animate-delay-1 lift">
              <div className="feature-icon-wrap">
                <Microscope size={18} />
              </div>
              <div className="feature-title">Literature discovery</div>
              <div className="feature-body">
                Multi-source literature search across arXiv, Crossref and more,
                with enrichment and citation verification.
              </div>
            </div>
            <div className="feature-card-2 animate-fade-in animate-delay-2 lift">
              <div className="feature-icon-wrap">
                <FileText size={18} />
              </div>
              <div className="feature-title">Automated writing</div>
              <div className="feature-body">
                Outline, introduction and related-work sections drafted from your
                idea and experimental log.
              </div>
            </div>
            <div className="feature-card-2 animate-fade-in animate-delay-3 lift">
              <div className="feature-icon-wrap">
                <CheckCircle2 size={18} />
              </div>
              <div className="feature-title">Quality gates</div>
              <div className="feature-body">
                Plagiarism, boilerplate, references, fact check, number
                consistency and PDF audit — every gate must pass.
              </div>
            </div>
            <div className="feature-card-2 animate-fade-in animate-delay-4 lift">
              <div className="feature-icon-wrap">
                <ShieldCheck size={18} />
              </div>
              <div className="feature-title">Your key, your data</div>
              <div className="feature-body">
                BYOK keys are encrypted at rest with AES-256-GCM. Plaintext keys
                are never logged, stored or returned to the client.
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* How it works */}
      <section className="section">
        <div className="container">
          <div className="step-header">
            <IconBox icon={BookOpen} />
            <h2 className="section-head" style={{ margin: 0 }}>How it works</h2>
          </div>
          <div className="step-grid">
            <div className="step-card">
              <div className="step-number">1</div>
              <div className="detail-label">Add your key</div>
              <div className="detail-body">
                Store a BYOK key for your inference provider in account settings.
                Only the last four characters are ever shown.
              </div>
            </div>
            <div className="step-card">
              <div className="step-number">2</div>
              <div className="detail-label">Choose a template</div>
              <div className="detail-body">
                Pick a compile-verified LaTeX template for CVPR, ICML, NeurIPS,
                ACL and more.
              </div>
            </div>
            <div className="step-card">
              <div className="step-number">3</div>
              <div className="detail-label">Start a run</div>
              <div className="detail-body">
                Submit your idea and experimental log, then watch the pipeline
                write your paper via live SSE updates.
              </div>
            </div>
            <div className="step-card">
              <div className="step-number">4</div>
              <div className="detail-label">Review and download</div>
              <div className="detail-body">
                Quality gates pass, then download PDF, .tex, .bib and the
                quality report.
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Waiting list */}
      <section className="section section-alt" id="waitlist">
        <div className="waitlist-card-2">
          <h2 className="waitlist-title-2">Waiting list</h2>
          <p className="waitlist-desc-2">
            Launching soon. Leave your email and we will let you know when you
            can start your first run.
          </p>
          <form onSubmit={handleJoin} className="waitlist-form">
            <input
              name="email"
              type="email"
              placeholder="you@example.com"
              required
              autoComplete="email"
              className="waitlist-input-2"
            />
            <button
              type="submit"
              disabled={waitlist.status === "submitting"}
              className="btn btn-gradient-lg"
            >
              {waitlist.status === "submitting" ? "Joining…" : "Join waiting list"}
            </button>
            {waitlist.status !== "idle" && (
              <p className={
                waitlist.status === "error"
                  ? "waitlist-msg-error"
                  : waitlist.status === "done"
                    ? "waitlist-msg-success"
                    : "waitlist-msg-muted"
              }>
                {waitlist.message}
              </p>
            )}
          </form>
        </div>
      </section>

      {/* Colophon */}
      <section className="colophon">
        <p className="colophon-p colophon-head">Colophon</p>
        <p className="colophon-p">
          Paper Orchestra &middot; Research paper writing pipeline &middot;
          Built with Next.js, FastAPI, Postgres, Drizzle, and React.
        </p>
        <p className="colophon-p">
          BYOK keys are encrypted with AES-256-GCM using a server-side master
          key. Plaintext keys are never logged, stored, or returned to the
          client. All state-changing routes require an Origin check.
        </p>
      </section>
    </div>
  );
}
