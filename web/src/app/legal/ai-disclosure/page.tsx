export default function AIDisclosurePage() {
  return (
    <div className="page">
      <h1>AI-use disclosure</h1>
      <p><em>Last updated: December 14, 2026</em></p>

      <div className="card">
        <h2>1. AI-generated content</h2>
        <p>
          Papers generated through Paper Orchestra are produced in whole or in
          part by large language models accessed through your BYOK API key
          (NVIDIA, OpenAI, Gemini, or another provider you configure).
        </p>
      </div>

      <div className="card">
        <h2>2. Your responsibility</h2>
        <p>
          You are responsible for reviewing, verifying, and correcting any
          AI-generated content before submission. The service provides quality
          checks (plagiarism similarity, boilerplate detection, reference
          validation, fact-check confidence), but these checks are advisory and
          do not guarantee accuracy or acceptability by any venue.
        </p>
      </div>

      <div className="card">
        <h2>3. Venue policies</h2>
        <p>
          You are responsible for complying with the AI-use policies of the
          conference or journal where you submit your paper. Some venues
          require disclosure of AI assistance; others restrict or prohibit it.
          Paper Orchestra does not enforce venue-specific rules.
        </p>
      </div>

      <div className="card">
        <h2>4. Quality checks</h2>
        <p>
          Each run produces a quality report with pass/fail rows for:
        </p>
        <ul>
          <li>Plagiarism similarity (threshold configurable per template)</li>
          <li>Boilerplate detection</li>
          <li>Reference validation</li>
          <li>Numerical consistency</li>
          <li>Fact-check confidence</li>
          <li>Unverified claims list</li>
        </ul>
        <p>
          Review the report at <code>/runs/[id]/report</code> before submitting
          your paper anywhere.
        </p>
      </div>

      <div className="card">
        <h2>5. Template rules</h2>
        <p>
          Some templates require anonymization or have specific AI-disclosure
          requirements. The template detail page at
          <code>/templates/[id]</code> lists the rules for each template.
        </p>
      </div>

      <div className="card">
        <h2>6. No guarantee of acceptance</h2>
        <p>
          Using Paper Orchestra does not guarantee that your paper will be
          accepted by any conference or journal. The quality of the output
          depends on your inputs, your chosen model, and the template.
        </p>
      </div>
    </div>
  );
}
