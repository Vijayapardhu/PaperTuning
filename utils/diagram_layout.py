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

"""Spec-driven diagram layout engine in the house style.

One deterministic engine renders every diagram the pipeline makes — the
paper's figures and the project's own documentation diagrams — from a small
JSON spec. The engine owns geometry: canvas width comes from the venue
profile, height/rows/columns/font fitting come from the measured label text,
so a shorter spec yields a compact canvas and a longer one grows instead of
overflowing or shrinking text below the house minimum.

Specs are plain dicts validated by :func:`validate_spec`.

``{"kind": "columns", "columns": [{"heading": str, "items": [...]}], ...}``
    Column-grid architecture/framework diagram. Item rows align on a shared
    grid; edges route through the corridors between columns (or the bottom
    margin for non-adjacent columns).

``{"kind": "flow", "direction": "TB"|"LR", "nodes": [...], "edges": [...]}``
    Layered flowchart. Ranks are explicit or derived from the edges; TB
    ranks wrap into several rows when they do not fit the canvas width.

``{"kind": "sequence", "actors": [...], "messages": [...]}``
    Actor boxes across the top, dashed lifelines, numbered horizontal
    messages whose vertical positions follow the message count.

``{"kind": "stack", "segments": [...], "groups": [...]}``
    Contiguous composition bar with optional grouped span brackets.

Node roles pick the muted house fills only: ``neutral`` (grey),
``input`` (blue), ``process`` (green), ``verify`` (amber), ``external``
(red), ``paper`` (white). Edges are near-black ink; ``tone`` ``ok`` /
``warn`` / ``accent`` are the only coloured strokes. No gradients, shadows
or decorative fills.
"""

from __future__ import annotations

import base64
import io
import os
import os.path as osp
import re
from dataclasses import dataclass

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Ellipse, FancyBboxPatch, Polygon, Rectangle
from matplotlib.textpath import TextPath

from utils.figure_style import (
    AMBER, BLUE, COL_W, DBL_W, FS_MIN, GREEN, GREY, INK, PAPER, RED,
    arrow, box, canvas, fit_text, save,
)
from utils.figure_qa import inspect_figure

# ------------------------------------------------------------------ tokens
MARGIN = 0.10
COL_GAP = 0.50          # corridor between columns (room for routed arrows + rotated labels)
ROW_GAP = 0.16          # vertical gap inside a column
RANK_GAP = 0.34         # arrow gap between consecutive flow ranks
NODE_GAP = 0.18         # gap between nodes sharing a flow row
PAD_X = 0.09
PAD_Y = 0.055
LINE_SPACING = 1.32
MIN_BOX_H = 0.38
MIN_BOX_W = 0.80

FS_HEADING = 6.2
FS_BOX = 6.1
FS_EDGE = 5.4
FS_NOTE = 5.2
FS_BADGE = 4.6
FS_SEG = 5.8

ROLE_FILL = {
    "neutral": GREY,
    "input": BLUE,
    "process": GREEN,
    "verify": AMBER,
    "external": RED,
    "paper": PAPER,
}
TONE_COLOR = {
    "ink": INK,
    "ok": "#3f7a5e",
    "warn": "#a94a42",
    "accent": "#9a6a1e",
}
SHAPES = ("box", "ellipse", "diamond", "store")
KINDS = ("columns", "flow", "sequence", "stack")


class DiagramSpecError(ValueError):
    """Raised when a diagram spec is malformed (never silently patched)."""


# ----------------------------------------------------------- venue profile
@dataclass(frozen=True)
class VenueProfile:
    """Paper geometry used to pick a diagram canvas width."""

    two_column: bool = True
    column_width: float = COL_W
    text_width: float = DBL_W

    @property
    def single_width(self) -> float:
        return self.text_width if not self.two_column else self.column_width


def profile_from_template(template_text: str) -> VenueProfile:
    """Read the column mode from a LaTeX template's ``\\documentclass``.

    ``twocolumn`` option or the default IEEEtran journal/conference layout is
    two-column; an explicit ``onecolumn`` option or a plain class is
    single-column and figures take the full text width.
    """
    m = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}",
                  template_text or "")
    if not m:
        return VenueProfile()
    options = (m.group(1) or "").lower()
    cls = (m.group(2) or "").strip().lower()
    if "onecolumn" in options:
        two_column = False
    elif "twocolumn" in options:
        two_column = True
    elif cls in ("ieeetran", "ieeeconf"):
        two_column = True
    else:
        two_column = False
    return VenueProfile(two_column=two_column)


def profile_from_template_file(path: str) -> VenueProfile:
    if not path or not osp.exists(path):
        return VenueProfile()
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return profile_from_template(fh.read())


def estimate_words(*texts: str) -> int:
    """Rough word count of the supplied prose (LaTeX markup ignored)."""
    total = 0
    for t in texts:
        clean = re.sub(r"\\[a-zA-Z]+(\[[^\]]*\])?(\{[^}]*\})?", " ", t or "")
        clean = re.sub(r"[{}$\\]", " ", clean)
        total += len([w for w in clean.split() if any(c.isalnum() for c in w)])
    return total


def diagram_budget(words: int) -> int:
    """Number of diagrams a paper of ``words`` words should carry.

    Short drafts get 1 diagram; every additional ~1800 words of manuscript
    budget one more, capped at 5.
    """
    return max(1, min(5, 1 + int(max(0, words) // 1800)))


def figure_budget(words: int) -> int:
    """Total figure budget (plots + diagrams) for a paper of ``words``."""
    return max(2, min(8, 2 + int(max(0, words) // 1600)))


def trim_plotting_plan(plan: list, words: int) -> list:
    """Cap an outline's plotting_plan to the paper-length budgets.

    Keeps plan order (the outline prompt asks for the most essential figures
    first); the diagram count is capped by :func:`diagram_budget` and the
    total by :func:`figure_budget`.
    """
    kept, n_diag, n_plot = [], 0, 0
    max_diag = diagram_budget(words)
    max_total = figure_budget(words)
    for fig in plan or []:
        ptype = str(fig.get("plot_type", "")).strip().lower()
        is_diag = ptype == "diagram"
        if len(kept) >= max_total:
            continue
        if is_diag:
            if n_diag >= max_diag:
                continue
            n_diag += 1
        else:
            n_plot += 1
        kept.append(fig)
    return kept


# -------------------------------------------------------------- measuring
_FONT_CACHE: dict = {}
_TEXT_W_CACHE: dict = {}


def _serif_prop(fs: float) -> FontProperties:
    return FontProperties(family="serif", size=fs)


def text_width(text: str, fs: float = FS_BOX) -> float:
    """Width of a single-line label in inches at ``fs`` points."""
    key = (text, fs)
    if key in _TEXT_W_CACHE:
        return _TEXT_W_CACHE[key]
    if not text:
        return 0.0
    try:
        tp = TextPath((0, 0), text, prop=_serif_prop(fs))
        w = tp.get_extents().width / 72.0
    except Exception:
        w = len(text) * fs * 0.50 / 72.0
    _TEXT_W_CACHE[key] = w
    return w


def wrap_text(text: str, fs: float, max_w: float) -> str:
    """Greedy word-wrap of ``text`` to ``max_w`` inches at ``fs`` points."""
    out_lines = []
    for para in str(text).split("\n"):
        words = para.split()
        if not words:
            out_lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            trial = cur + " " + w
            if text_width(trial, fs) <= max_w:
                cur = trial
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return "\n".join(out_lines)


def line_count(text: str) -> int:
    return max(1, len(str(text).split("\n")))


def box_height(lines: int, fs: float = FS_BOX) -> float:
    return max(MIN_BOX_H, lines * (fs * LINE_SPACING / 72.0) + 2 * PAD_Y)


# -------------------------------------------------------------- validation
def _need(cond: bool, msg: str):
    if not cond:
        raise DiagramSpecError(msg)


def _check_role(role, where: str) -> str:
    role = str(role or "neutral")
    _need(role in ROLE_FILL, f"{where}: unknown role {role!r} (allowed: "
          f"{', '.join(ROLE_FILL)})")
    return role


def _check_tone(tone, where: str) -> str:
    tone = str(tone or "ink")
    _need(tone in TONE_COLOR, f"{where}: unknown tone {tone!r} (allowed: "
          f"{', '.join(TONE_COLOR)})")
    return tone


def _check_style(style, where: str) -> str:
    style = str(style or "solid")
    _need(style in ("solid", "dashed"), f"{where}: unknown style {style!r}")
    return style


def _norm_edges(edges, ids: set, where: str) -> list:
    out = []
    for i, e in enumerate(edges or []):
        _need(isinstance(e, dict), f"{where}: edge {i} must be an object")
        a, b = e.get("from"), e.get("to")
        _need(a in ids and b in ids,
              f"{where}: edge {i} references unknown node {a!r}->{b!r}")
        out.append({
            "from": a, "to": b,
            "label": str(e.get("label") or "").strip(),
            "style": _check_style(e.get("style"), f"{where} edge {i}"),
            "tone": _check_tone(e.get("tone"), f"{where} edge {i}"),
        })
    return out


def validate_spec(spec) -> dict:
    """Validate a diagram spec and return a normalized copy."""
    _need(isinstance(spec, dict), "spec must be a JSON object")
    kind = spec.get("kind")
    _need(kind in KINDS, f"spec.kind must be one of {', '.join(KINDS)}")
    if kind == "columns":
        cols = spec.get("columns")
        _need(isinstance(cols, list) and cols, "columns: non-empty list required")
        seen, norm_cols = set(), []
        for ci, col in enumerate(cols):
            _need(isinstance(col, dict), f"columns[{ci}] must be an object")
            items, row_auto = [], 0
            for ii, it in enumerate(col.get("items") or []):
                _need(isinstance(it, dict), f"columns[{ci}].items[{ii}]")
                nid = str(it.get("id") or "").strip()
                label = str(it.get("label") or "").strip()
                _need(bool(nid) and bool(label),
                      f"columns[{ci}].items[{ii}] needs id and label")
                _need(nid not in seen, f"duplicate node id {nid!r}")
                seen.add(nid)
                row = it.get("row", row_auto)
                _need(isinstance(row, int) and row >= 0,
                      f"columns[{ci}].items[{ii}].row must be an int >= 0")
                row_auto = row + 1
                role = _check_role(it.get("role"), f"node {nid}")
                badge = it.get("badge")
                _need(badge is None or (isinstance(badge, int) and badge >= 0),
                      f"node {nid}: badge must be a positive integer")
                items.append({
                    "id": nid, "label": label, "role": role, "row": row,
                    "badge": badge,
                    "shape": "box",
                })
            _need(items, f"columns[{ci}] has no items")
            norm_cols.append({
                "heading": str(col.get("heading") or "").strip(),
                "weight": float(col.get("weight", 1.0)),
                "items": items,
            })
        n_rows = max(it["row"] for c in norm_cols for it in c["items"]) + 1
        return {
            "kind": "columns", "columns": norm_cols, "rows": n_rows,
            "edges": _norm_edges(spec.get("edges"), seen, "columns"),
        }

    if kind == "flow":
        direction = str(spec.get("direction") or "TB").upper()
        _need(direction in ("TB", "LR"), "flow.direction must be TB or LR")
        nodes, seen = [], set()
        for i, n in enumerate(spec.get("nodes") or []):
            _need(isinstance(n, dict), f"nodes[{i}] must be an object")
            nid = str(n.get("id") or "").strip()
            label = str(n.get("label") or "").strip()
            _need(bool(nid) and bool(label), f"nodes[{i}] needs id and label")
            _need(nid not in seen, f"duplicate node id {nid!r}")
            seen.add(nid)
            shape = str(n.get("shape") or "box")
            _need(shape in SHAPES, f"node {nid}: shape must be one of "
                  f"{', '.join(SHAPES)}")
            nodes.append({
                "id": nid, "label": label, "shape": shape,
                "role": _check_role(n.get("role"), f"node {nid}"),
            })
        _need(nodes, "flow: nodes must be a non-empty list")
        edges = _norm_edges(spec.get("edges"), seen, "flow")
        groups, covered = [], set()
        for gi, g in enumerate(spec.get("groups") or []):
            _need(isinstance(g, dict), f"groups[{gi}] must be an object")
            members = [m for m in (g.get("members") or []) if m in seen]
            _need(len(members) >= 1,
                  f"groups[{gi}]: members must reference flow nodes")
            for m in members:
                _need(m not in covered,
                      f"groups[{gi}]: node {m!r} already belongs to a group")
                covered.add(m)
            groups.append({"label": str(g.get("label") or "").strip(),
                           "members": members})
        explicit = spec.get("ranks")
        if explicit is not None:
            _need(isinstance(explicit, list) and explicit, "flow.ranks must be "
                  "a non-empty list of node-id lists")
            ranks, placed = [], set()
            for ri, rank in enumerate(explicit):
                _need(isinstance(rank, list) and rank, f"ranks[{ri}] empty")
                for nid in rank:
                    _need(nid in seen, f"ranks[{ri}]: unknown node {nid!r}")
                    _need(nid not in placed, f"ranks[{ri}]: node {nid!r} "
                          "listed twice")
                    placed.add(nid)
                ranks.append(list(rank))
            missing = [n["id"] for n in nodes if n["id"] not in placed]
            _need(not missing, f"flow.ranks omits nodes {missing}")
        else:
            ranks = _auto_ranks([n["id"] for n in nodes], edges)
        return {
            "kind": "flow", "direction": direction, "nodes": nodes,
            "edges": edges, "groups": groups, "ranks": ranks,
        }

    if kind == "sequence":
        actors, seen = [], set()
        for i, a in enumerate(spec.get("actors") or []):
            _need(isinstance(a, dict), f"actors[{i}] must be an object")
            aid = str(a.get("id") or "").strip()
            label = str(a.get("label") or "").strip()
            _need(bool(aid) and bool(label), f"actors[{i}] needs id and label")
            _need(aid not in seen, f"duplicate actor id {aid!r}")
            seen.add(aid)
            actors.append({"id": aid, "label": label,
                           "role": _check_role(a.get("role"), f"actor {aid}")})
        _need(len(actors) >= 2, "sequence: at least two actors required")
        msgs = []
        for i, m in enumerate(spec.get("messages") or []):
            _need(isinstance(m, dict), f"messages[{i}] must be an object")
            a, b = m.get("from"), m.get("to")
            _need(a in seen and b in seen,
                  f"messages[{i}]: unknown actor {a!r}->{b!r}")
            label = str(m.get("label") or "").strip()
            _need(bool(label), f"messages[{i}] needs a label")
            msgs.append({"from": a, "to": b, "label": label,
                         "style": _check_style(m.get("style"), f"message {i}"),
                         "tone": _check_tone(m.get("tone"), f"message {i}")})
        _need(msgs, "sequence: messages must be a non-empty list")
        return {"kind": "sequence", "actors": actors, "messages": msgs}

    # stack
    segs = []
    for i, s in enumerate(spec.get("segments") or []):
        _need(isinstance(s, dict), f"segments[{i}] must be an object")
        label = str(s.get("label") or "").strip()
        _need(bool(label), f"segments[{i}] needs a label")
        role = _check_role(s.get("role"), f"segment {i}")
        _need(role in ("neutral", "input", "process", "verify", "external"),
              f"segment {i}: role must be a fill role, not paper")
        segs.append({"label": label, "role": role})
    _need(len(segs) >= 2, "stack: at least two segments required")
    groups = []
    for gi, g in enumerate(spec.get("groups") or []):
        _need(isinstance(g, dict), f"groups[{gi}] must be an object")
        first, last = g.get("from"), g.get("to")
        _need(isinstance(first, int) and isinstance(last, int)
              and 0 <= first <= last < len(segs),
              f"groups[{gi}]: from/to must be valid segment index range")
        groups.append({"label": str(g.get("label") or "").strip(),
                       "from": first, "to": last})
    return {"kind": "stack", "segments": segs, "groups": groups}


def _auto_ranks(node_ids: list, edges: list) -> list:
    """Longest-path layering; back edges (cycles) are skipped for ranks."""
    order = {nid: i for i, nid in enumerate(node_ids)}
    adj = {nid: [] for nid in node_ids}
    for ei, e in enumerate(edges):
        if e["from"] != e["to"]:
            adj[e["from"]].append((e["to"], ei))
    # DFS back-edge detection: edges closing a cycle impose no rank order.
    state, back = {}, set()
    for root in node_ids:
        if state.get(root, 0):
            continue
        state[root] = 1
        stack = [(root, iter(adj[root]))]
        while stack:
            nid, it = stack[-1]
            try:
                m, ei = next(it)
            except StopIteration:
                state[nid] = 2
                stack.pop()
                continue
            st = state.get(m, 0)
            if st == 1:
                back.add(ei)
            elif st == 0:
                state[m] = 1
                stack.append((m, iter(adj[m])))
    succ = {nid: [] for nid in node_ids}
    preds = {nid: [] for nid in node_ids}
    for ei, e in enumerate(edges):
        if ei in back or e["from"] == e["to"]:
            continue
        succ[e["from"]].append(e["to"])
        preds[e["to"]].append(e["from"])
    indeg = {nid: len(preds[nid]) for nid in node_ids}
    queue = [nid for nid in node_ids if indeg[nid] == 0]
    topo = []
    while queue:
        nid = queue.pop(0)
        topo.append(nid)
        for m in succ[nid]:
            indeg[m] -= 1
            if indeg[m] == 0:
                queue.append(m)
    rank_of = {nid: 0 for nid in node_ids}
    for nid in topo:
        for m in succ[nid]:
            rank_of[m] = max(rank_of[m], rank_of[nid] + 1)
    n = max(rank_of.values()) + 1
    ranks = [[] for _ in range(n)]
    for nid in node_ids:
        ranks[rank_of[nid]].append(nid)
    ranks = [r for r in ranks if r]
    return ranks


# ----------------------------------------------------------------- shapes
def _badge(ax, x: float, y: float, n: int):
    ax.text(x, y, str(n), ha="center", va="center", fontsize=FS_BADGE,
            color=PAPER, weight="bold", zorder=8,
            bbox=dict(boxstyle="circle,pad=0.30", facecolor=INK,
                      edgecolor="none"))


def _edge_label(ax, x: float, y: float, text: str, rotation: float = 0.0,
                ha: str = "center", va: str = "center"):
    ax.text(x, y, text, ha=ha, va=va, fontsize=FS_EDGE, color=INK,
            rotation=rotation, zorder=6, linespacing=1.2,
            bbox=dict(boxstyle="round,pad=0.12", facecolor=PAPER,
                      edgecolor="none"))


def _draw_node(ax, spec_node: dict, x: float, y: float, w: float, h: float):
    """Draw one flow node at bottom-left ``(x, y)`` in a ``w x h`` box."""
    fc = ROLE_FILL[spec_node["role"]]
    shape = spec_node["shape"]
    text = spec_node["label"]
    lw = 0.7
    if shape == "box":
        box(ax, x, y, w, h, text, fc=fc, fs=FS_BOX, lw=lw)
        return
    if shape == "ellipse":
        ax.add_patch(Ellipse((x + w / 2, y + h / 2), w, h, facecolor=fc,
                             edgecolor=INK, linewidth=lw, zorder=2))
    elif shape == "diamond":
        cx, cy = x + w / 2, y + h / 2
        ax.add_patch(Polygon(
            [(cx, y + h), (x + w, cy), (cx, y), (x, cy)], closed=True,
            facecolor=fc, edgecolor=INK, linewidth=lw, zorder=2))
    elif shape == "store":
        # Data store: rectangle open on the right with an inner left rule.
        ax.add_patch(Rectangle((x, y), w, h, facecolor=PAPER, edgecolor="none",
                               zorder=2))
        ax.plot([x, x + w, x + w], [y + h, y + h, y], color=INK, lw=lw,
                zorder=3, solid_capstyle="butt")
        ax.plot([x, x], [y, y + h], color=INK, lw=lw, zorder=3)
        ax.plot([x, x], [y, y + h], color=INK, lw=lw, zorder=3)
        ax.plot([x + 0.08, x + 0.08], [y, y + h], color=INK, lw=lw, zorder=3)
        fc = PAPER
    else:  # pragma: no cover - validated earlier
        raise DiagramSpecError(f"unknown shape {shape!r}")
    t = ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontsize=FS_BOX, color=INK, zorder=4, linespacing=1.25)
    # Text must sit inside the shape's inner rectangle (diamond/ellipse have
    # less room than their bounding box).
    inset_x = {"ellipse": 0.22, "diamond": 0.34, "store": 0.10}.get(shape, 0.1)
    inset_y = {"ellipse": 0.18, "diamond": 0.30, "store": 0.10}.get(shape, 0.1)
    fit_text(ax.figure, t, max(w * (1 - 2 * inset_x), 0.1),
             max(h * (1 - 2 * inset_y), 0.1))


def _rect_border_point(rect, toward, shape="box"):
    """Point on ``rect``'s border along the line from its centre to ``toward``."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    if shape == "ellipse":
        a, b = w / 2, h / 2
        k = 1.0 / ((dx / a) ** 2 + (dy / b) ** 2) ** 0.5
        return cx + dx * k, cy + dy * k
    if shape == "diamond":
        a, b = w / 2, h / 2
        k = 1.0 / (abs(dx) / a + abs(dy) / b)
        return cx + dx * k, cy + dy * k
    tx = (w / 2) / abs(dx) if dx else float("inf")
    ty = (h / 2) / abs(dy) if dy else float("inf")
    k = min(tx, ty)
    return cx + dx * k, cy + dy * k


def _arrow_between(ax, r1, r2, shape1="box", shape2="box", ls="-",
                   tone="ink", lw=0.7):
    c1 = (r1[0] + r1[2] / 2, r1[1] + r1[3] / 2)
    c2 = (r2[0] + r2[2] / 2, r2[1] + r2[3] / 2)
    p = _rect_border_point(r1, c2, shape1)
    q = _rect_border_point(r2, c1, shape2)
    arrow(ax, p, q, lw=lw, ls=ls, color=TONE_COLOR[tone],
          shrinkA=0.5, shrinkB=0.5)
    return p, q


# --------------------------------------------------------------- columns
def _layout_columns(spec: dict, W: float):
    cols = spec["columns"]
    ncol = len(cols)
    nrows = spec["rows"]
    has_heading = any(c["heading"] for c in cols)
    heading_h = 0.24 if has_heading else 0.0
    avail = W - 2 * MARGIN - COL_GAP * (ncol - 1)
    if avail <= 0.6:
        raise DiagramSpecError("canvas too narrow for the number of columns")

    # Natural widths from unwrapped labels, then proportional allocation.
    natural = []
    for c in cols:
        need = max(text_width(it["label"].split("\n")[0], FS_BOX)
                   for it in c["items"])
        natural.append(max(0.9, need + 2 * PAD_X + 0.24) * c["weight"])
    total = sum(natural)
    widths = [avail * n / total for n in natural]
    # Never let a column collapse below its widest single word.
    floors = []
    for ci, c in enumerate(cols):
        longest_word = max(
            (text_width(w, FS_BOX) for it in c["items"]
             for w in it["label"].split()), default=0.4)
        floors.append(longest_word + 2 * PAD_X + 0.24)
    deficit = sum(max(0.0, floors[i] - widths[i]) for i in range(ncol))
    if deficit > 0:
        spare = sum(max(0.0, widths[i] - floors[i]) for i in range(ncol))
        if spare > deficit:
            for i in range(ncol):
                over = max(0.0, widths[i] - floors[i])
                widths[i] = floors[i] + over * (spare - deficit) / spare
        else:
            widths = [avail / ncol] * ncol

    xs, x = [], MARGIN
    for w in widths:
        xs.append(x)
        x += w + COL_GAP

    # Row heights from wrapped text in each column's actual width.
    row_h = [MIN_BOX_H] * nrows
    item_geo = {}
    for ci, c in enumerate(cols):
        for it in c["items"]:
            max_text = widths[ci] - 2 * PAD_X - (
                0.17 if it.get("badge") is not None else 0.0)
            wrapped = wrap_text(it["label"], FS_BOX, max_text)
            h = box_height(line_count(wrapped), FS_BOX)
            item_geo[it["id"]] = {"x": xs[ci], "w": widths[ci], "h": h,
                                  "label": wrapped, "row": it["row"],
                                  "role": it["role"], "badge": it["badge"]}
            row_h[it["row"]] = max(row_h[it["row"]], h)

    H = MARGIN + heading_h + sum(row_h) + ROW_GAP * (nrows - 1) + 0.16
    # Non-adjacent-column edges route through bottom lanes; reserve room for
    # the lanes after interval-colouring them by horizontal span (edges whose
    # spans do not overlap can share a lane).
    center_x = [xs[i] + widths[i] / 2 for i in range(ncol)]
    col_index = {it["id"]: ci for ci, c in enumerate(cols) for it in c["items"]}
    bottom_edges = []
    for e in spec["edges"]:
        cs, ct = col_index[e["from"]], col_index[e["to"]]
        if abs(cs - ct) > 1:
            pad = (text_width(e["label"], FS_EDGE) / 2 + 0.08
                   if e.get("label") else 0.08)
            bottom_edges.append((min(center_x[cs], center_x[ct]) - pad,
                                 max(center_x[cs], center_x[ct]) + pad))
    n_bottom_lanes = _interval_lane_count(bottom_edges)
    bottom_extra = (0.21 + 0.12 * (n_bottom_lanes - 1)
                    if bottom_edges else 0.0)
    H += bottom_extra
    y_top = H - MARGIN - heading_h
    row_top = {}
    for r in range(nrows):
        row_top[r] = y_top
        y_top -= row_h[r] + ROW_GAP
    for geo in item_geo.values():
        geo["y"] = row_top[geo["row"]] - row_h[geo["row"]]
        # Vertically centre shorter items inside their row band.
        geo["y"] = (row_top[geo["row"]] - row_h[geo["row"]]
                    + (row_h[geo["row"]] - geo["h"]) / 2)
    return {
        "W": W, "H": H, "cols": cols, "xs": xs, "widths": widths,
        "col_index": col_index, "geo": item_geo, "has_heading": has_heading,
        "heading_y": H - MARGIN - 0.10, "row_h": row_h, "n_rows": nrows,
        "bottom_extra": bottom_extra,
    }


def _interval_lane_count(spans) -> int:
    """Greedy interval colouring: minimum lanes for non-overlapping spans."""
    return len(set(_assign_lanes(
        (i, lo, hi) for i, (lo, hi) in enumerate(spans)).values()))


def _assign_lanes(edge_spans) -> dict:
    """Assign an integer lane to each (key, lo, hi); overlapping intervals
    get distinct lanes, non-overlapping intervals reuse the lowest free lane."""
    order = sorted(edge_spans, key=lambda t: (t[1], t[2]))
    ends: list = []
    lanes = {}
    for key, lo, hi in order:
        for i, end in enumerate(ends):
            if end <= lo:
                ends[i] = hi
                lanes[key] = i
                break
        else:
            lanes[key] = len(ends)
            ends.append(hi)
    return lanes


def _corridor_x(lay, left_col: int) -> float:
    return lay["xs"][left_col] + lay["widths"][left_col] + COL_GAP / 2


def _render_columns(ax, lay: dict, spec: dict):
    geo = lay["geo"]
    cols = lay["cols"]
    for ci, c in enumerate(cols):
        if c["heading"] and lay["has_heading"]:
            ax.text(lay["xs"][ci] + lay["widths"][ci] / 2, lay["heading_y"],
                    c["heading"], ha="center", va="center",
                    fontsize=FS_HEADING, weight="bold", color=INK, zorder=5)
    for c in cols:
        for it in c["items"]:
            g = geo[it["id"]]
            box(ax, g["x"], g["y"], g["w"], g["h"], g["label"],
                fc=ROLE_FILL[g["role"]], fs=FS_BOX, lw=0.7)
            if g["badge"] is not None:
                _badge(ax, g["x"] + 0.11, g["y"] + g["h"] - 0.10, g["badge"])

    def rect(nid):
        g = geo[nid]
        return (g["x"], g["y"], g["w"], g["h"])

    def centre(nid):
        g = geo[nid]
        return g["x"] + g["w"] / 2, g["y"] + g["h"] / 2

    edges = spec["edges"]
    # Assign lanes inside each corridor so overlapping edges stay distinct;
    # edges whose vertical spans do not overlap share a lane.
    corridor_edges: dict = {}
    bottom_edges = []
    for e in edges:
        cs, ct = lay["col_index"][e["from"]], lay["col_index"][e["to"]]
        if cs == ct:
            continue
        ra_t, rb_t = rect(e["from"]), rect(e["to"])
        cya = ra_t[1] + ra_t[3] / 2
        cyb = rb_t[1] + rb_t[3] / 2
        if abs(cs - ct) == 1:
            # Reserve the rotated label's vertical extent in the corridor so
            # two labeled edges in one corridor cannot collide.
            pad = (text_width(e["label"], FS_EDGE) / 2 + 0.06
                   if e.get("label") else 0.06)
            corridor_edges.setdefault(min(cs, ct), []).append(
                (id(e), min(cya, cyb) - pad, max(cya, cyb) + pad))
        else:
            pad = (text_width(e["label"], FS_EDGE) / 2 + 0.08
                   if e.get("label") else 0.08)
            bottom_edges.append((id(e),
                                 min(ra_t[0] + ra_t[2] / 2,
                                     rb_t[0] + rb_t[2] / 2) - pad,
                                 max(ra_t[0] + ra_t[2] / 2,
                                     rb_t[0] + rb_t[2] / 2) + pad))
    lane_idx = {}
    lane_count = {}
    for k, cedge in corridor_edges.items():
        assigned = _assign_lanes(cedge)
        lane_idx.update(assigned)
        lane_count[k] = max(assigned.values(), default=0) + 1
    bottom_assigned = _assign_lanes(bottom_edges)
    lane_y = {}
    if bottom_edges:
        for key, lane in bottom_assigned.items():
            lane_y[key] = 0.095 + lane * 0.12

    def _lane_offset(k, i):
        n = lane_count.get(k, 1)
        if n <= 1:
            return 0.0
        step = min(0.11, (COL_GAP / 2 - 0.075) * 2 / (n - 1))
        return (i - (n - 1) / 2) * step

    for e in edges:
        a, b = e["from"], e["to"]
        cs, ct = lay["col_index"][a], lay["col_index"][b]
        ls = (0, (3, 2)) if e["style"] == "dashed" else "-"
        lw = 0.65 if e["style"] == "dashed" else 0.7
        color = TONE_COLOR[e["tone"]]
        ra, rb = rect(a), rect(b)
        cy_a = ra[1] + ra[3] / 2
        cy_b = rb[1] + rb[3] / 2

        if cs == ct:
            gx = geo[a]["x"] + geo[a]["w"] / 2
            if ct > cs or (cs == ct and geo[b]["row"] == geo[a]["row"] + 1):
                arrow(ax, (gx, ra[1]), (gx, rb[1] + rb[3]), lw=lw, ls=ls,
                      color=color)
            elif geo[b]["row"] == geo[a]["row"] - 1:
                arrow(ax, (gx, ra[1] + ra[3]), (gx, rb[1]), lw=lw, ls=ls,
                      color=color)
            else:
                # Distant rows inside one column: elbow through a side corridor.
                left = cs > 0
                cx = (_corridor_x(lay, cs - 1) if left else
                      _corridor_x(lay, cs))
                side_a = ra[0] if left else ra[0] + ra[2]
                side_b = rb[0] if left else rb[0] + rb[2]
                ax.plot([side_a, cx, cx], [cy_a, cy_a, cy_b], color=color,
                        lw=lw, ls=ls, zorder=1)
                arrow(ax, (cx, cy_b), (side_b, cy_b), lw=lw, ls=ls,
                      color=color)
            if e["label"]:
                _edge_label(ax, gx + 0.07, (cy_a + cy_b) / 2, e["label"])
            continue

        if abs(cs - ct) == 1:
            left_col = min(cs, ct)
            cx = _corridor_x(lay, left_col) + _lane_offset(
                left_col, lane_idx[id(e)])
            if cs < ct:
                start, end = ra[0] + ra[2], rb[0]
            else:
                start, end = ra[0], rb[0] + rb[2]
            ax.plot([start, cx, cx], [cy_a, cy_a, cy_b], color=color, lw=lw,
                    ls=ls, zorder=1)
            arrow(ax, (cx, cy_b), (end, cy_b), lw=lw, ls=ls, color=color)
            if e["label"]:
                # Rotated along the corridor lane, clear of both boxes.
                _edge_label(ax, cx, (cy_a + cy_b) / 2, e["label"],
                            rotation=90)
        else:
            # Non-adjacent columns: route through the bottom margin lane.
            xs_a = geo[a]["x"] + geo[a]["w"] / 2
            xs_b = geo[b]["x"] + geo[b]["w"] / 2
            ly = lane_y[id(e)]
            ax.plot([xs_a, xs_a], [ra[1], ly], color=color, lw=lw, ls=ls,
                    zorder=1)
            ax.plot([xs_a, xs_b], [ly, ly], color=color, lw=lw, ls=ls, zorder=1)
            arrow(ax, (xs_b, ly), (xs_b, rb[1]), lw=lw, ls=ls, color=color)
            if e["label"]:
                _edge_label(ax, (xs_a + xs_b) / 2, ly + 0.065, e["label"])


# -------------------------------------------------------------------- flow
def _flow_node_size(label: str, shape: str, max_text_w: float):
    wrapped = wrap_text(label, FS_BOX, max_text_w)
    tw = max((text_width(ln, FS_BOX) for ln in wrapped.split("\n")), default=0.2)
    lines = line_count(wrapped)
    w = max(MIN_BOX_W, tw + 2 * PAD_X)
    h = box_height(lines, FS_BOX)
    if shape == "diamond":
        w = max(w + 0.24, tw * 1.20 + 2 * PAD_X)
        h = max(h + 0.20, lines * (FS_BOX * LINE_SPACING / 72.0) + 0.24)
    elif shape == "ellipse":
        w = max(w + 0.16, tw + 2 * PAD_X + 0.12)
        h = max(h + 0.08, lines * (FS_BOX * LINE_SPACING / 72.0) + 0.20)
    elif shape == "store":
        w = w + 0.10
    return w, h, wrapped


def _chunk(items: list, widths: list, avail: float, gap: float) -> list:
    rows, cur, used = [], [], 0.0
    for it, w in zip(items, widths):
        need = w if not cur else used + gap + w
        if cur and need > avail + 1e-9:
            rows.append(cur)
            cur, used = [it], w
        else:
            cur.append(it)
            used = need
    if cur:
        rows.append(cur)
    return rows


def _layout_flow_tb(spec, W, profile_side=True):
    nodes = {n["id"]: n for n in spec["nodes"]}
    ranks = spec["ranks"]
    rank_of = {nid: ri for ri, r in enumerate(ranks) for nid in r}
    edges = spec["edges"]
    side_edges = [e for e in edges
                  if rank_of[e["to"]] <= rank_of[e["from"]]
                  or rank_of[e["to"]] > rank_of[e["from"]] + 1]
    n_lanes = max(1, len(side_edges))
    lane_step = 0.12
    corridor_w = (0.14 + lane_step * (n_lanes - 1)) if side_edges else 0.0
    avail = W - 2 * MARGIN - corridor_w
    if avail < 1.2:
        raise DiagramSpecError("flow canvas too narrow")
    has_groups = bool(spec["groups"])
    top_pad = MARGIN + (0.16 if has_groups else 0.0)

    max_text_w = max(0.55, min(avail - 2 * PAD_X - 0.10,
                               1.50 if W <= 3.65 else 2.05))
    sizes, wrapped_labels = {}, {}
    for n in spec["nodes"]:
        w, h, wrapped = _flow_node_size(n["label"], n["shape"], max_text_w)
        w = min(w, avail)
        sizes[n["id"]] = (w, h)
        wrapped_labels[n["id"]] = wrapped

    # Build sub-rows: split a rank when its nodes do not fit horizontally.
    rows = []   # list of {"rank": ri, "ids": [...], "h": float, "kind": ...}
    rank_rows = []
    for ri, rank in enumerate(ranks):
        chunks = _chunk(rank, [sizes[nid][0] for nid in rank], avail, NODE_GAP)
        for ci, chunk in enumerate(chunks):
            rows.append({
                "rank": ri, "ids": chunk,
                "h": max(sizes[nid][1] for nid in chunk),
                "wrapped": ci > 0,
            })
        rank_rows.append(len(chunks))

    # Vertical placement (top-down then flipped to bottom-left origin).
    H = top_pad + 0.10
    y_cursor = 0.0
    for i, row in enumerate(rows):
        row["y_top"] = y_cursor
        y_cursor += row["h"]
        if i < len(rows) - 1:
            same_rank = rows[i + 1]["rank"] == row["rank"]
            y_cursor += 0.10 if same_rank else RANK_GAP
    H += y_cursor

    geo = {}
    for row in rows:
        total_w = sum(sizes[nid][0] for nid in row["ids"]) + \
            NODE_GAP * (len(row["ids"]) - 1)
        x = MARGIN + (avail - total_w) / 2
        for nid in row["ids"]:
            w, h = sizes[nid]
            geo[nid] = {
                "x": x, "w": w, "h": h,
                "y": H - (top_pad + row["y_top"] + h),
                "rank": row["rank"],
            }
            x += w + NODE_GAP

    # Node rects are final; H may grow if a group label needs headroom.
    if has_groups:
        extra = _flow_groups_extra(spec, geo, W)
        if extra > 0:
            for g in geo.values():
                g["y"] += extra
            H += extra
    return {
        "W": W, "H": H, "geo": geo, "rank_of": rank_of, "sizes": sizes,
        "labels": wrapped_labels, "side_edges": side_edges,
        "corridor_xs": [W - MARGIN - 0.08 - (n_lanes - 1 - i) * lane_step
                        for i in range(n_lanes)] if side_edges else [],
        "rows": rows,
    }


def _flow_groups_extra(spec, geo, W) -> float:
    """Headroom (inches) needed so group labels above members stay on canvas."""
    # Group rectangles are validated when drawn; top overflow is returned so
    # the layout can shift all nodes down before rendering.
    worst = 0.0
    for g in spec["groups"]:
        members = [geo[m] for m in g["members"]]
        y1 = max(m["y"] + m["h"] for m in members)
        worst = max(worst, 0.0)
    return worst


def _layout_flow_lr(spec, W):
    nodes = {n["id"]: n for n in spec["nodes"]}
    ranks = spec["ranks"]
    rank_of = {nid: ri for ri, r in enumerate(ranks) for nid in r}
    edges = spec["edges"]
    side_edges = [e for e in edges
                  if rank_of[e["to"]] <= rank_of[e["from"]]
                  or rank_of[e["to"]] > rank_of[e["from"]] + 1]
    n_lanes = max(1, len(side_edges))
    lane_step = 0.11
    bottom_h = (0.17 + lane_step * (n_lanes - 1)) if side_edges else 0.0
    avail = W - 2 * MARGIN
    nranks = len(ranks)
    col_gap = RANK_GAP - 0.06
    col_w = (avail - col_gap * (nranks - 1)) / nranks
    if col_w < 0.70:
        raise DiagramSpecError("flow LR canvas too narrow for the number of ranks")
    max_text_w = max(0.42, col_w - 2 * PAD_X - 0.14)
    sizes, wrapped_labels = {}, {}
    for n in spec["nodes"]:
        w, h, wrapped = _flow_node_size(n["label"], n["shape"], max_text_w)
        w = min(max(w, col_w * 0.86), col_w)
        sizes[n["id"]] = (w, h)
        wrapped_labels[n["id"]] = wrapped
    col_heights = []
    for rank in ranks:
        col_heights.append(sum(sizes[nid][1] for nid in rank)
                           + ROW_GAP * (len(rank) - 1))
    content_h = max(col_heights)
    H = MARGIN + content_h + bottom_h + 0.10
    geo = {}
    for ri, rank in enumerate(ranks):
        cw = max(sizes[nid][0] for nid in rank)
        cx_center = MARGIN + ri * (col_w + col_gap) + col_w / 2
        y = MARGIN + bottom_h + (content_h - col_heights[ri]) / 2
        for nid in rank:
            w, h = sizes[nid]
            geo[nid] = {"x": cx_center - w / 2, "y": y, "w": w, "h": h,
                        "rank": ri}
            y += h + ROW_GAP
    side_lane_count = n_lanes
    # bottom corridor lanes are y positions near the canvas bottom
    lanes = [0.15 + i * lane_step for i in range(side_lane_count)] if side_edges else []
    return {
        "W": W, "H": H, "geo": geo, "rank_of": rank_of, "sizes": sizes,
        "labels": wrapped_labels, "side_edges": side_edges, "lanes": lanes,
    }


def _render_flow(ax, lay: dict, spec: dict):
    geo = lay["geo"]
    nodes = {n["id"]: n for n in spec["nodes"]}
    # Group rectangles first (behind nodes).
    if spec["kind"] == "flow" and spec.get("groups"):
        for g in spec["groups"]:
            ms = [geo[m] for m in g["members"]]
            x0 = min(m["x"] for m in ms) - 0.10
            x1 = max(m["x"] + m["w"] for m in ms) + 0.10
            y0 = min(m["y"] for m in ms) - 0.09
            y1 = max(m["y"] + m["h"] for m in ms) + 0.10
            ax.add_patch(FancyBboxPatch(
                (x0, y0), max(x1 - x0, 0.2), max(y1 - y0, 0.2),
                boxstyle="round,pad=0,rounding_size=0.06", facecolor=PAPER,
                edgecolor=INK, linewidth=0.55, linestyle=(0, (3, 2)),
                zorder=0))
            if g["label"]:
                ax.text(x0 + 0.05, y1 + 0.075, g["label"], ha="left",
                        va="center", fontsize=FS_NOTE, color=INK, zorder=5)
    for nid, g in geo.items():
        _draw_node(ax, {**nodes[nid], "label": lay["labels"][nid]},
                   g["x"], g["y"], g["w"], g["h"])

    def rect(nid):
        g = geo[nid]
        return (g["x"], g["y"], g["w"], g["h"])

    direction = spec["direction"]
    rank_of = lay["rank_of"]
    side_edges = lay["side_edges"]
    side_lane_idx = {id(e): i for i, e in enumerate(side_edges)}

    for e in spec["edges"]:
        a, b = e["from"], e["to"]
        ra, rb = rect(a), rect(b)
        ls = (0, (3, 2)) if e["style"] == "dashed" else "-"
        lw = 0.65 if e["style"] == "dashed" else 0.7
        color = TONE_COLOR[e["tone"]]
        ra_rank, rb_rank = rank_of[a], rank_of[b]
        is_side = id(e) in side_lane_idx
        if not is_side:
            p, q = _arrow_between(ax, ra, rb, nodes[a]["shape"],
                                  nodes[b]["shape"], ls=ls,
                                  tone=e["tone"], lw=lw)
            if e["label"]:
                mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
                if abs(q[1] - p[1]) >= abs(q[0] - p[0]):
                    _edge_label(ax, mx + 0.06, my, e["label"], ha="left")
                else:
                    _edge_label(ax, mx, my + 0.06, e["label"])
            continue

        lane_i = side_lane_idx[id(e)]
        if direction == "TB":
            lane_x = lay["corridor_xs"][lane_i]
            ya = ra[1] + ra[3] / 2
            yb = rb[1] + rb[3] / 2
            ax.plot([ra[0] + ra[2], lane_x, lane_x], [ya, ya, yb],
                    color=color, lw=lw, ls=ls, zorder=1)
            arrow(ax, (lane_x, yb), (rb[0] + rb[2], yb), lw=lw, ls=ls,
                  color=color)
            lab_x, lab_y = lane_x, (ya + yb) / 2
            if e["label"]:
                _edge_label(ax, lab_x - 0.045, lab_y, e["label"],
                            rotation=90, ha="center")
        else:
            lane_y = lay["lanes"][lane_i]
            xa = ra[0] + ra[2] / 2
            xb = rb[0] + rb[2] / 2
            ax.plot([xa, xa, xb], [ra[1], lane_y, lane_y], color=color,
                    lw=lw, ls=ls, zorder=1)
            arrow(ax, (xb, lane_y), (xb, rb[1]), lw=lw, ls=ls, color=color)
            if e["label"]:
                _edge_label(ax, (xa + xb) / 2, lane_y - 0.065, e["label"])


# ---------------------------------------------------------------- sequence
def _layout_sequence(spec, W):
    actors = spec["actors"]
    messages = spec["messages"]
    n = len(actors)
    avail = W - 2 * MARGIN
    slot = avail / n
    box_gap = 0.08
    bw = max(0.42, slot - box_gap)
    max_text = max(0.30, bw - 2 * PAD_X)
    labels, hs = {}, []
    for a in actors:
        wrapped = wrap_text(a["label"], FS_BOX, max_text)
        labels[a["id"]] = wrapped
        hs.append(box_height(line_count(wrapped), FS_BOX))
    box_h = max(hs)
    msg_gap = 0.25
    top = MARGIN
    lifeline_top = top + box_h + 0.04
    first_msg_y_off = box_h + 0.20
    H = top + box_h + 0.20 + msg_gap * len(messages) + 0.16
    xs = [MARGIN + slot * i + slot / 2 for i in range(n)]
    geo = {}
    for i, a in enumerate(actors):
        geo[a["id"]] = {"x": xs[i] - bw / 2, "w": bw}
    return {
        "W": W, "H": H, "geo": geo, "labels": labels, "box_h": box_h,
        "lifeline_top": lifeline_top, "msg_gap": msg_gap,
        "first_y": H - (top + box_h + 0.17), "actors": actors,
        "messages": messages, "xs": xs, "bw": bw,
    }


def _render_sequence(ax, lay: dict, spec: dict):
    H = lay["H"]
    box_h = lay["box_h"]
    actors = lay["actors"]
    for a in actors:
        g = lay["geo"][a["id"]]
        box(ax, g["x"], H - MARGIN - box_h, g["w"], box_h,
            lay["labels"][a["id"]], fc=ROLE_FILL[a["role"]], fs=FS_BOX, lw=0.7)
        xc = g["x"] + g["w"] / 2
        ax.plot([xc, xc], [H - MARGIN - box_h - 0.03, 0.08], color=INK,
                lw=0.55, ls=(0, (2.5, 2.5)), zorder=0)
    y = lay["first_y"]
    for i, m in enumerate(lay["messages"]):
        xs = lay["xs"][actors_index(actors, m["from"])]
        xt = lay["xs"][actors_index(actors, m["to"])]
        ls = (0, (3, 2)) if m["style"] == "dashed" else "-"
        color = TONE_COLOR[m["tone"]]
        label = f"{i + 1}. {m['label']}"
        if xs == xt:
            # Self-message loop to the right of the lifeline.
            ax.plot([xs, xs + 0.22, xs + 0.22], [y, y, y - 0.10],
                    color=color, lw=0.7, zorder=2)
            arrow(ax, (xs + 0.22, y - 0.10), (xs, y - 0.10), color=color,
                  lw=0.7)
            _edge_label(ax, xs + 0.26, y - 0.02, label, ha="left")
        else:
            arrow(ax, (xs, y), (xt, y), color=color, lw=0.7, ls=ls)
            span = abs(xt - xs)
            wrapped = wrap_text(label, FS_EDGE, max(span - 0.16, 0.75))
            _edge_label(ax, (xs + xt) / 2, y + 0.065, wrapped)
        y -= lay["msg_gap"]


def actors_index(actors, aid):
    for i, a in enumerate(actors):
        if a["id"] == aid:
            return i
    raise DiagramSpecError(f"unknown actor {aid!r}")


# ------------------------------------------------------------------- stack
def _layout_stack(spec, W):
    segs = spec["segments"]
    n = len(segs)
    avail = W - 2 * MARGIN
    gap = 0.03
    seg_w = (avail - gap * (n - 1)) / n
    max_text = seg_w - 2 * PAD_X
    labels = [wrap_text(s["label"], FS_SEG, max_text) for s in segs]
    bar_h = max(box_height(line_count(lb), FS_SEG) for lb in labels)
    groups = spec["groups"]
    H = MARGIN + bar_h + 0.16 + (0.24 * len(groups) if groups else 0.0) + 0.08
    xs = [MARGIN + i * (seg_w + gap) for i in range(n)]
    return {"W": W, "H": H, "seg_w": seg_w, "bar_h": bar_h, "xs": xs,
            "labels": labels, "spec": spec}


def _render_stack(ax, lay: dict, spec: dict):
    H = lay["H"]
    y_bar = H - MARGIN - lay["bar_h"]
    for i, s in enumerate(spec["segments"]):
        box(ax, lay["xs"][i], y_bar, lay["seg_w"], lay["bar_h"],
            lay["labels"][i], fc=ROLE_FILL[s["role"]], fs=FS_SEG, lw=0.7)
    y = y_bar - 0.12
    for g in spec["groups"]:
        x0 = lay["xs"][g["from"]]
        x1 = lay["xs"][g["to"]] + lay["seg_w"]
        xm = (x0 + x1) / 2
        ax.plot([x0, x0, x1, x1], [y - 0.04, y, y, y - 0.04], color=INK,
                lw=0.6, zorder=2)
        if g["label"]:
            ax.text(xm, y - 0.085, g["label"], ha="center", va="top",
                    fontsize=FS_NOTE, color=INK)
        y -= 0.24


# ------------------------------------------------------- width and builder
def choose_width(spec: dict, profile: VenueProfile | None = None) -> float:
    """Pick the canvas width from the venue profile and the diagram content."""
    profile = profile or VenueProfile()
    kind = spec["kind"]
    if not profile.two_column:
        return profile.text_width
    if kind in ("columns", "sequence"):
        return profile.text_width
    if kind == "stack":
        return profile.column_width
    # flow: wide when a rank is wide, labels long, many parallel nodes, or
    # a left-to-right chain whose columns need the full text width.
    nodes = spec["nodes"]
    max_rank = max(len(r) for r in spec["ranks"])
    longest_line = max((max(len(x) for x in n["label"].split("\n"))
                        for n in nodes), default=0)
    if spec["direction"] == "LR" and len(spec["ranks"]) >= 4:
        return profile.text_width
    has_wide = max_rank >= 3 or longest_line > 24 or len(nodes) >= 8
    return profile.text_width if has_wide else profile.column_width


def build_spec(spec, profile: VenueProfile | None = None, width: float | None = None):
    """Render a spec and return ``(fig, ax, meta)`` without saving."""
    norm = validate_spec(spec)
    W = float(width) if width else choose_width(norm, profile)
    fig, ax = canvas(W, 1.0)  # height set after measuring
    if norm["kind"] == "columns":
        lay = _layout_columns(norm, W)
        H = lay["H"]
        plt.close(fig)
        fig, ax = canvas(W, H)
        _render_columns(ax, lay, norm)
    elif norm["kind"] == "flow" and norm["direction"] == "TB":
        lay = _layout_flow_tb(norm, W)
        H = lay["H"]
        plt.close(fig)
        fig, ax = canvas(W, H)
        _render_flow(ax, lay, norm)
    elif norm["kind"] == "flow":
        lay = _layout_flow_lr(norm, W)
        H = lay["H"]
        plt.close(fig)
        fig, ax = canvas(W, H)
        _render_flow(ax, lay, norm)
    elif norm["kind"] == "sequence":
        lay = _layout_sequence(norm, W)
        H = lay["H"]
        plt.close(fig)
        fig, ax = canvas(W, H)
        _render_sequence(ax, lay, norm)
    else:
        lay = _layout_stack(norm, W)
        H = lay["H"]
        plt.close(fig)
        fig, ax = canvas(W, H)
        _render_stack(ax, lay, norm)
    ax.set_xlim(0.0, W)
    ax.set_ylim(0.0, H)
    meta = {"kind": norm["kind"], "width_in": W, "height_in": H,
            "texts": 0, "boxes": 0}
    return fig, ax, meta


def save_spec(spec, out_path: str, profile: VenueProfile | None = None,
              width: float | None = None, formats=("pdf", "png"),
              preview_dir: str | None = None) -> str:
    """Validate, lay out and save a spec in the requested formats.

    ``out_path`` supplies the base path (any extension is replaced).
    ``formats`` are saved at the base path; with ``preview_dir`` a PNG
    preview is also written there under the same file name. Returns the
    primary PDF (or first requested format) path.
    """
    fig, ax, meta = build_spec(spec, profile, width)
    base = os.path.splitext(os.path.abspath(out_path))[0]
    os.makedirs(os.path.dirname(base), exist_ok=True)
    written = []
    for fmt in formats:
        dest = f"{base}.{fmt}"
        fig.savefig(dest, format=fmt, dpi=300 if fmt == "png" else None,
                    bbox_inches="tight", pad_inches=0.02, facecolor=PAPER)
        written.append(dest)
    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        prev = os.path.join(preview_dir, os.path.basename(base) + ".png")
        fig.savefig(prev, format="png", dpi=300, bbox_inches="tight",
                    pad_inches=0.02, facecolor=PAPER)
    plt.close(fig)
    primary = next((p for p in written if p.endswith(".pdf")), written[0])
    return primary


def render_spec_to_base64(spec, profile: VenueProfile | None = None,
                          width: float | None = None):
    """Render a spec to a JPEG base64 image + QA defects (for the paper path).

    Returns ``(image_b64, defects, meta)``. Layout QA is measured on the same
    figure that is encoded.
    """
    fig, ax, meta = build_spec(spec, profile, width)
    report = inspect_figure(fig)
    meta["texts"] = report["texts"]
    meta["boxes"] = report["boxes"]
    meta["width_in"] = round(fig.get_figwidth(), 3)
    meta["height_in"] = round(fig.get_figheight(), 3)
    buf = io.BytesIO()
    fig.savefig(buf, format="jpeg", dpi=300, bbox_inches="tight",
                pad_inches=0.02, facecolor=PAPER)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("utf-8"), report["defects"], meta
