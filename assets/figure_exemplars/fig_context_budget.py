"""Exemplar (single column): assembled-prompt composition, 3.5 in wide.

Segment widths are schematic (priority order, not measured proportions) --
never draw invented data, and say so in the caption.
"""
from utils.figure_style import AMBER, BLUE, COL_W, GREEN, GREY, INK, RED, box, canvas, label, save
from matplotlib.patches import FancyBboxPatch


def build(out_path: str) -> str:
    fig, ax = canvas(COL_W, 1.45)

    segs = [
        (0.00, 0.70, "role\ncontract", BLUE),
        (0.70, 0.77, "task\nstate", GREY),
        (1.47, 0.98, "retrieved\nevidence", GREEN),
        (2.45, 0.56, "recent\ndialogue", AMBER),
        (3.01, 0.49, "scratch\npad", RED),
    ]
    for x, w, text, fc in segs:
        ax.add_patch(FancyBboxPatch(
            (x, 0.70), w, 0.40,
            boxstyle="round,pad=0.0,rounding_size=0.04",
            linewidth=0.7, edgecolor=INK, facecolor=fc, zorder=2,
        ))
        label(ax, x + w / 2.0, 0.90, text, fs=5.4)

    label(ax, 1.75, 1.22, "assembled prompt", fs=6.2, weight="bold")
    ax.annotate("", xy=(3.50, 0.58), xytext=(0.0, 0.58),
                arrowprops=dict(arrowstyle="<|-|>", lw=0.6, color=INK))
    label(ax, 1.75, 0.48, "fixed context budget per call", fs=5.8,
          va="top", style="italic")
    return save(fig, out_path)


if __name__ == "__main__":
    print(build("figures/fig4_context_budget.pdf"))
