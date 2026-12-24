export default function WelcomePage({
  searchParams,
}: {
  searchParams: { step?: string };
}) {
  const step = (searchParams.step ?? "key") as "key" | "template" | "run";

  return (
    <div className="page">
      <h1>Welcome to Paper Orchestra</h1>
      <p>
        Let&rsquo;s get you set up in three steps: add your API key, choose a
        template, and start your first run.
      </p>

      <div style={{ display: "flex", gap: 8, marginBottom: 32 }}>
        {["key", "template", "run"].map((s) => {
          const active = step === s;
          return (
            <div
              key={s}
              className={
                active
                  ? "px-4 py-2 rounded bg-primary text-white font-semibold"
                  : "px-4 py-2 rounded border border-border text-muted"
              }
            >
              {s === "key" ? "1. API key" : s === "template" ? "2. Template" : "3. First run"}
            </div>
          );
        })}
      </div>

      {step === "key" && (
        <div className="card" style={{ maxWidth: 500 }}>
          <h2>Step 1: Add your API key</h2>
          <p>
            Store a BYOK key for your inference provider. The key is encrypted
            at rest; only the last four characters are ever shown.
          </p>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", marginBottom: 16 }}>
            Use <a href="/account/byok">Account &rarr; API keys</a> to add or
            test your key. Come back here when you&rsquo;re ready.
          </p>
          <a href="/account/byok" className="btn btn-primary" style={{ width: "100%" }}>
            Go to API keys &rarr;
          </a>
        </div>
      )}

      {step === "template" && (
        <div className="card" style={{ maxWidth: 600 }}>
          <h2>Step 2: Choose a template</h2>
          <p>
            Pick a LaTeX template for your paper. All templates shown are
            compile-verified and enabled.
          </p>
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", marginBottom: 16 }}>
            Templates are managed by the admin. Browse the public gallery at{" "}
            <a href="/templates">/templates</a>.
          </p>
          <a href="/runs/new" className="btn btn-primary" style={{ width: "100%" }}>
            Go to new run &rarr;
          </a>
        </div>
      )}

      {step === "run" && (
        <div className="card" style={{ maxWidth: 500 }}>
          <h2>Step 3: Start your first run</h2>
          <p>
            Submit your research idea and experimental log to generate a paper.
          </p>
          <a href="/runs/new" className="btn btn-primary" style={{ width: "100%" }}>
            Start new run &rarr;
          </a>
          <p style={{ marginTop: 16, fontSize: "0.85rem", color: "var(--muted)" }}>
            You can always add more keys or change templates later at{" "}
            <a href="/account/byok">/account/byok</a>.
          </p>
        </div>
      )}
    </div>
  );
}
