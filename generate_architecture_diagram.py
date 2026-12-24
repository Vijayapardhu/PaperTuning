"""Generate the Paper Orchestra architecture diagram with the house-style kit.

The diagram is a declarative column spec laid out by utils/diagram_layout.py
at the IEEE double-column width (7.16 in): canvas height, row heights and
font fitting follow from the content, text is measured by figure_qa, and
``save_spec`` writes a vector PDF plus ``architecture_diagram.png`` preview
next to the given path (the pipeline expects the PNG in its cwd).

Layout (columns separated by corridors, arrows only in corridors):
- Inputs column: raw materials, LLM models, Semantic Scholar, templates.
- Pipeline column: outline -> literature -> plotting -> section writing ->
  content refinement.
- Quality-gates column, bottom -> top after section writing: plagiarism,
  boilerplate, bibliography dedup, number consistency, fact check.
- Outputs column: final output, Streamlit UI, checkpoint/resume.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from utils.figure_style import DBL_W  # noqa: E402
from utils.diagram_layout import save_spec  # noqa: E402

OUT = "architecture_diagram.png"

ARCH_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "INPUTS",
            "items": [
                {"id": "materials", "row": 0, "role": "input",
                 "label": "Raw Materials\n(research idea +\nexperimental log)"},
                {"id": "models", "row": 1, "role": "process",
                 "label": "LLM Models\nNVIDIA nemotron\n+ Tokenharbour"},
                {"id": "scholar", "row": 2, "role": "process",
                 "label": "Semantic Scholar\nCitation Enrichment\n(1 req/sec)"},
                {"id": "templates", "row": 3, "role": "neutral",
                 "label": "LaTeX Templates\nCVPR / ICLR / IEEE"},
            ],
        },
        {
            "heading": "PIPELINE",
            "items": [
                {"id": "outline", "row": 0, "role": "process", "badge": 1,
                 "label": "Outline Generation"},
                {"id": "literature", "row": 1, "role": "process", "badge": 2,
                 "label": "Literature Review\n(citation verification)"},
                {"id": "plotting", "row": 2, "role": "process", "badge": 3,
                 "label": "Plotting\n(matplotlib code figures)"},
                {"id": "writing", "row": 3, "role": "process", "badge": 4,
                 "label": "Section Writing\n(LaTeX draft)"},
                {"id": "refine", "row": 4, "role": "input", "badge": 10,
                 "label": "Content Refinement\n(LaTeX compile)"},
            ],
        },
        {
            "heading": "QUALITY GATES",
            "items": [
                {"id": "fact", "row": 0, "role": "verify", "badge": 9,
                 "label": "Fact Check\n(claim verification)"},
                {"id": "numbers", "row": 1, "role": "verify", "badge": 8,
                 "label": "Number Consistency\n(text vs tables)"},
                {"id": "bib", "row": 2, "role": "verify", "badge": 7,
                 "label": "Bibliography\nDeduplication"},
                {"id": "boilerplate", "row": 3, "role": "verify", "badge": 6,
                 "label": "Boilerplate Check"},
                {"id": "plagiarism", "row": 4, "role": "verify", "badge": 5,
                 "label": "Plagiarism Check\n(auto-fix + rewrite)"},
            ],
        },
        {
            "heading": "OUTPUTS",
            "items": [
                {"id": "final", "row": 0, "role": "process",
                 "label": "Final Output\nPDF + LaTeX source\n+ reports"},
                {"id": "ui", "row": 1, "role": "input",
                 "label": "Streamlit Web UI\n(session / timeline / checks)"},
                {"id": "checkpoint", "row": 2, "role": "neutral",
                 "label": "Checkpoint / Resume\n(skip completed steps)"},
            ],
        },
    ],
    "edges": [
        {"from": "materials", "to": "outline"},
        {"from": "models", "to": "literature"},
        {"from": "scholar", "to": "literature"},
        {"from": "templates", "to": "writing"},
        {"from": "outline", "to": "literature"},
        {"from": "literature", "to": "plotting"},
        {"from": "plotting", "to": "writing"},
        {"from": "writing", "to": "refine"},
        {"from": "writing", "to": "plagiarism"},
        {"from": "plagiarism", "to": "boilerplate"},
        {"from": "boilerplate", "to": "bib"},
        {"from": "bib", "to": "numbers"},
        {"from": "numbers", "to": "fact"},
        {"from": "fact", "to": "refine", "style": "dashed",
         "label": "revision"},
        {"from": "fact", "to": "final", "label": "PASS"},
        {"from": "refine", "to": "checkpoint"},
        {"from": "ui", "to": "refine", "style": "dashed",
         "label": "UI drives pipeline"},
    ],
}


def build(out_path: str = OUT) -> str:
    return save_spec(ARCH_SPEC, out_path, width=DBL_W)


if __name__ == "__main__":
    print(f"Saved {build(OUT)}")
