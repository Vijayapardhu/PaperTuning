// Phase 1 e2e submit: POST /api/runs with the CVPR (TSAM) example inputs.
import fs from "node:fs";
import path from "node:path";

const BASE = process.env.BASE ?? "http://localhost:3000";
const token = process.env.PO_TOKEN;
if (!token) throw new Error("PO_TOKEN is required");

const example = JSON.parse(
  fs.readFileSync(path.resolve(process.cwd(), "..", "frontend", "examples", "cvpr_example.json"), "utf8"),
);

const form = new FormData();
form.append("topic", "TSAM: Temporal SAM Augmented with Multimodal Prompts for Referring Audio-Visual Segmentation");
form.append("idea_text", example.idea);
form.append("experimental_log_text", example.log);
form.append("template_id", "cvpr2025");
form.append("provider", "nvidia");

const res = await fetch(`${BASE}/api/runs`, {
  method: "POST",
  headers: { cookie: `po_session=${token}`, origin: BASE },
  body: form,
});
const body = await res.json();
console.log("status:", res.status);
console.log("body:", JSON.stringify(body));