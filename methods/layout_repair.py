"""Deterministic LaTeX layout inspection and repair (stdlib only).

The compile log is ground truth for layout: an ``Overfull \\hbox`` wider than
a few points means a table (or URL) spills past the text block. This module
parses those warnings, identifies the offending ``tabular`` colspecs, and
rewrites them so the columns fit the page budget (``\\textwidth`` for
``table*``, one column for ``table``), converting ``r``/``l``/``c`` columns to
ragged-right ``p`` columns that can wrap. No LLM is involved; the refinement
agent falls back to the LLM only for overflows this cannot fix.
"""

from __future__ import annotations

import os
import re

DEFAULT_OVERFULL_PT = float(os.environ.get("PAPER_LAYOUT_OVERFULL_PT", "5"))

_UNIT_CM = {"cm": 1.0, "mm": 0.1, "in": 2.54, "pt": 0.03514559, "pc": 0.4210099, "bp": 0.0352778}
_OVERFULL_RE = re.compile(
    r"Overfull \\hbox \(([\d.]+)pt too wide\)"
    r"(?: in paragraph at lines? (\d+)(?:--(\d+))?)?"
)

# Average proportional character width (cm) at 10pt, scaled by font size.
_CHAR_W_CM = {"scriptsize": 0.116, "footnotesize": 0.132, "small": 0.149, "normalsize": 0.165}
_SIZE_RE = re.compile(r"\\(scriptsize|footnotesize|small|normalsize|large|Large)\b")


def parse_overfull(log_text: str) -> list[dict]:
    """All Overfull \\hbox warnings in a pdflatex log, as dicts."""
    found = []
    for m in _OVERFULL_RE.finditer(log_text or ""):
        start = int(m.group(2)) if m.group(2) else None
        end = int(m.group(3)) if m.group(3) else start
        found.append({"pt": float(m.group(1)), "line_start": start, "line_end": end})
    return sorted(found, key=lambda d: -d["pt"])


def _explicit_textwidth_cm(tex: str) -> float | None:
    m = re.search(r"\\setlength\{\\textwidth\}\{([\d.]+)(cm|mm|in|pt|pc|bp)\}", tex)
    if m:
        return float(m.group(1)) * _UNIT_CM[m.group(2)]
    return None


def detect_textwidth_cm(tex: str) -> tuple[float, str]:
    """(textwidth_cm, how_it_was_determined) for the page budget maths."""
    env = os.environ.get("PAPER_TEXTWIDTH_CM")
    if env:
        try:
            return float(env), "PAPER_TEXTWIDTH_CM"
        except ValueError:
            pass
    explicit = _explicit_textwidth_cm(tex)
    if explicit:
        return explicit, "explicit \\textwidth in source"
    if "IEEEtran" in tex:
        if "conference" in tex:
            return 18.19, "IEEEtran conference default (7.16in)"
        return 17.78, "IEEEtran journal default (7.0in)"
    return 15.0, "generic fallback 15.0cm (set PAPER_TEXTWIDTH_CM to override)"


def _font_char_w_cm(tex: str, span: str) -> float:
    m = _SIZE_RE.search(span)
    name = m.group(1) if m else "normalsize"
    width = _CHAR_W_CM.get(name, 0.20)
    cls = re.search(r"\\documentclass(?:\[(\d+)pt\])?", tex)
    if cls and cls.group(1):
        width *= int(cls.group(1)) / 10.0
    return width


def _clean_cell(cell: str) -> str:
    cell = re.sub(r"\\(?:texttt|textbf|textit|emph|textrm|text|mbox)\{([^{}]*)\}", r"\1", cell)
    cell = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?(?:\{([^{}]*)\})?", r"\1", cell)
    cell = cell.replace("$", "").replace("~", " ").replace("\\&", "&").replace("\\%", "%")
    cell = re.sub(r"\\(toprule|midrule|bottomrule|hline)\b", " ", cell)
    return re.sub(r"\s+", " ", cell).strip()


def _cell_tokens(cell: str, char_w: float) -> tuple[float, float]:
    """(single-line width cm, longest unbreakable token width cm) for a cell."""
    mono_parts = re.findall(r"\\texttt\{([^{}]*)\}", cell)
    plain = _clean_cell(cell)
    line_w = len(plain) * char_w
    tok_w = 0.0
    for tok in plain.split():
        tok_w = max(tok_w, len(tok) * char_w)
    for tok in " ".join(mono_parts).split():
        tok_w = max(tok_w, len(tok) * char_w * 1.25)
        line_w = max(line_w, len(tok) * char_w * 1.25)
    # TeX can break after '/' and '-', so tokens split there are breakable.
    for tok in re.split(r"[/-]", plain):
        tok = tok.strip()
        if tok:
            tok_w = min(tok_w, max(tok_w, len(tok) * char_w)) if tok_w else tok_w
    return line_w, tok_w


def _split_colspec(spec: str) -> list[tuple[str, float | None]]:
    """Parse a tabular colspec into (kind, width_cm|None) columns."""
    cols: list[tuple[str, float | None]] = []
    i, n = 0, len(spec)
    while i < n:
        ch = spec[i]
        if ch.isspace() or ch == "|":
            i += 1
            continue
        if spec.startswith("@{", i) or spec.startswith("!{", i) or spec.startswith(">{", i):
            depth, j = 0, i + 1
            while j < n:
                if spec[j] == "{":
                    depth += 1
                elif spec[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            i = j + 1
            continue
        if spec.startswith("*{", i):
            m = re.match(r"\*\{(\d+)\}\{", spec[i:])
            if m:
                depth, j = 0, i + m.end() - 1
                while j < n:
                    if spec[j] == "{":
                        depth += 1
                    elif spec[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                sub = _split_colspec(spec[i + m.end():j])
                cols.extend(sub * int(m.group(1)))
                i = j + 1
                continue
            i += 1
            continue
        if ch in "lcrpmbX":
            width = None
            j = i + 1
            if j < n and spec[j] == "{":
                depth, k = 0, j
                while k < n:
                    if spec[k] == "{":
                        depth += 1
                    elif spec[k] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    k += 1
                inner = spec[j + 1:k].strip()
                wm = re.match(r"([\d.]+)(cm|mm|in|pt|pc|bp)$", inner)
                if wm:
                    width = float(wm.group(1)) * _UNIT_CM[wm.group(2)]
                i = k + 1
            else:
                i = j
            cols.append((ch, width))
            continue
        i += 1
    return cols


def _tabular_blocks(tex: str) -> list[dict]:
    blocks = []
    floats = [
        (m.start(), m.end(), m.group(1).endswith("*"))
        for m in re.finditer(r"\\begin\{(table\*?)\}.*?\\end\{\1\}", tex, re.S)
    ]
    for m in re.finditer(r"\\begin\{tabular\*?\}(?:\s*\[[^\]]*\])?\s*\{", tex):
        depth, j = 0, m.end() - 1
        while j < len(tex):
            if tex[j] == "{":
                depth += 1
            elif tex[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        spec = tex[m.end():j]
        end_m = re.search(r"\\end\{tabular\*?\}", tex[j:])
        if not end_m:
            continue
        body_start, body_end = j + 1, j + end_m.start()
        starred, float_span = False, None
        for fs, fe, fz in floats:
            if fs <= m.start() < fe:
                starred, float_span = fz, (fs, fe)
                break
        blocks.append({
            "spec": spec,
            "spec_span": (m.end(), j),
            "tab_start": m.start(),
            "body": tex[body_start:body_end],
            "starred": starred,
            "float_span": float_span,
            "line_start": tex.count("\n", 0, m.start()) + 1,
            "line_end": tex.count("\n", 0, body_end) + 1,
        })
    return blocks


def _column_estimates(body: str, cols: list[tuple[str, float | None]], char_w: float):
    rows = re.split(r"\\\\", body)
    cells = [
        re.split(r"(?<!\\)&", row)
        for row in rows
        if _clean_cell(re.sub(r"\\(?:toprule|midrule|bottomrule|hline)\b", "", row))
    ]
    desired, floors = [], []
    for ci, (kind, width) in enumerate(cols):
        line_w, tok_w = 0.0, 0.0
        for row in cells:
            if ci < len(row):
                lw, tw = _cell_tokens(row[ci], char_w)
                line_w, tok_w = max(line_w, lw), max(tok_w, tw)
        floors.append(max(tok_w, 0.8))
        if width is not None:
            desired.append(width)
        elif kind == "X":
            desired.append(max(line_w, floors[-1] * 2))
        else:
            desired.append(max(line_w, floors[-1]))
    return desired, floors


def _fit_widths(desired: list[float], floors: list[float], budget_cols: float):
    total = sum(desired)
    if total <= budget_cols:
        return list(desired), 1.0
    scale = budget_cols / total
    widths = [max(floors[i], desired[i] * scale) for i in range(len(desired))]
    if sum(widths) > budget_cols and sum(floors) > 0:
        # Floors alone bust the budget: squeeze proportionally (last resort).
        fs = budget_cols / sum(floors)
        widths = [f * fs for f in floors]
    return widths, scale


def repair_layout(tex: str, log_text: str | None = None, threshold_pt: float | None = None) -> tuple[str, dict]:
    """Rewrite overflowing tabular colspecs to fit the page budget.

    With a log, only tables intersecting a significant Overfull warning are
    touched; without one, every table whose estimated width busts its budget
    is repaired. Returns (new_tex, report).
    """
    if threshold_pt is None:
        threshold_pt = DEFAULT_OVERFULL_PT
    overfulls = parse_overfull(log_text) if log_text else []
    significant = [o for o in overfulls if o["pt"] > threshold_pt]
    textwidth_cm, tw_how = detect_textwidth_cm(tex)
    single_cm = textwidth_cm / 2 - 0.35

    def _intersects(block) -> bool:
        return any(
            o["line_start"] is not None
            and o["line_start"] <= block["line_end"]
            and block["line_start"] <= (o["line_end"] or o["line_start"])
            for o in significant
        )

    report = {
        "overfull": overfulls,
        "significant_overfull": significant,
        "textwidth_cm": round(textwidth_cm, 2),
        "textwidth_how": tw_how,
        "repaired_tables": [],
        "skipped_tables": [],
        "preamble_added": [],
        "changed": False,
    }
    new_tex = tex
    # Work back-to-front so spans stay valid while splicing.
    for block in reversed(_tabular_blocks(tex)):
        budget = textwidth_cm if block["starred"] else single_cm
        span_text = (
            tex[block["float_span"][0]:block["float_span"][1]] if block["float_span"] else block["body"]
        )
        char_w = _font_char_w_cm(tex, span_text)
        cols = _split_colspec(block["spec"])
        if not cols:
            continue
        desired, floors = _column_estimates(block["body"], cols, char_w)
        sep_m = None
        sep_span = None
        if block["float_span"]:
            fs = block["float_span"][0]
            head = tex[fs:block["tab_start"]]
            sep_matches = list(re.finditer(r"\\setlength\{\\tabcolsep\}\{([\d.]+)pt\}", head))
            if sep_matches:
                sep_m = sep_matches[-1]
                sep_span = (fs + sep_m.start(1), fs + sep_m.end(1))
        tabcolsep_pt = float(sep_m.group(1)) if sep_m else 6.0
        seps_cm = 2 * len(cols) * tabcolsep_pt * _UNIT_CM["pt"]
        est_total = sum(desired) + seps_cm
        targeted = _intersects(block) if log_text else est_total > budget
        if est_total <= budget and not targeted:
            continue
        if log_text and not targeted:
            continue
        if (
            est_total <= budget
            and targeted
            and all(kind in "pmb" for kind, _ in cols)
            and all(w >= f - 1e-9 for w, f in zip(desired, floors))
        ):
            report["skipped_tables"].append({
                "line_start": block["line_start"],
                "reason": "already fits budget with wrapping columns",
            })
            continue
        if "*" in block["spec"] and not targeted:
            report["skipped_tables"].append({"line_start": block["line_start"], "reason": "repeat colspec"})
            continue

        new_sep_pt = tabcolsep_pt
        widths, scale = _fit_widths(desired, floors, budget - 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"])
        if sum(widths) + 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"] > budget and new_sep_pt > 3.0:
            new_sep_pt = 3.0
            widths, scale = _fit_widths(desired, floors, budget - 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"])
        if sum(widths) + 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"] > budget and new_sep_pt > 2.0:
            new_sep_pt = 2.0
            widths, scale = _fit_widths(desired, floors, budget - 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"])

        widths = [max(w, 0.5) for w in widths]
        widths = [round(w, 2) for w in widths]
        excess = sum(widths) + 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"] - budget
        if excess > 0:
            widest = max(range(len(widths)), key=lambda i: widths[i])
            widths[widest] = round(max(widths[widest] - excess - 0.01, 0.5), 2)
        new_spec = " ".join(
            f">{{\\raggedright\\arraybackslash}}p{{{w}cm}}" for w in widths
        )
        s, e = block["spec_span"]
        new_tex = new_tex[:s] + new_spec + new_tex[e:]
        if sep_span:
            ss, ee = sep_span
            new_tex = new_tex[:ss] + f"{new_sep_pt:g}" + new_tex[ee:]
        else:
            insert_at = block["tab_start"]
            new_tex = (
                new_tex[:insert_at]
                + f"\\setlength{{\\tabcolsep}}{{{new_sep_pt:g}pt}}\n"
                + new_tex[insert_at:]
            )
        report["repaired_tables"].append({
            "line_start": block["line_start"],
            "line_end": block["line_end"],
            "starred": block["starred"],
            "budget_cm": round(budget, 2),
            "before_total_cm": round(est_total, 2),
            "after_total_cm": round(sum(widths) + 2 * len(cols) * new_sep_pt * _UNIT_CM["pt"], 2),
            "tabcolsep_pt": new_sep_pt,
            "old_colspec": " ".join(block["spec"].split()),
            "new_colspec": new_spec,
        })
        report["changed"] = True

    if report["changed"] or significant:
        additions = []
        if "\\usepackage{array}" not in new_tex and "\\begin{tabular}" in new_tex:
            additions.append("\\usepackage{array}")
        if "\\emergencystretch" not in new_tex:
            additions.append("\\emergencystretch=3em")
        if ("\\usepackage{url}" in new_tex or "\\url{" in new_tex) and "\\UrlBreaks" not in new_tex and "\\usepackage{hyperref}" not in new_tex:
            additions.append("\\makeatletter\\g@addto@macro{\\UrlBreaks}{\\UrlOrds}\\makeatother")
        if additions and "\\begin{document}" in new_tex:
            new_tex = new_tex.replace(
                "\\begin{document}", "\n".join(additions) + "\n\\begin{document}", 1
            )
            report["preamble_added"].extend(additions)
            report["changed"] = True
    return new_tex, report


def layout_report_text(report: dict) -> str:
    """Prompt-ready summary of layout defects and repairs for the LLM agents."""
    lines = ["DETERMINISTIC LAYOUT REPORT (from the pdflatex log, ground truth):"]
    if not report.get("significant_overfull"):
        lines.append("- No significant Overfull \\hbox warnings detected.")
    for o in report.get("significant_overfull", []):
        where = (
            f" at source lines {o['line_start']}-{o['line_end']}"
            if o["line_start"] is not None
            else ""
        )
        lines.append(f"- Overfull \\hbox {o['pt']:.1f}pt too wide{where}: content spills past the text margin.")
    for t in report.get("repaired_tables", []):
        lines.append(
            f"- Table at lines {t['line_start']}-{t['line_end']} was auto-repaired: estimated width "
            f"{t['before_total_cm']}cm -> {t['after_total_cm']}cm (budget {t['budget_cm']}cm, "
            f"\\tabcolsep {t['tabcolsep_pt']}pt, ragged-right p-columns)."
        )
    for s in report.get("skipped_tables", []):
        lines.append(f"- Table at line {s['line_start']} skipped ({s['reason']}); fix manually.")
    lines.append(
        "RULES for tables you write or revise: a table* must satisfy "
        "sum(p-column widths) + 2*\\tabcolsep*ncols <= \\textwidth "
        f"({report.get('textwidth_cm')}cm here); a single-column table* or table gets about half. "
        "Prefer p-columns over r/l/c for any cell that may wrap, use \\footnotesize/\\scriptsize "
        "for wide tables, and never rely on \\resizebox to shrink text below 7pt."
    )
    return "\n".join(lines)
