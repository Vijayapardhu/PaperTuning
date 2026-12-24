"""Polished repo documentation figures (code-generated, same style system
as generate_tsam_figures.py / generate_architecture_diagram.py).

Regenerates the three root SVG doc assets (previously path-rendered with no
generator in the repo):
- main_results.svg                grouped bars, real tab:main_results data
- main_results_accuracy_vs_cost.svg  scatter (PLACEHOLDER cost data, see below)
- token_retention_diagram.svg     retention bars (PLACEHOLDER data, see below)

Accuracy-vs-cost costs and token-retention percentages have no source data
anywhere in this repo (the old SVGs are opaque paths), so the values below
are declared placeholders in editable constants — replace with measured
values before publishing. Main-results values are exact (imported from
generate_tsam_figures.MAIN_RESULTS, transcribed from the TSAM tex tables).

Outputs: <name>.svg in repo root + preview PNG in diagrams/.
Usage: python generate_repo_doc_figures.py
"""

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from generate_tsam_figures import MAIN_RESULTS

try:
    from adjustText import adjust_text
except ImportError:  # fall back to manual offsets below
    adjust_text = None

ROOT = os.path.dirname(os.path.abspath(__file__))
PREVIEW_DIR = os.path.join(ROOT, "diagrams")

PRIMARY = "#2E4057"
SECONDARY = "#577590"
ACCENT = "#F4A261"
WARNING = "#FF6B6B"
GRAY = "#8D99AE"

TITLE_FS = 14

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Segoe UI Emoji", "Segoe UI Symbol"],
        "font.size": 11,
        "axes.titlesize": TITLE_FS,
        "axes.labelsize": 12,
        "xtick.labelsize": 10,
        "ytick.labelsize": 10,
        "legend.fontsize": 10,
        "figure.dpi": 300,
        "savefig.dpi": 300,
        "axes.edgecolor": "#333333",
        "axes.linewidth": 1.0,
    }
)

# --- Data -------------------------------------------------------------------

# PLACEHOLDER (no measured cost data in repo): (method, accuracy Unseen J %, cost $)
ACCURACY_VS_COST = [
    ("TSAM", 54.58, 2.1),
    ("EEMC", 49.54, 3.4),
    ("SAMA", 47.50, 1.8),
    ("AVSegFormer", 36.05, 1.2),
    ("AVSBench", 32.36, 0.9),
]

# PLACEHOLDER (no measured retention data in repo): (stage, retained %)
TOKEN_RETENTION = [
    ("Input", 100),
    ("Outline", 92),
    ("Literature", 85),
    ("Plotting", 78),
    ("Section Writing", 88),
    ("Content Refinement", 95),
]


def _despine(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def save(fig, name):
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    svg = os.path.join(ROOT, f"{name}.svg")
    png = os.path.join(PREVIEW_DIR, f"{name}.png")
    fig.savefig(svg, bbox_inches="tight", facecolor="white")
    fig.savefig(png, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved {svg} (+ preview {png})")
    return svg


def fig_main_results_doc():
    methods = [r[0] for r in MAIN_RESULTS]
    seen = [r[1] for r in MAIN_RESULTS]
    unseen = [r[3] for r in MAIN_RESULTS]
    x = np.arange(len(methods))
    w = 0.38
    fig, ax = plt.subplots(figsize=(10, 5.5))
    b1 = ax.bar(x - w / 2, seen, w, label="Seen J (%)", color=SECONDARY, edgecolor=PRIMARY)
    b2 = ax.bar(x + w / 2, unseen, w, label="Unseen J (%)", color=ACCENT, edgecolor=PRIMARY)
    for bars in (b1, b2):
        for bar in bars:
            ax.annotate(
                f"{bar.get_height():.2f}",
                (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                textcoords="offset points", xytext=(0, 2), ha="center", fontsize=8,
            )
    for bar in (b1[-1], b2[-1]):  # TSAM emphasis
        bar.set_linewidth(2.0)
    ax.annotate(
        "*", (x[-1] + w / 2, unseen[-1]), textcoords="offset points",
        xytext=(0, 14), ha="center", fontsize=16, color=WARNING, weight="bold",
    )
    ax.set_xticks(x)
    ax.set_xticklabels(methods, rotation=30, ha="right")
    ax.set_ylabel("Jaccard J (%)")
    # Dynamic headroom: value labels + star clear the tallest bar, and a
    # static upper-left legend sits in the empty headroom zone instead of
    # floating over the top-tier (rightmost) bars.
    ax.set_ylim(0, max(max(seen), max(unseen)) * 1.18)
    ax.set_title("Main Results — Ref-AVS Benchmark", fontweight="bold")
    ax.legend(loc="upper left", framealpha=0.9)
    ax.grid(axis="y", alpha=0.3)
    _despine(ax)
    return save(fig, "main_results")


def fig_accuracy_vs_cost():
    # Manual offsets are only the fallback when adjustText is unavailable;
    # normally adjust_text() repels labels from points/each other so labels
    # never need hand-tuned per-point (dx, dy).
    offsets = {
        "TSAM": (8, 6), "EEMC": (-56, 6), "SAMA": (8, -14),
        "AVSegFormer": (8, 4), "AVSBench": (8, -13),
    }
    fig, ax = plt.subplots(figsize=(9, 6))
    texts = []
    for name, acc, cost in ACCURACY_VS_COST:
        is_best = name == "TSAM"
        ax.scatter(
            cost, acc, s=320 if is_best else 170,
            marker="*" if is_best else "o",
            color=WARNING if is_best else SECONDARY,
            edgecolor=PRIMARY, linewidth=1.2, zorder=4,
        )
        if adjust_text is not None:
            # Start clear of the marker (label origin at the point would
            # let the marker clip the first glyph); adjust_text() then
            # repels labels from each other.
            texts.append(ax.text(
                cost + 0.07, acc + 0.45, f"{name} ({acc:.2f})", fontsize=10,
                weight="bold" if is_best else "normal",
                color=PRIMARY if is_best else "black",
            ))
        else:
            dx, dy = offsets.get(name, (8, 4))
            ax.annotate(
                f"{name} ({acc:.2f})", (cost, acc), textcoords="offset points",
                xytext=(dx, dy), fontsize=10,
                weight="bold" if is_best else "normal",
                color=PRIMARY if is_best else "black",
            )
    if adjust_text is not None:
        adjust_text(texts, arrowprops=dict(arrowstyle="-", color="#A0AEC0",
                                           lw=0.7))
    ax.set_xlabel("Cost ($ per paper)")
    ax.set_ylabel("Accuracy — Unseen Jaccard J (%)")
    costs = [c for _n, _a, c in ACCURACY_VS_COST]
    accs = [a for _n, a, _c in ACCURACY_VS_COST]
    span = max(accs) - min(accs)
    # ~15% headroom on both axes so repelled labels never touch borders.
    ax.set_xlim(0, max(costs) * 1.15)
    ax.set_ylim(min(accs) - 0.18 * span, max(accs) + 0.18 * span)
    ax.set_title("Accuracy vs Cost", fontweight="bold")
    ax.grid(alpha=0.3)
    _despine(ax)
    return save(fig, "main_results_accuracy_vs_cost")


def fig_token_retention():
    stages = [r[0] for r in TOKEN_RETENTION]
    values = [r[1] for r in TOKEN_RETENTION]
    colors = [PRIMARY] + [SECONDARY] * (len(values) - 1)
    fig, ax = plt.subplots(figsize=(9.5, 5.5))
    bars = ax.bar(stages, values, color=colors, edgecolor=PRIMARY)
    for bar, v in zip(bars, values):
        ax.annotate(
            f"{v}%", (bar.get_x() + bar.get_width() / 2, bar.get_height()),
            textcoords="offset points", xytext=(0, 2), ha="center", fontsize=10,
        )
    bars[0].set_linewidth(2.0)  # Input = 100% reference emphasis
    ax.set_ylabel("Retained tokens (%)")
    ax.set_ylim(0, max(values) * 1.15)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_title("Token Retention Across Pipeline Stages", fontweight="bold")
    plt.setp(ax.get_xticklabels(), rotation=18, ha="right")
    ax.grid(axis="y", alpha=0.3)
    _despine(ax)
    return save(fig, "token_retention_diagram")


def main():
    fig_main_results_doc()
    fig_accuracy_vs_cost()
    fig_token_retention()
    print(
        "WARNING: accuracy-vs-cost costs and token-retention percentages are "
        "placeholders (no source data in repo) — replace ACCURACY_VS_COST / "
        "TOKEN_RETENTION with measured values before publishing."
    )


if __name__ == "__main__":
    main()
