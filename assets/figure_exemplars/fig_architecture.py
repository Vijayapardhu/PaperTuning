"""Exemplar (double column): reference architecture, 7.16 in wide.

House style: exact column width, five-tone semantic fills, near-black ink,
0.7 pt strokes, no in-figure title, text fitted inside its box, vector PDF.
"""
from utils.figure_style import (
    AMBER, BLUE, DBL_W, GREEN, GREY, INK, RED,
    arrow, box, canvas, label, save,
)


def build(out_path: str) -> str:
    fig, ax = canvas(DBL_W, 2.85)

    box(ax, 2.35, 2.40, 2.10, 0.36, "user task brief", fc=GREY, weight="bold")
    box(ax, 0.12, 1.70, 5.36, 0.56,
        "orchestrator\ntask-graph builder  \u00b7  scheduler  \u00b7  agent router  \u00b7  budget control",
        fc=BLUE, fs=6.8)

    agents = [
        ("retriever\nsearch, tools", GREEN),
        ("planner\ndecomposition", GREEN),
        ("executor\nacting, code", GREEN),
        ("verifier\ncritique, tests", AMBER),
        ("reporter\nsynthesis", GREEN),
    ]
    w, gap, x0 = 0.98, 0.115, 0.12
    centers = []
    for i, (txt, fc) in enumerate(agents):
        x = x0 + i * (w + gap)
        box(ax, x, 0.94, w, 0.56, txt, fc=fc, fs=6.2)
        centers.append(x + w / 2.0)

    box(ax, 0.12, 0.10, 5.36, 0.56,
        "shared context store\ntask state \u00b7 retrieved evidence \u00b7 artifacts \u00b7 episodic memory \u00b7 audit log",
        fc=GREY, fs=6.5)

    box(ax, 5.66, 1.05, 1.38, 1.65,
        "LLM gateway\n\nprovider\nabstraction\n\nGPT \u00b7 Gemini\nopen-weight\nmodels",
        fc=RED, fs=6.0)

    arrow(ax, (3.40, 2.40), (3.40, 2.26))
    for cx in centers:
        arrow(ax, (cx, 1.70), (cx, 1.50))
        arrow(ax, (cx, 0.94), (cx, 0.66))
    arrow(ax, (5.48, 2.00), (5.66, 2.22), style="<|-|>", ls=(0, (3, 2)))
    arrow(ax, (5.48, 1.20), (5.66, 1.20), style="<|-|>", ls=(0, (3, 2)))
    return save(fig, out_path)


if __name__ == "__main__":
    print(build("figures/fig1_architecture.pdf"))
