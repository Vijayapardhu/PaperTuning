"""Accuracy audit: Mistral image generation vs ground truth, for every figure type.

Generates one image per figure type used by this repo's plotting/documentation:

Paper figures (TSAM run, ground truth from
runs/7ef0c142-.../final_refined_paper.tex tables):
  1. tsam_main_results           grouped bar, Seen/Unseen Jaccard, 8 methods
  2. tsam_ablation               bar, Mix(S+U) Jaccard, 10 settings
  3. tsam_hyperparameter         lines, Mix J vs k=3/5/7 and M=2/4/6
  4. tsam_framework_overview     diagram, TSAM architecture boxes
  5. tsam_qualitative            diagram, Seen/Unseen/Null mask comparison grid

Repo documentation graphics:
  6. repo_architecture_diagram   Paper Orchestra pipeline boxes
                                 (labels from generate_architecture_diagram.py)
  7. repo_main_results           grouped bar, Seen/Unseen Jaccard, 8 methods
  8. repo_accuracy_vs_cost       scatter, accuracy vs cost (declared audit data)
  9. repo_token_retention        bar, token retention per pipeline stage
                                 (declared audit data)

The manifest (prompt + expected numbers/labels) is written BEFORE generation.
After generation, RapidOCR extracts all text from each image and every expected
number/label is checked verbatim. Results land in mistral_figure_audit/
(manifest.json, results.json, REPORT.md, <slug>.jpg).

Usage:
    python mistral_figure_accuracy_audit.py [--only slug,slug] [--skip-ocr]

Requires MISTRAL_API_KEY in environment or .env (never printed).
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "mistral_figure_audit"

MAIN_METHODS = [
    ("AVSBench", 23.20, 32.36),
    ("AVSegFormer", 33.47, 36.05),
    ("GAVS", 28.93, 29.82),
    ("SAMA", 39.22, 47.50),
    ("ReferFormer", 31.31, 30.40),
    ("R2-VOS", 25.01, 27.93),
    ("EEMC", 34.20, 49.54),
    ("TSAM", 43.43, 54.58),
]


def main_results_prompt(title: str) -> str:
    lines = "\n".join(
        f"- {name}: Seen Jaccard {seen:.2f}, Unseen Jaccard {unseen:.2f}"
        for name, seen, unseen in MAIN_METHODS
    )
    return (
        f"Generate a clean scientific grouped bar chart image titled '{title}' "
        "on a white background with readable black text. The x-axis lists 8 methods, "
        "the y-axis is 'Jaccard J (%)' from 0 to 60. Each method has two bars: "
        "blue for Seen and orange for Unseen, with a legend. Print the exact value "
        f"as a label on top of every bar. Use exactly these values:\n{lines}\n"
        "Highlight TSAM with a star marker as the best method."
    )


FIGURES = [
    {
        "slug": "tsam_main_results",
        "source": "paper: fig_main_results_comparison (tab:main_results)",
        "kind": "plot",
        "prompt": main_results_prompt(
            "Quantitative Comparison on Ref-AVS Benchmark"
        ),
        "expected_numbers": [
            f"{v:.2f}" for _, s, u in MAIN_METHODS for v in (s, u)
        ],
        "expected_labels": [n for n, _, _ in MAIN_METHODS] + ["Seen", "Unseen"],
    },
    {
        "slug": "tsam_ablation",
        "source": "paper: fig_ablation_study_components (tab:ablation)",
        "kind": "plot",
        "prompt": (
            "Generate a clean scientific bar chart image titled "
            "'Ablation Study of TSAM Components' on a white background with "
            "readable black text. The y-axis is 'Mix(S+U) Jaccard J (%)' from 0 "
            "to 60. One vertical bar per setting below, in this order, with the "
            "exact value printed on top of each bar:\n"
            "- TSAM Full: 49.01\n- TB: 41.77\n- TMFL: 42.95\n- DPM: 45.91\n"
            "- SPM: 46.40\n- SPM-DPM: 41.59\n- CM(a+v): 45.59\n- CM(v): 46.97\n"
            "- AM: 41.96\n- L-IoU: 40.22\n"
            "Color the TSAM Full bar dark blue and all ablation bars gray."
        ),
        "expected_numbers": [
            "49.01", "41.77", "42.95", "45.91", "46.40",
            "41.59", "45.59", "46.97", "41.96", "40.22",
        ],
        "expected_labels": ["TB", "TMFL", "DPM", "SPM", "AM"],
    },
    {
        "slug": "tsam_hyperparameter",
        "source": "paper: fig_hyperparameter_sensitivity (tab:hyperparam)",
        "kind": "plot",
        "prompt": (
            "Generate a clean scientific line chart image titled "
            "'Hyperparameter Sensitivity Analysis' with two side-by-side panels "
            "on a white background with readable black text. Left panel: x-axis "
            "'Audio queries k' with points k=3 (47.01), k=5 (49.01), k=7 (45.10); "
            "y-axis 'Mix(S+U) Jaccard (%)' from 40 to 52. Right panel: x-axis "
            "'Temporal depth M' with points M=2 (47.76), M=4 (49.01), M=6 (46.57); "
            "same y-axis. Print the exact value next to every point and mark "
            "k=5 and M=4 as optimal with a star."
        ),
        "expected_numbers": ["47.01", "49.01", "45.10", "47.76", "46.57"],
        "expected_labels": ["k=3", "k=5", "k=7", "M=2", "M=4", "M=6"],
    },
    {
        "slug": "tsam_framework_overview",
        "source": "paper: fig_framework_overview (TSAM architecture diagram)",
        "kind": "diagram",
        "prompt": (
            "Generate a clean scientific architecture diagram image titled "
            "'TSAM Framework Overview' on a white background with readable text. "
            "Show a left-to-right flowchart with labeled boxes connected by "
            "arrows: 'Input Video Audio Text', then a large box 'Frozen SAM "
            "ViT-B Backbone', a box 'Temporal Branch M=4', a box 'Cached Memory', "
            "a box 'Sparse Prompting Module SPM', a box 'Dense Prompting Module "
            "DPM', a box 'Temporal Modality Fusion Layer', a box 'Adapter Module', "
            "a box 'Mask Decoder', and finally 'Segmentation Mask Output'. "
            "Use blue boxes with black text."
        ),
        "expected_numbers": [],
        "expected_labels": [
            "SAM", "Temporal Branch", "Cached Memory", "Sparse",
            "Dense", "Modality Fusion", "Adapter", "Mask Decoder", "Segmentation Mask",
        ],
    },
    {
        "slug": "tsam_qualitative",
        "source": "paper: fig_qualitative_segmentation_examples",
        "kind": "diagram",
        "prompt": (
            "Generate a clean scientific figure image titled 'Qualitative "
            "Segmentation Results' on a white background with readable text. "
            "Show a grid of video segmentation example panels: 3 rows labeled "
            "'Seen', 'Unseen', 'Null' on the left, and 5 columns labeled "
            "'Input', 'Ground Truth', 'EEMC', 'SAMA', 'TSAM' on top. Each panel "
            "shows a scene photo with a colored segmentation mask overlay; the "
            "Null row shows empty masks. Label every row and column header exactly."
        ),
        "expected_numbers": [],
        "expected_labels": [
            "Seen", "Unseen", "Null", "Input", "Ground Truth", "EEMC", "SAMA", "TSAM",
        ],
    },
    {
        "slug": "repo_architecture_diagram",
        "source": "repo doc: generate_architecture_diagram.py box labels",
        "kind": "diagram",
        "prompt": (
            "Generate a clean software architecture diagram image titled "
            "'Paper Orchestra Pipeline Architecture' on a white background with "
            "readable text. Show a left-to-right flowchart of labeled boxes "
            "connected by arrows in this order: 'Raw Materials', 'Outline "
            "Generation', 'Literature Review', 'Plotting', 'Section Writing', "
            "'Plagiarism Check', 'Fact Check', 'Content Refinement', 'Final "
            "Output PDF'. Add side boxes labeled 'Semantic Scholar' and "
            "'Streamlit Web UI'. Use blue boxes with black text."
        ),
        "expected_numbers": [],
        "expected_labels": [
            "Raw Materials", "Outline Generation", "Literature Review",
            "Plotting", "Section Writing", "Plagiarism Check", "Fact Check",
            "Content Refinement", "Final Output",
        ],
    },
    {
        "slug": "repo_main_results",
        "source": "repo doc: main_results.svg (same tab:main_results data)",
        "kind": "plot",
        "prompt": main_results_prompt("Main Results"),
        "expected_numbers": [
            f"{v:.2f}" for _, s, u in MAIN_METHODS for v in (s, u)
        ],
        "expected_labels": [n for n, _, _ in MAIN_METHODS] + ["Seen", "Unseen"],
    },
    {
        "slug": "repo_accuracy_vs_cost",
        "source": "repo doc: main_results_accuracy_vs_cost.svg (declared audit data)",
        "kind": "plot",
        "prompt": (
            "Generate a clean scientific scatter plot image titled 'Accuracy "
            "vs Cost' on a white background with readable black text. X-axis: "
            "'Cost ($)' from 0 to 4. Y-axis: 'Accuracy - Unseen Jaccard (%)' "
            "from 30 to 58. Plot exactly these labeled points, with the method "
            "name and its accuracy value printed next to each point:\n"
            "- TSAM: cost 2.1, accuracy 54.58\n- EEMC: cost 3.4, accuracy 49.54\n"
            "- SAMA: cost 1.8, accuracy 47.50\n- AVSegFormer: cost 1.2, accuracy 36.05\n"
            "- AVSBench: cost 0.9, accuracy 32.36\n"
            "Mark TSAM with a star."
        ),
        "expected_numbers": ["54.58", "49.54", "47.50", "36.05", "32.36"],
        "expected_labels": ["TSAM", "EEMC", "SAMA", "AVSegFormer", "AVSBench", "Cost"],
    },
    {
        "slug": "repo_token_retention",
        "source": "repo doc: token_retention_diagram.svg (declared audit data)",
        "kind": "diagram",
        "prompt": (
            "Generate a clean scientific bar chart image titled 'Token "
            "Retention Across Pipeline Stages' on a white background with "
            "readable black text. Y-axis: 'Retained tokens (%)' from 0 to 100. "
            "One vertical bar per stage below, in this order, with the exact "
            "percentage printed on top of each bar:\n"
            "- Input: 100\n- Outline: 92\n- Literature: 85\n- Plotting: 78\n"
            "- Section Writing: 88\n- Content Refinement: 95\n"
            "Use blue bars."
        ),
        "expected_numbers": ["100", "92", "85", "78", "88", "95"],
        "expected_labels": [
            "Input", "Outline", "Literature", "Plotting",
            "Section Writing", "Content Refinement",
        ],
    },
]


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "", text.lower())


def number_found(expected: str, ocr_joined: str) -> bool:
    try:
        want = float(expected)
    except ValueError:
        return expected in ocr_joined.replace(",", "")
    # Numeric equality: "23.2" in the image counts for GT "23.20", but a
    # hallucinated near-miss like 49.17 for GT 49.01 does not.
    for tok in re.findall(r"\d+(?:\.\d+)?", ocr_joined.replace(",", "")):
        try:
            if abs(float(tok) - want) < 1e-9:
                return True
        except ValueError:
            continue
    return False


def hallucinated_numbers(expected: list[str], ocr_joined: str) -> list[str]:
    """Decimal numbers rendered in the image that match no expected value."""
    want = []
    for e in expected:
        try:
            want.append(float(e))
        except ValueError:
            pass
    found = []
    for tok in re.findall(r"\d+\.\d+", ocr_joined.replace(",", "")):
        v = float(tok)
        if all(abs(v - w) > 1e-9 for w in want) and tok not in found:
            found.append(tok)
    return found


def label_found(expected: str, ocr_norm: str) -> bool:
    # Short axis labels like "k=3" OCR as "k3"/"k=3" — normalized substring works.
    return norm(expected) in ocr_norm


def verdict(num_recall, label_recall) -> str:
    scores = [s for s in (num_recall, label_recall) if s is not None]
    worst = min(scores) if scores else 0.0
    # PASS needs every scored dimension strong; PARTIAL is the middle band.
    if worst >= 0.8:
        return "PASS"
    if worst >= 0.5 or (scores and sum(scores) / len(scores) >= 0.65):
        return "PARTIAL"
    return "FAIL"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="comma-separated slugs to run")
    ap.add_argument("--skip-ocr", action="store_true")
    args = ap.parse_args()

    from test_mistral_image_generation import (
        collect_image_urls,
        download_bytes,
        ext_for,
        is_tool_file,
    )
    import os

    import requests
    from dotenv import load_dotenv
    from mistralai.client import Mistral

    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not api_key:
        print("ERROR: MISTRAL_API_KEY not set in env or .env", file=sys.stderr)
        return 2

    selected = FIGURES
    if args.only:
        keep = {s.strip() for s in args.only.split(",")}
        selected = [f for f in FIGURES if f["slug"] in keep]

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = [
        {k: f[k] for k in ("slug", "source", "kind", "prompt",
                            "expected_numbers", "expected_labels")}
        for f in FIGURES
    ]
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(f"Manifest: {OUT / 'manifest.json'} ({len(selected)}/{len(FIGURES)} figures selected)")

    client = Mistral(api_key=api_key)
    engine = None if args.skip_ocr else __import__("rapidocr_onnxruntime").RapidOCR()

    # Merge with previous run results so a rate-limited partial run can be
    # resumed/completed without losing earlier figures.
    import time

    results_by_slug: dict[str, dict] = {}
    prev_path = OUT / "results.json"
    if prev_path.exists():
        try:
            for old in json.loads(prev_path.read_text(encoding="utf-8")):
                results_by_slug[old["slug"]] = old
        except Exception:
            pass

    def start_conversation_with_retry(prompt: str, attempts: int = 5):
        delay = 45
        for attempt in range(attempts):
            try:
                return client.beta.conversations.start(
                    model="mistral-medium-latest",
                    instructions="Use the image generation tool when you have to create images.",
                    tools=[{"type": "image_generation"}],
                    inputs=prompt,
                )
            except Exception as e:
                if "429" in str(e) and attempt < attempts - 1:
                    print(f"  rate limited (429), waiting {delay}s...")
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise

    results = []
    for fig in selected:
        slug = fig["slug"]
        print(f"\n=== {slug} ({fig['kind']}) ===")
        entry = {"slug": slug, "source": fig["source"], "kind": fig["kind"]}
        try:
            resp = start_conversation_with_retry(fig["prompt"])
            entry["conversation_id"] = resp.conversation_id
            usage = getattr(resp, "usage", None)
            entry["usage"] = (
                {"total_tokens": usage.total_tokens,
                 "connector_tokens": usage.connector_tokens,
                 "connectors": usage.connectors}
                if usage is not None else None
            )
            data = None
            for out in resp.outputs or []:
                content = getattr(out, "content", None)
                if isinstance(content, str):
                    continue
                for chunk in content or []:
                    if is_tool_file(chunk):
                        data = download_bytes(client, chunk.file_id)
            if data is None:
                for url in collect_image_urls(resp.outputs):
                    data = requests.get(url, timeout=120).content
                    break
            if not data:
                raise RuntimeError(f"no image in response: {resp.outputs!r}")
        except Exception as e:
            entry["error"] = f"{type(e).__name__}: {e}"
            print(f"ERROR generating {slug}: {entry['error']}")
            results_by_slug[slug] = entry
            continue

        path = OUT / f"{slug}.{ext_for(data, 'jpg')}"
        path.write_bytes(data)
        entry["image"] = str(path.relative_to(ROOT))
        entry["bytes"] = len(data)
        print(f"Saved {path.name} ({len(data)} bytes)")

        if engine is not None and path.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            ocr_res, _ = engine(str(path))
            texts = [t for _, t, _s in (ocr_res or [])]
            entry["ocr_texts"] = texts
            joined = " ".join(texts)
            joined_norm = norm(joined)
            nums = fig["expected_numbers"]
            labs = fig["expected_labels"]
            hit_nums = [n for n in nums if number_found(n, joined)]
            hit_labs = [l for l in labs if label_found(l, joined_norm)]
            entry["numbers_found"] = hit_nums
            entry["numbers_missing"] = [n for n in nums if n not in hit_nums]
            entry["labels_found"] = hit_labs
            entry["labels_missing"] = [l for l in labs if l not in hit_labs]
            entry["numbers_recall"] = (
                round(len(hit_nums) / len(nums), 3) if nums else None
            )
            entry["labels_recall"] = (
                round(len(hit_labs) / len(labs), 3) if labs else None
            )
            entry["hallucinated_numbers"] = hallucinated_numbers(nums, joined)
            entry["verdict"] = verdict(
                entry["numbers_recall"], entry["labels_recall"]
            )
            print(
                f"OCR: {len(texts)} text lines | numbers "
                f"{entry['numbers_recall']} labels {entry['labels_recall']} "
                f"-> {entry['verdict']}"
            )
            if entry["numbers_missing"]:
                print(f"  missing numbers: {entry['numbers_missing']}")
            if entry["labels_missing"]:
                print(f"  missing labels: {entry['labels_missing']}")
            if entry["hallucinated_numbers"]:
                print(f"  hallucinated numbers: {entry['hallucinated_numbers']}")
        results_by_slug[slug] = entry
        if slug != selected[-1]["slug"]:
            time.sleep(20)  # stay under the image_generation rate limit

    results = [results_by_slug[f["slug"]] for f in FIGURES if f["slug"] in results_by_slug]
    (OUT / "results.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )

    lines = [
        "# Mistral Image Generation Accuracy Audit",
        "",
        "Each figure type generated once via Mistral `image_generation` "
        "(agentless Beta Conversation, mistral-medium-latest), then OCR-checked "
        "with RapidOCR against the frozen ground-truth manifest "
        "(`manifest.json`, written before generation).",
        "",
        "| Figure | Kind | Numbers | Labels | Verdict |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['slug']} | {r['kind']} | ERROR | ERROR | FAIL |")
        elif "verdict" in r:
            lines.append(
                f"| {r['slug']} | {r['kind']} | {r['numbers_recall']} | "
                f"{r['labels_recall']} | {r['verdict']} |"
            )
        else:
            lines.append(f"| {r['slug']} | {r['kind']} | - | - | (no OCR) |")
    lines += ["", "## Missing items per figure", ""]
    for r in results:
        if "numbers_missing" in r and (r["numbers_missing"] or r["labels_missing"]):
            lines.append(
                f"- **{r['slug']}**: missing numbers {r['numbers_missing']}, "
                f"missing labels {r['labels_missing']}"
            )
        if r.get("hallucinated_numbers"):
            lines.append(
                f"- **{r['slug']}**: hallucinated numbers (in image, not in GT) "
                f"{r['hallucinated_numbers']}"
            )
        if "error" in r:
            lines.append(f"- **{r['slug']}**: generation error: {r['error']}")
    (OUT / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {OUT / 'REPORT.md'}")
    print(f"Results: {OUT / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
