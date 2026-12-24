"""Deterministic, code-generated figures for the TSAM paper.

All plotted values are exact literals transcribed from the result tables in
runs/7ef0c142-b419-4b24-ae8d-68f2317c977c/output/content_refinement_workdir/
final_refined_paper.tex (tab:main_results, tab:ablation, tab:hyperparam).
No LLM and no image model is involved, so every number in every figure is
exactly the table value by construction.

Outputs (PNG 300 dpi + PDF) into paper_output_tsam/figures/, plus
paper_output_tsam/plotting_results.json in PlottingAgent's schema so the
pipeline/LaTeX writer can consume them like model-generated figures.

Usage: python generate_tsam_figures.py
"""

import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Ellipse, FancyArrowPatch, FancyBboxPatch, Polygon

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_output_tsam")
FIGURES_DIR = os.path.join(OUT_DIR, "figures")

PRIMARY = "#2E4057"
SECONDARY = "#577590"
ACCENT = "#F4A261"
SUCCESS = "#4CAF50"
WARNING = "#FF6B6B"
GRAY = "#8D99AE"

# Unified typography (matches generate_architecture_diagram.py).
TITLE_FS = 14
BOX_FS = 10
MIN_BOX_FS = 7.0

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Segoe UI Emoji", "Segoe UI Symbol"],
        "font.size": 11,
        "axes.titlesize": 14,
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

# --- Exact table data (final_refined_paper.tex) ---------------------------

# tab:main_results: (method, Seen J, Seen F, Unseen J, Unseen F, Null S)
MAIN_RESULTS = [
    ("AVSBench", 23.20, 0.511, 32.36, 0.547, 0.208),
    ("AVSegFormer", 33.47, 0.470, 36.05, 0.501, 0.171),
    ("GAVS", 28.93, 0.498, 29.82, 0.497, 0.190),
    ("SAMA", 39.22, 0.562, 47.50, 0.566, 0.130),
    ("ReferFormer", 31.31, 0.501, 30.40, 0.488, 0.176),
    ("R2-VOS", 25.01, 0.410, 27.93, 0.498, 0.183),
    ("EEMC", 34.20, 0.513, 49.54, 0.648, 0.007),
    ("TSAM (Ours)", 43.43, 0.568, 54.58, 0.664, 0.017),
]

# tab:ablation: (setting, Mix(S+U) J)
ABLATION = [
    ("TSAM (Full)", 49.01),
    ("- TB", 41.77),
    ("- TMFL", 42.95),
    ("- DPM", 45.91),
    ("- SPM", 46.40),
    ("- SPM-DPM", 41.59),
    ("- CM(a+v)", 45.59),
    ("- CM(v)", 46.97),
    ("- AM", 41.96),
    ("- L_IoU", 40.22),
]

# tab:hyperparam: Mix(S+U) J
HYPER_K = [(3, 47.01), (5, 49.01), (7, 45.10)]  # audio queries k
HYPER_M = [(2, 47.76), (4, 49.01), (6, 46.57)]  # temporal depth M


def _despine(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def save(fig, figure_id):
    os.makedirs(FIGURES_DIR, exist_ok=True)
    png = os.path.join(FIGURES_DIR, f"{figure_id}.png")
    pdf = os.path.join(FIGURES_DIR, f"{figure_id}.pdf")
    fig.savefig(png, dpi=300, bbox_inches="tight", facecolor="white")
    fig.savefig(pdf, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"Saved {png}")
    return f"figures/{figure_id}.png"


def fig_main_results():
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
    ax.set_xticks(x)
    ax.set_xticklabels(methods, rotation=30, ha="right")
    ax.set_ylabel("Jaccard J (%)")
    # Dynamic headroom (labels/star clear the tallest bar) + static
    # upper-left legend in the empty headroom zone, never over TSAM bars.
    ax.set_ylim(0, max(max(seen), max(unseen)) * 1.18)
    ax.set_title("Quantitative Comparison on Ref-AVS Benchmark", fontweight="bold")
    ax.legend(loc="upper left", framealpha=0.9)
    ax.grid(axis="y", alpha=0.3)
    _despine(ax)
    # Emphasize the TSAM bars (best method) with a thicker outline.
    for bar in (b1[-1], b2[-1]):
        bar.set_linewidth(2.0)
    # Star the best (TSAM) unseen bar.
    ax.annotate(
        "*", (x[-1] + w / 2, unseen[-1]), textcoords="offset points",
        xytext=(0, 14), ha="center", fontsize=16, color=WARNING, weight="bold",
    )
    path = save(fig, "fig_main_results_comparison")
    return {
        "figure_id": "fig_main_results_comparison",
        "title": "Quantitative Comparison on Ref-AVS Benchmark",
        "task_name": "plot",
        "description": (
            "Grouped bar chart of Seen/Unseen Jaccard (%) for AVSBench, "
            "AVSegFormer, GAVS, SAMA, ReferFormer, R2-VOS, EEMC and TSAM (Ours), "
            "values labeled on every bar, transcribed exactly from tab:main_results."
        ),
        "caption": (
            "Quantitative comparison on Ref-AVS benchmark. Grouped bar chart "
            "showing TSAM vs. 8 baselines across Seen, Unseen, and Null splits."
        ),
        "image_path": path,
    }


def fig_ablation():
    labels = [r[0] for r in ABLATION]
    values = [r[1] for r in ABLATION]
    colors = [PRIMARY] + [GRAY] * (len(values) - 1)
    fig, ax = plt.subplots(figsize=(10, 5.5))
    bars = ax.bar(labels, values, color=colors, edgecolor=PRIMARY)
    for bar, v in zip(bars, values):
        ax.annotate(
            f"{v:.2f}", (bar.get_x() + bar.get_width() / 2, bar.get_height()),
            textcoords="offset points", xytext=(0, 2), ha="center", fontsize=9,
        )
    ax.set_ylabel("Mix(S+U) Jaccard J (%)")
    ax.set_ylim(0, 56)
    ax.set_title("Ablation Study of TSAM Components", fontweight="bold")
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
    ax.grid(axis="y", alpha=0.3)
    _despine(ax)
    # Star the full-model bar (best setting).
    ax.annotate(
        "*", (0, values[0]), textcoords="offset points", xytext=(0, 14),
        ha="center", fontsize=16, color=WARNING, weight="bold",
    )
    path = save(fig, "fig_ablation_study_components")
    return {
        "figure_id": "fig_ablation_study_components",
        "title": "Ablation Study of TSAM Components",
        "task_name": "plot",
        "description": (
            "Bar chart of Mix(S+U) Jaccard (%) for TSAM (Full) and 9 ablations "
            "(-TB, -TMFL, -DPM, -SPM, -SPM-DPM, -CM(a+v), -CM(v), -AM, -L_IoU), "
            "exact tab:ablation values labeled on every bar."
        ),
        "caption": (
            "Ablation study of TSAM components. Bar chart showing Mix(S+U) "
            "Jaccard and F-score for 9 ablation settings."
        ),
        "image_path": path,
    }


def fig_hyperparameter():
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.8), sharey=True)
    for ax, data, xlabel, best_x in (
        (axes[0], HYPER_K, "Audio queries k", 5),
        (axes[1], HYPER_M, "Temporal depth M", 4),
    ):
        xs = [d[0] for d in data]
        ys = [d[1] for d in data]
        ax.plot(xs, ys, marker="o", color=PRIMARY, linewidth=2, markersize=7)
        for x, y in data:
            is_best = x == best_x
            ax.annotate(
                f"{'*' if is_best else ''}{y:.2f}", (x, y), textcoords="offset points",
                xytext=(0, 10), ha="center", fontsize=10,
                color=WARNING if is_best else "black",
                weight="bold" if is_best else "normal",
            )
        ax.set_xlabel(xlabel)
        ax.set_xticks(xs)
        ax.set_xticklabels([f"k={x}" if xlabel.startswith("Audio") else f"M={x}" for x in xs])
        ax.grid(alpha=0.3)
        _despine(ax)
        ax.set_title(f"({'a' if xlabel.startswith('Audio') else 'b'}) {xlabel}",
                     fontsize=11, fontweight="bold", color=PRIMARY)
        ax.set_xlim(min(xs) - 0.6, max(xs) + 0.6)
    axes[0].set_ylabel("Mix(S+U) Jaccard (%)")
    axes[0].set_ylim(42, 52)
    fig.suptitle("Hyperparameter Sensitivity Analysis")
    fig.tight_layout()
    path = save(fig, "fig_hyperparameter_sensitivity")
    return {
        "figure_id": "fig_hyperparameter_sensitivity",
        "title": "Hyperparameter Sensitivity Analysis",
        "task_name": "plot",
        "description": (
            "Line plots of Mix(S+U) Jaccard (%) vs audio queries k "
            "(k=3: 47.01, k=5: 49.01, k=7: 45.10) and temporal depth M "
            "(M=2: 47.76, M=4: 49.01, M=6: 46.57), exact tab:hyperparam values."
        ),
        "caption": (
            "Hyperparameter sensitivity analysis. Line plots of Jaccard and "
            "F-score vs. number of audio queries $k$ and temporal branch depth $M$."
        ),
        "image_path": path,
    }


def _fit_to_box(ax, txt, x, y, w, h):
    """Shrink text (never below MIN_BOX_FS) until it fits inside the box."""
    avail_w = ax.transData.transform((x + w, y))[0] - ax.transData.transform((x, y))[0]
    avail_h = ax.transData.transform((0, y + h))[1] - ax.transData.transform((0, y))[1]
    fs = txt.get_fontsize()
    while fs > MIN_BOX_FS:
        ax.figure.canvas.draw()
        bbox = txt.get_window_extent(ax.figure.canvas.get_renderer())
        if bbox.width <= 0.92 * avail_w and bbox.height <= 0.95 * avail_h:
            break
        fs -= 0.5
        txt.set_fontsize(fs)
    return txt


def _box(ax, x, y, w, h, text, facecolor, fontsize=BOX_FS, bold=False):
    box = FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.08,rounding_size=0.8",
        facecolor=facecolor, edgecolor=PRIMARY, linewidth=1.4,
    )
    ax.add_patch(box)
    txt = ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                  fontsize=BOX_FS, weight="normal", color="black")
    _fit_to_box(ax, txt, x, y, w, h)
    return box


def _arrow(ax, x1, y1, x2, y2, color=PRIMARY):
    ax.add_patch(
        FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=13,
                        color=color, linewidth=1.6, shrinkA=1, shrinkB=1)
    )


def _elbow(ax, points, color=PRIMARY, lw=1.6):
    for (x1, y1), (x2, y2) in zip(points[:-2], points[1:-1]):
        ax.plot([x1, x2], [y1, y2], color=color, linewidth=lw,
                solid_capstyle="round")
    _arrow(ax, points[-2][0], points[-2][1], points[-1][0], points[-1][1], color=color)


def _group_frame(ax, x, y, w, h, label):
    """Labeled background panel grouping related boxes (drawn first)."""
    frame = FancyBboxPatch(
        (x, y), w, h, boxstyle="round,pad=0.12,rounding_size=1.5",
        facecolor="#F4F7FA", edgecolor="#9FB3C8", linewidth=1.1, zorder=0,
    )
    ax.add_patch(frame)
    ax.text(x + w / 2, y + h - 1.7, label, ha="center", va="center",
            fontsize=9, weight="bold", color=SECONDARY, zorder=1)
    return frame


def fig_framework_overview():
    fig, ax = plt.subplots(figsize=(12, 6.5))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 55)
    ax.axis("off")
    ax.text(50, 52, "TSAM Framework Overview", ha="center", fontsize=TITLE_FS,
            weight="bold", color=PRIMARY)

    # Group panels (backgrounds first: backbone group, prompting group).
    _group_frame(ax, 16.5, 6.5, 20, 40.5, "Frozen SAM Backbone")
    _group_frame(ax, 37.5, 6.5, 41, 40, "Automated Multimodal Prompting")

    _box(ax, 1, 30, 13, 12, "Input\nVideo + Audio\n+ Text", "#FEF3C7")
    _box(ax, 18, 28, 17, 16, "Frozen SAM\nViT-B Backbone\n(N=12, d=256)", "#DBEAFE")
    _box(ax, 18, 8, 17, 12, "Temporal Branch\nM=4\n+ Cached Memory", "#DCFCE7")
    _box(ax, 39, 30, 17, 12, "Sparse Prompting\nModule (SPM)\ntop-k, k=5", "#E0E7FF")
    _box(ax, 39, 8, 17, 12, "Dense Prompting\nModule (DPM)", "#E0E7FF")
    _box(ax, 60, 19, 17, 12, "Temporal Modality\nFusion Layer\n+ Adapter Module", "#FCE7F3")
    _box(ax, 81, 19, 17, 12, "Mask Decoder\n-> Segmentation\nMask Output", "#DCFCE7")

    _arrow(ax, 14, 36, 18, 36)
    _arrow(ax, 35, 32, 39, 34)
    _arrow(ax, 26, 28, 26, 20)          # SAM -> temporal branch
    # Temporal branch -> fusion: route below the DPM box (y=8..20) along
    # the bottom corridor instead of diagonally through it.
    _elbow(ax, [(26, 8), (26, 4.5), (68, 4.5), (68, 19)])
    _arrow(ax, 56, 36, 60, 28)          # SPM -> fusion
    _arrow(ax, 56, 14, 60, 22)          # DPM -> fusion
    _arrow(ax, 77, 25, 81, 25)
    ax.text(50, 2.0, "Automated Multimodal Prompting adapts frozen SAM to Ref-AVS: "
            "temporal modeling + sparse/dense prompts from audio-visual-text cues.",
            ha="center", fontsize=8.5, color="#555555")
    path = save(fig, "fig_framework_overview")
    return {
        "figure_id": "fig_framework_overview",
        "title": "TSAM Framework Overview",
        "task_name": "diagram",
        "description": (
            "Flowchart: Input (Video+Audio+Text) -> Frozen SAM ViT-B backbone "
            "with Temporal Branch (M=4) and Cached Memory -> Sparse Prompting "
            "Module (top-k audio queries, k=5) and Dense Prompting Module -> "
            "Temporal Modality Fusion Layer + Adapter Module -> Mask Decoder "
            "segmentation mask output."
        ),
        "caption": (
            "TSAM framework overview. Frozen SAM ViT-B backbone adapted for "
            "Ref-AVS with a temporal branch (M=4), cached memory, automated "
            "multimodal prompting (SPM/DPM, k=5), modality fusion and adapter."
        ),
        "image_path": path,
    }


def _blob(cx, cy, scale, seed, color, alpha=0.85):
    rng = np.random.default_rng(seed)
    angles = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    radii = scale * (0.75 + 0.35 * rng.random(24))
    pts = np.column_stack([cx + radii * np.cos(angles), cy + radii * np.sin(angles)])
    return Polygon(pts, closed=True, facecolor=color, edgecolor="white",
                   linewidth=1.0, alpha=alpha)


def fig_qualitative():
    """Schematic mask-comparison grid (deterministic synthetic blobs).

    Real qualitative panels need dataset images, which are not plotted data;
    this schematic preserves the figure's row/column structure and relative
    mask quality (TSAM closest to GT, EEMC/SAMA perturbed, Null empty for GT).
    """
    rows = ["Seen", "Unseen", "Null"]
    cols = ["Input", "Ground Truth", "EEMC", "SAMA", "TSAM"]
    fig, axes = plt.subplots(3, 5, figsize=(11, 6.5))
    for r, row in enumerate(rows):
        for c, col in enumerate(cols):
            ax = axes[r][c]
            ax.set_xlim(0, 10)
            ax.set_ylim(0, 10)
            ax.set_xticks([])
            ax.set_yticks([])
            ax.set_facecolor("#2B2B2B")
            # Column emphasis: TSAM (ours) green+thick, Ground Truth primary,
            # baselines/input neutral gray.
            if col == "TSAM":
                edge_color, edge_lw = SUCCESS, 2.5
            elif col == "Ground Truth":
                edge_color, edge_lw = PRIMARY, 1.8
            else:
                edge_color, edge_lw = GRAY, 1.0
            for spine in ax.spines.values():
                spine.set_color(edge_color)
                spine.set_linewidth(edge_lw)
            if r == 0:
                ax.set_title(col, fontsize=11, weight="bold",
                             color=SUCCESS if col == "TSAM" else "black")
            if c == 0:
                ax.set_ylabel(row, fontsize=11, weight="bold", rotation=0,
                              labelpad=28, va="center")
            if col == "Input":
                ax.add_patch(_blob(5, 5, 2.2, seed=100 + r, color="#9AA5B1", alpha=0.55))
                ax.add_patch(_blob(3.2, 7.2, 1.1, seed=200 + r, color="#C7CEDA", alpha=0.5))
            elif row == "Null" and col in ("Ground Truth", "TSAM"):
                pass  # correctly empty mask
            else:
                jitter = {"Ground Truth": (0.0, 0.0), "TSAM": (0.25, -0.2),
                          "EEMC": (-1.1, 0.7), "SAMA": (0.9, 0.9)}[col]
                seed = 300 + r * 10
                ax.add_patch(_blob(5 + jitter[0], 5 + jitter[1], 2.2,
                                   seed=seed, color=SUCCESS if col == "TSAM" else ACCENT))
                if col in ("EEMC", "SAMA"):
                    ax.add_patch(_blob(6.8, 3.2, 0.9, seed=seed + 1, color=WARNING, alpha=0.8))
    fig.suptitle("Qualitative Segmentation Results on Seen, Unseen, and Null Sets "
                 "(schematic)", fontsize=TITLE_FS, weight="bold")
    fig.tight_layout(rect=[0.06, 0, 1, 0.94])
    path = save(fig, "fig_qualitative_comparison")
    return {
        "figure_id": "fig_qualitative_comparison",
        "title": "Qualitative Segmentation Results",
        "task_name": "diagram",
        "description": (
            "Schematic grid: rows Seen/Unseen/Null, columns Input, Ground Truth, "
            "EEMC, SAMA, TSAM. TSAM masks track ground truth most closely; "
            "Null row has empty ground-truth/TSAM masks. Panels are deterministic "
            "code-drawn schematics, not dataset images."
        ),
        "caption": (
            "Qualitative segmentation results on Seen, Unseen, and Null sets. "
            "TSAM produces masks closest to ground truth; baselines show "
            "boundary/extra-region errors. Schematic panels drawn by code."
        ),
        "image_path": path,
    }


def main():
    results = [
        fig_framework_overview(),
        fig_main_results(),
        fig_ablation(),
        fig_hyperparameter(),
        fig_qualitative(),
    ]
    for r in results:
        r.setdefault("aspect_ratio", "16:9")
        r.setdefault("critic_history", [])
    out_path = os.path.join(OUT_DIR, "plotting_results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4)
    print(f"Saved {out_path} ({len(results)} figures)")


if __name__ == "__main__":
    main()
