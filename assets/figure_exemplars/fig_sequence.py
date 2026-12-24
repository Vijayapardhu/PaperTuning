"""Exemplar (single column): message sequence, 3.5 in wide.

Dashed vertical lines are agent lifetimes; the dashed arrow is the revision
loop. Labels sit above their arrows so nothing collides.
"""
from utils.figure_style import AMBER, BLUE, COL_W, INK, arrow, box, canvas, label, save


def build(out_path: str) -> str:
    fig, ax = canvas(COL_W, 3.15)

    actors = ["User", "Orchestrator", "Planner", "Executor", "Verifier"]
    xs = [0.42, 1.09, 1.76, 2.43, 3.10]
    for x, name in zip(xs, actors):
        box(ax, x - 0.31, 2.85, 0.62, 0.24, name,
            fc=AMBER if name == "Verifier" else BLUE, fs=5.4)
        ax.plot([x, x], [0.36, 2.85], color="#8a8a8a", lw=0.5,
                ls=(0, (2, 2)), zorder=0)

    steps = [
        (0, 1, 2.62, "task brief", "-"),
        (1, 2, 2.39, "decompose", "-"),
        (2, 1, 2.16, "task graph", "-"),
        (1, 3, 1.93, "dispatch", "-"),
        (3, 1, 1.70, "evidence, draft", "-"),
        (1, 4, 1.47, "request check", "-"),
        (4, 3, 1.24, "revise", (0, (3, 2))),
        (3, 4, 1.01, "revised draft", "-"),
        (4, 1, 0.78, "verdict", "-"),
        (1, 0, 0.55, "result, trace", "-"),
    ]
    for a, b, y, text, ls in steps:
        x1, x2 = xs[a], xs[b]
        arrow(ax, (x1, y), (x2, y), ls=ls)
        label(ax, (x1 + x2) / 2.0, y + 0.045, text, fs=5.5, va="bottom")

    label(ax, 0.02, 0.04,
          "Dashed vertical lines are agent lifetimes; the dashed\n"
          "arrow is the revision loop that repeats until acceptance.",
          fs=5.4, ha="left", va="bottom", style="italic")
    return save(fig, out_path)


if __name__ == "__main__":
    print(build("figures/fig2_sequence.pdf"))
