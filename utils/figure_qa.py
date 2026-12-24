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

"""Deterministic layout QA for rendered matplotlib figures.

The LLM critic only sees a raster image and is free to say "looks fine". This
gate measures the rendered artists instead: every visible text's window extent
is compared with the box (patch) it sits in, with every other text, and with
the figure canvas. A defect list is returned as structured records and as a
prompt-ready block that is fed back into the code-repair round.

No LLM, no heuristics about meaning: if a label spills out of its box or two
labels collide, the pixel extents say so.
"""

from __future__ import annotations

from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.text import Text

_DEFAULT_TOL_PX = 1.5


def _box_artists(ax):
    return [
        p for p in ax.patches
        if isinstance(p, (FancyBboxPatch, Rectangle)) and p.get_visible()
    ]


def _collect_texts(ax) -> list[Text]:
    out: list[Text] = list(ax.texts)
    if not ax.axison:
        # axis("off"): tick/axis label artists still exist but never render.
        leg = ax.get_legend()
        if leg is not None:
            out.extend(leg.get_texts())
        return out
    for getter in ("get_xticklabels", "get_yticklabels"):
        try:
            out.extend(getattr(ax, getter)())
        except Exception:
            pass
    for axis in (ax.xaxis, ax.yaxis):
        out.append(axis.label)
        out.append(axis.get_offset_text())
    leg = ax.get_legend()
    if leg is not None:
        out.extend(leg.get_texts())
    return out


def _visible_text(t: Text) -> bool:
    try:
        return bool(t.get_visible()) and bool((t.get_text() or "").strip())
    except Exception:
        return False


def inspect_figure(fig, tol_px: float = _DEFAULT_TOL_PX) -> dict:
    """Measure text-vs-box overflow, text collisions and canvas clipping.

    Returns ``{"ok": bool, "defects": [...], "texts": n, "boxes": n}``.
    Defect records: ``{"kind", "text", "detail"}`` where kind is one of
    ``text_overflow``, ``text_overlap``, ``text_clipped`` or
    ``axes_clipped``. Inspection never raises on odd artists: unmeasurable
    artists are skipped.
    """
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    dpi = fig.dpi
    defects: list[dict] = []
    texts_checked = 0
    boxes_checked = 0

    fig_w, fig_h = fig.bbox.width, fig.bbox.height

    for ax in fig.axes:
        if not ax.get_visible():
            continue
        boxes = []
        for p in _box_artists(ax):
            try:
                bb = p.get_window_extent(renderer)
            except Exception:
                continue
            boxes.append((bb, bb.width * bb.height))
        boxes_checked += len(boxes)

        measured = []
        for t in _collect_texts(ax):
            if not _visible_text(t):
                continue
            try:
                bb = t.get_window_extent(renderer)
            except Exception:
                continue
            if bb.width <= 0 or bb.height <= 0:
                continue
            measured.append((t, bb))
        texts_checked += len(measured)

        for t, bb in measured:
            txt = " ".join(t.get_text().split())
            short = txt if len(txt) <= 48 else txt[:45] + "..."

            # 1) text overflowing the box it sits in (smallest box holding the
            #    text's centre; free-floating labels have no containing box).
            cx, cy = (bb.x0 + bb.x1) / 2.0, (bb.y0 + bb.y1) / 2.0
            containing = [
                (area, box_bb) for box_bb, area in boxes
                if box_bb.x0 <= cx <= box_bb.x1 and box_bb.y0 <= cy <= box_bb.y1
            ]
            if containing:
                _, box_bb = min(containing, key=lambda item: item[0])
                left = box_bb.x0 - bb.x0
                right = bb.x1 - box_bb.x1
                bottom = box_bb.y0 - bb.y0
                top = bb.y1 - box_bb.y1
                worst = max(left, right, bottom, top)
                if worst > tol_px:
                    sides = []
                    if left > tol_px:
                        sides.append(f"left by {left:.0f}px")
                    if right > tol_px:
                        sides.append(f"right by {right:.0f}px")
                    if bottom > tol_px:
                        sides.append(f"bottom by {bottom:.0f}px")
                    if top > tol_px:
                        sides.append(f"top by {top:.0f}px")
                    defects.append({
                        "kind": "text_overflow",
                        "text": txt[:120],
                        "detail": (
                            f"label '{short}' spills out of its box "
                            f"({', '.join(sides)}; worst {worst:.0f}px)"
                        ),
                    })
            else:
                # 2) free label clipped by the canvas edge.
                over_l = -bb.x0
                over_r = bb.x1 - fig_w
                over_b = -bb.y0
                over_t = bb.y1 - fig_h
                worst = max(over_l, over_r, over_b, over_t)
                if worst > max(tol_px, 2.0):
                    defects.append({
                        "kind": "text_clipped",
                        "text": txt[:120],
                        "detail": (
                            f"label '{short}' is {worst:.0f}px outside the "
                            f"figure canvas"
                        ),
                    })

        # 3) pairwise label collisions.
        for i in range(len(measured)):
            ti, bi = measured[i]
            for j in range(i + 1, len(measured)):
                tj, bj = measured[j]
                ix0, ix1 = max(bi.x0, bj.x0), min(bi.x1, bj.x1)
                iy0, iy1 = max(bi.y0, bj.y0), min(bi.y1, bj.y1)
                ow, oh = ix1 - ix0, iy1 - iy0
                if ow > tol_px and oh > tol_px:
                    a = " ".join(ti.get_text().split())[:48]
                    b = " ".join(tj.get_text().split())[:48]
                    defects.append({
                        "kind": "text_overlap",
                        "text": f"{a} | {b}",
                        "detail": (
                            f"labels '{a}' and '{b}' overlap by "
                            f"{ow:.0f}px x {oh:.0f}px"
                        ),
                    })

        # 4) axes (plot frame + tick labels + axis labels) past the canvas.
        try:
            ax_bb = ax.get_tightbbox(renderer)
            if ax_bb is not None:
                over = max(
                    -ax_bb.x0,
                    ax_bb.x1 - fig_w,
                    -ax_bb.y0,
                    ax_bb.y1 - fig_h,
                )
                if over > max(tol_px, 2.0):
                    defects.append({
                        "kind": "axes_clipped",
                        "text": "",
                        "detail": (
                            f"axes content is {over:.0f}px outside the figure "
                            f"canvas (tighten layout or enlarge the figure)"
                        ),
                    })
        except Exception:
            pass

    # Stable order: overflow first, then overlap, then clipping.
    order = {"text_overflow": 0, "text_overlap": 1, "text_clipped": 2, "axes_clipped": 3}
    defects.sort(key=lambda d: (order.get(d["kind"], 9), d["text"]))
    return {
        "ok": not defects,
        "defects": defects,
        "texts": texts_checked,
        "boxes": boxes_checked,
    }


def format_defects(report: dict, limit: int = 8) -> str:
    """Prompt-ready text describing the layout defects (empty if ok)."""
    defects = (report or {}).get("defects") or []
    if not defects:
        return ""
    lines = [
        "RENDERED-LAYOUT QA FAILED (measured on the rendered figure, not an opinion):",
    ]
    for d in defects[:limit]:
        lines.append(f"- [{d['kind']}] {d['detail']}")
    if len(defects) > limit:
        lines.append(f"- ... and {len(defects) - limit} more")
    lines.append(
        "Fix every item: shorten the label or let the box primitive fit it, "
        "enlarge/reposition the box, and keep every label inside the figure. "
        "Then rewrite the complete code."
    )
    return "\n".join(lines)
