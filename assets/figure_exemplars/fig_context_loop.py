"""Exemplar (single column): context-aware execution loop, 3.5 in wide.

The failure edge returns from the decision diamond to the generating step
instead of aborting the run.
"""
from utils.figure_style import (
    AMBER, BLUE, COL_W, GREEN, GREY, INK,
    arrow, box, canvas, label, save,
)
from matplotlib.patches import Polygon


def build(out_path: str) -> str:
    fig, ax = canvas(COL_W, 3.40)

    x, w, h = 0.78, 1.94, 0.28
    box(ax, x, 3.04, w, h, "assemble context window", fc=GREY, fs=6.4)
    box(ax, x, 2.59, w, h, "select agent and role", fc=BLUE, fs=6.4)
    box(ax, x, 2.14, w, h, "generate action / message", fc=GREEN, fs=6.4)
    box(ax, x, 1.69, w, h, "execute tool or edit artifact", fc=GREEN, fs=6.4)

    ax.add_patch(Polygon([[1.75, 1.58], [2.43, 1.26], [1.75, 0.94], [1.07, 1.26]],
                         closed=True, fill=False, lw=0.7, edgecolor=INK, zorder=2))
    label(ax, 1.75, 1.26, "verification\npassed?", fs=6.2)

    box(ax, x, 0.54, w, h, "update memory and task state", fc=GREY, fs=6.4)
    box(ax, x, 0.10, w, h, "advance task graph / finish", fc=AMBER, fs=6.4)

    for y_top, y_bot in ((3.04, 2.87), (2.59, 2.42), (2.14, 1.97)):
        arrow(ax, (1.75, y_top), (1.75, y_bot))
    arrow(ax, (1.75, 1.69), (1.75, 1.58))
    arrow(ax, (1.75, 0.94), (1.75, 0.82))
    label(ax, 1.82, 0.88, "yes", fs=5.8, ha="left")
    arrow(ax, (1.75, 0.54), (1.75, 0.38))
    label(ax, 1.82, 0.46, "next subtask", fs=5.8, ha="left")

    # failure loop: decision -> generate
    ax.plot([1.07, 0.18, 0.18], [1.26, 1.26, 2.28], color=INK, lw=0.7, zorder=1)
    arrow(ax, (0.18, 2.28), (0.78, 2.28))
    label(ax, 0.105, 1.78, "no: repair with critique", fs=5.5, rotation=90)
    return save(fig, out_path)


if __name__ == "__main__":
    print(build("figures/fig3_context_loop.pdf"))
