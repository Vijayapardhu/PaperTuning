export default function PricingPage() {
  return (
    <div className="page">
      <h1>Pricing</h1>
      <p>
        Choose a plan that fits your research needs. Free tier includes 3 runs
        per month; paid plans require a Razorpay subscription and your own BYOK
        API key.
      </p>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 24, marginBottom: 48 }}>
        <div className="plan-card">
          <div className="plan-name">Free</div>
          <div className="plan-price">$0<span style={{ fontSize: "1rem", fontWeight: 400, color: "var(--muted)" }}> /mo</span></div>
          <p style={{ color: "var(--muted)", marginBottom: 20 }}>3 runs per month. Ideal for trying out the pipeline.</p>
          <ul className="plan-features">
            <li>3 runs per month</li>
            <li>All templates</li>
            <li>BYOK API key support</li>
            <li>Quality reports</li>
            <li>Download artifacts</li>
          </ul>
        </div>
        <div className="plan-card featured">
          <div className="plan-name">Pro</div>
          <div className="plan-price">$19<span style={{ fontSize: "1rem", fontWeight: 400, color: "var(--muted)" }}> /mo</span></div>
          <p style={{ color: "var(--muted)", marginBottom: 20 }}>60 runs per month. For active researchers.</p>
          <ul className="plan-features">
            <li>60 runs per month</li>
            <li>All templates</li>
            <li>BYOK API key support</li>
            <li>Quality reports</li>
            <li>Download artifacts</li>
            <li>Priority queue</li>
          </ul>
          <button className="btn btn-primary" style={{ width: "100%" }} disabled>
            Subscribe via Razorpay
          </button>
          <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 12 }}>
            Razorpay integration coming soon. Contact us to enable.
          </p>
        </div>
        <div className="plan-card">
          <div className="plan-name">Team</div>
          <div className="plan-price">Contact us</div>
          <p style={{ color: "var(--muted)", marginBottom: 20 }}>(Coming soon)</p>
          <ul className="plan-features">
            <li>Shared team runs</li>
            <li>Seat-based billing</li>
            <li>Admin controls</li>
            <li>Audit log</li>
          </ul>
        </div>
      </div>

      <div className="card">
        <h2>How billing works</h2>
        <ul>
          <li>
            Each run consumes one credit. Credits reset monthly on the first day
            of the calendar month (UTC).
          </li>
          <li>
            Free plan users can start runs without a Razorpay subscription, but
            still need their own BYOK API key.
          </li>
          <li>
            Pro plan requires an active Razorpay subscription. Cancel anytime —
            your subscription runs through the current period end.
          </li>
          <li>
            If a run fails due to a platform error, your credit is refunded.
            User input errors are not refunded.
          </li>
          <li>
            View your full credit history at{" "}
            <a href="/account/ledger">/account/ledger</a>.
          </li>
        </ul>
      </div>
    </div>
  );
}
