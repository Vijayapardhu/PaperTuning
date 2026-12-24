# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""House style kit for pipeline figures.

One place that defines what a publication figure in this pipeline looks like:

* exact final size: ``COL_W`` = 3.5 in (one IEEE column) or ``DBL_W`` = 7.16 in
  (double column). Layout is done in inches (1 data unit = 1 inch on an
  off-axis canvas), so the 6-8 pt text stays legible after LaTeX places the
  figure in a column and nothing is resampled;
* no in-figure title, no drop shadows, no gradients -- the LaTeX caption
  carries the title;
* a five-tone semantic fill palette on near-black ink with 0.6-0.7 pt strokes
  (plus four darker series colours for plots);
* type is fitted inside its box (``box`` shrinks / wraps text that would
  overflow), and vector PDF is the primary output (PNG is a 300 dpi preview).

The module also exposes the same tokens for Graphviz diagrams so the repo's
node/edge diagrams share palette and typography.
"""

from __future__ import annotations

import os
import os.path as osp
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

# ---------------------------------------------------------------- geometry
COL_W = 3.5   # IEEE single column, inches
DBL_W = 7.16  # IEEE double column (text width), inches

# ---------------------------------------------------------------- palette
PAPER = "#ffffff"
INK = "#1a1a1a"
GRID = "#d9d9d9"

# Semantic role fills (diagrams): pastel fill + the same near-black ink.
BLUE = "#dbe7f3"   # inputs, roles, control flow
GREEN = "#dcecdc"  # processing / evidence
AMBER = "#f6e7c8"  # verification / decisions
RED = "#f2d9d9"    # external services, feedback
GREY = "#ececec"   # neutral containers, state stores

ROLE_FILLS = {
    "input": BLUE,
    "control": BLUE,
    "process": GREEN,
    "evidence": GREEN,
    "verify": AMBER,
    "decision": AMBER,
    "external": RED,
    "feedback": RED,
    "neutral": GREY,
}

# Saturated series colours for data marks (plots) on white.
SERIES = ["#3b6ea5", "#d08c34", "#4f8a6d", "#b4544b"]

# ---------------------------------------------------------------- type
FONT_FAMILY = "serif"
FS_BASE = 7.0
FS_SMALL = 6.0
FS_TICK = 6.5
FS_MIN = 4.8
LW = 0.7

# Tokens for Graphviz generators (dot uses points; these are points/hex).
GV_FONT = "Bitstream Vera Serif, DejaVu Serif, Times, serif"
GV_FONT_SIZE = "9"
GV_TITLE_SIZE = "11"
GV_EDGE_FONT_SIZE = "8"


def apply_style() -> None:
    """Set publication rcParams on the current matplotlib runtime."""
    plt.rcdefaults()
    plt.rcParams.update({
        "font.family": FONT_FAMILY,
        "font.size": FS_BASE,
        "axes.titlesize": FS_BASE,
        "axes.labelsize": FS_BASE,
        "xtick.labelsize": FS_TICK,
        "ytick.labelsize": FS_TICK,
        "legend.fontsize": FS_SMALL,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.0,
        "ytick.major.size": 2.0,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "axes.edgecolor": INK,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": INK,
        "ytick.color": INK,
        "axes.grid": False,
        "grid.color": GRID,
        "grid.linewidth": 0.5,
        "grid.linestyle": (0, (3, 2)),
        "lines.linewidth": 1.1,
        "lines.markersize": 3.5,
        "patch.linewidth": LW,
        "legend.frameon": False,
        "figure.facecolor": PAPER,
        "axes.facecolor": PAPER,
        "savefig.facecolor": PAPER,
        "figure.dpi": 110,
        "savefig.dpi": 300,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })


def canvas(width: float = COL_W, height: float = 2.5):
    """Off-axis canvas in inch coordinates: returns ``(fig, ax)``.

    The axes covers the whole figure and spans ``0..width`` x ``0..height``
    with equal aspect, so one data unit is one inch and a box drawn at
    ``(x, y, w, h)`` is exactly ``w`` x ``h`` inches on the page.
    """
    apply_style()
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes((0.0, 0.0, 1.0, 1.0))
    ax.set_xlim(0.0, width)
    ax.set_ylim(0.0, height)
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


def _renderer(fig):
    fig.canvas.draw()
    return fig.canvas.get_renderer()


def _text_inches(fig, artist) -> tuple[float, float]:
    bb = artist.get_window_extent(_renderer(fig))
    return bb.width / fig.dpi, bb.height / fig.dpi


def _wrap_to_width(fig, artist, max_w: float, max_h: float) -> None:
    """Word-wrap the artist's lines until the block fits max_w x max_h."""
    lines = artist.get_text().split("\n")
    new_lines = []
    for line in lines:
        words = line.split(" ")
        if len(words) == 1:
            new_lines.append(line)
            continue
        # Estimate characters per line from the widest word, then rewrap.
        cur, out = "", []
        for w in words:
            trial = f"{cur} {w}".strip()
            artist.set_text(trial)
            if cur and _text_inches(fig, artist)[0] > max_w:
                out.append(cur)
                cur = w
            else:
                cur = trial
        out.append(cur)
        new_lines.extend(out)
    artist.set_text("\n".join(new_lines))


def fit_text(fig, artist, max_w: float, max_h: float, min_fs: float = FS_MIN) -> float:
    """Shrink (and if needed wrap) ``artist`` so its box fits max_w x max_h in.

    Returns the final font size. Never raises on a single stubborn token: it
    clamps at ``min_fs`` and the layout QA gate reports the residual overflow.
    """
    fs = float(artist.get_fontsize())
    w, h = _text_inches(fig, artist)
    if w <= max_w and h <= max_h:
        return fs
    scale = min(max_w / max(w, 1e-6), max_h / max(h, 1e-6))
    fs = max(min_fs, fs * scale * 0.98)
    artist.set_fontsize(fs)
    w, h = _text_inches(fig, artist)
    if w > max_w:
        _wrap_to_width(fig, artist, max_w, max_h)
        w, h = _text_inches(fig, artist)
    if w > max_w or h > max_h:
        scale = min(max_w / max(w, 1e-6), max_h / max(h, 1e-6))
        fs = max(min_fs, fs * scale * 0.98)
        artist.set_fontsize(fs)
    return fs


def box(
    ax,
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    fc: str = GREY,
    fs: float = FS_BASE,
    weight: str = "normal",
    color: str = INK,
    edge: str = INK,
    lw: float = LW,
    pad: float = 0.05,
    rounding: float = 0.06,
    fit: bool = True,
):
    """Rounded box at inch coordinates ``(x, y, w, h)`` with centred text.

    Text is auto-fitted inside ``(w - 2*pad) x (h - 2*pad)`` by shrinking its
    font size (and wrapping lines when needed), so labels never spill out of
    the box. Returns the text artist.
    """
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle=f"round,pad=0.0,rounding_size={rounding}",
        linewidth=lw, edgecolor=edge, facecolor=fc, zorder=2,
    ))
    t = ax.text(x + w / 2.0, y + h / 2.0, text, ha="center", va="center",
                fontsize=fs, color=color, weight=weight, zorder=3,
                linespacing=1.25)
    if fit and text:
        fit_text(ax.figure, t, max(w - 2 * pad, 0.1), max(h - 2 * pad, 0.1))
    return t


def arrow(
    ax,
    p: tuple[float, float],
    q: tuple[float, float],
    style: str = "-|>",
    ls="-",
    lw: float = LW,
    color: str = INK,
    ms: float = 6.0,
    rad: float = 0.0,
    shrinkA: float = 1.0,
    shrinkB: float = 1.0,
):
    """Arrow in inch coordinates from ``p`` to ``q``."""
    ax.add_patch(FancyArrowPatch(
        p, q, arrowstyle=style, mutation_scale=ms, linewidth=lw,
        linestyle=ls, color=color, shrinkA=shrinkA, shrinkB=shrinkB,
        connectionstyle=f"arc3,rad={rad}", zorder=1,
    ))


def label(
    ax,
    x: float,
    y: float,
    text: str,
    fs: float = FS_SMALL,
    ha: str = "center",
    va: str = "center",
    color: str = INK,
    style: str | None = None,
    weight: str | None = None,
    rotation: float = 0.0,
):
    return ax.text(x, y, text, ha=ha, va=va, fontsize=fs, color=color,
                   style=style, weight=weight, rotation=rotation,
                   zorder=4)


def save(fig, out_path: str, png_dpi: int = 300) -> str:
    """Write vector PDF (primary) + PNG preview for ``out_path``; return PDF.

    ``out_path`` may carry any extension; the output base is its stem.
    """
    base, _ = osp.splitext(out_path)
    parent = osp.dirname(osp.abspath(base))
    os.makedirs(parent, exist_ok=True)
    pdf_path = base + ".pdf"
    png_path = base + ".png"
    fig.savefig(pdf_path, format="pdf", bbox_inches="tight", pad_inches=0.02)
    fig.savefig(png_path, format="png", bbox_inches="tight", pad_inches=0.02,
                dpi=png_dpi)
    plt.close(fig)
    return pdf_path


# ---------------------------------------------------------------- Graphviz
def graphviz_theme() -> dict:
    """Palette + typography tokens for Graphviz (dot) generators.

    Fills are the same pastel role fills as the matplotlib kit; strokes are
    near-black ``ink`` except status edges (ok / accent / warn), which use
    darker versions of the SERIES hues so they stay legible as thin lines.
    """
    return {
        "ink": INK,
        "paper": PAPER,
        "primary": BLUE,
        "light": GREY,
        "process": GREEN,
        "verify": AMBER,
        "external": RED,
        "accent": "#9a6a1e",
        "warn": "#a94a42",
        "ok": "#3f7a5e",
        "font": GV_FONT,
        "fontsize": GV_FONT_SIZE,
        "title_size": GV_TITLE_SIZE,
        "subtitle_size": "8",
        "edge_fontsize": GV_EDGE_FONT_SIZE,
        "penwidth": "0.7",
        "arrow_size": "0.55",
    }
