export default function PrivacyPage() {
  return (
    <div className="page">
      <h1>Privacy Policy</h1>
      <p><em>Last updated: December 14, 2026</em></p>

      <div className="card">
        <h2>1. Information we collect</h2>
        <ul>
          <li>Account information: email address, name (optional), role, status.</li>
          <li>BYOK keys: encrypted ciphertext and last four characters only. Plaintext keys are never stored.</li>
          <li>Run inputs: topic, idea text or file, experimental log text or file, figures (uploads). Stored under runs/{"<runId>"}/inputs/.</li>
          <li>Run outputs: generated papers, quality reports, artifacts.</li>
          <li>Usage data: credits consumed, run statuses, timestamps.</li>
        </ul>
      </div>

      <div className="card">
        <h2>2. How we use your information</h2>
        <ul>
          <li>To run the Paper Orchestra pipeline and generate papers.</li>
          <li>To bill you for paid plans via Razorpay.</li>
          <li>To authenticate your session and enforce rate limits.</li>
          <li>To provide quality reports and downloadable artifacts.</li>
        </ul>
      </div>

      <div className="card">
        <h2>3. Data storage</h2>
        <ul>
          <li>All data is stored in a PostgreSQL database you control.</li>
          <li>Uploaded files are stored on the server filesystem under runs/{"<runId>"}/.</li>
          <li>API keys are encrypted at rest using AES-256-GCM with a server-side key.</li>
        </ul>
      </div>

      <div className="card">
        <h2>4. Data sharing</h2>
        <p>
          We do not sell or share your data with third parties, except:
        </p>
        <ul>
          <li>Razorpay, for payment processing of paid subscriptions.</li>
          <li>Your chosen inference provider (NVIDIA, OpenAI, Gemini, etc.), when you submit a run using your BYOK key.</li>
        </ul>
      </div>

      <div className="card">
        <h2>5. Account closure and data deletion</h2>
        <p>
          When you close your account:
        </p>
        <ul>
          <li>Your email is replaced with an irreversible hash (tombstone).</li>
          <li>Your run inputs and outputs are scrubbed (set to empty).</li>
          <li>Your BYOK keys are deleted.</li>
          <li>Your Razorpay subscription is cancelled.</li>
          <li>Billing metadata and the usage ledger are retained for financial and audit purposes.</li>
        </ul>
        <p>
          To request deletion of all your data, go to{" "}
          <a href="/account/data">/account/data</a> or close your account at{" "}
          <a href="/account">/account</a>.
        </p>
      </div>

      <div className="card">
        <h2>6. Cookies</h2>
        <p>
          We use a single session cookie (<code>po_session</code>) for
          authentication. It is HttpOnly, Secure, and SameSite=Lax. It contains
          only a session identifier hash — no personal data.
        </p>
      </div>

      <div className="card">
        <h2>7. Changes to this policy</h2>
        <p>
          We may update this policy. Continued use of the service constitutes
          acceptance of the updated policy.
        </p>
      </div>
    </div>
  );
}
