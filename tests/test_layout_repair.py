import re

from methods.layout_repair import (
    _split_colspec,
    detect_textwidth_cm,
    layout_report_text,
    parse_overfull,
    repair_layout,
)

BROKEN_TEX = r"""\documentclass[conference]{IEEEtran}
\usepackage{booktabs}
\usepackage{url}
\begin{document}
\title{Layout Test}
\begin{table*}
\setlength{\tabcolsep}{4pt}
\begin{tabular}{p{2.1cm} p{4.3cm} r r p{2.0cm} p{4.0cm} p{2.9cm}}
\toprule
Assistant & Backend model & Context window (tokens) & Max output tokens & Knowledge cutoff & Input modalities & API price \\
ChatGPT & \texttt{gpt-5.6-sol} (GPT-5.6 Sol, flagship) & 1,050,000 & 128,000 & Feb 16, 2026 & text, image, audio, video in; text out & \$5 / \$30 per 1M tokens \\
\bottomrule
\end{tabular}
\caption{Backend specs.}
\label{tab:backend}
\end{table*}
See \url{https://support.microsoft.com/en-us/microsoft-365-copilot/frequently-asked-questions-about-voice-features-in-microsoft-365-copilot}.
\end{document}
"""

LOG = (
    "Overfull \\hbox (119.37442pt too wide) in paragraph at lines 8--14\n"
    "Overfull \\hbox (7.41753pt too wide) in paragraph at lines 20--21\n"
    "Underfull \\hbox (badness 10000) in paragraph at lines 3--4\n"
)


def test_parse_overfull():
    got = parse_overfull(LOG)
    assert len(got) == 2
    assert got[0]["pt"] == 119.37442 and got[0]["line_start"] == 8 and got[0]["line_end"] == 14
    assert got[1]["pt"] == 7.41753


def test_detect_textwidth_ieee_conference():
    width, how = detect_textwidth_cm(BROKEN_TEX)
    assert width == 18.19 and "IEEEtran" in how


def test_split_colspec_expands_and_skips_decorations():
    cols = _split_colspec(r">{\raggedright\arraybackslash}p{2.0cm} | *{2}{r} @{}c")
    assert cols == [("p", 2.0), ("r", None), ("r", None), ("c", None)]


def test_repair_wide_table_fits_textwidth():
    new_tex, report = repair_layout(BROKEN_TEX, LOG)
    assert report["changed"]
    assert len(report["repaired_tables"]) == 1
    table = report["repaired_tables"][0]
    assert table["starred"] is True
    assert table["after_total_cm"] <= table["budget_cm"] + 0.01
    assert table["before_total_cm"] > table["budget_cm"]
    assert "r r" not in table["new_colspec"]
    assert "\\usepackage{array}" in new_tex
    assert "\\emergencystretch=3em" in new_tex
    assert "\\UrlBreaks" in new_tex
    assert "\\documentclass[conference]{IEEEtran}" in new_tex


def test_repair_is_idempotent():
    once, _ = repair_layout(BROKEN_TEX, LOG)
    twice, report2 = repair_layout(once, LOG)
    assert twice == once
    assert report2["repaired_tables"] == []


def test_no_log_repairs_estimated_overflow_only():
    _, report = repair_layout(BROKEN_TEX)
    assert len(report["repaired_tables"]) == 1


def test_fitting_table_untouched_without_log():
    tex = BROKEN_TEX.replace(
        "p{2.1cm} p{4.3cm} r r p{2.0cm} p{4.0cm} p{2.9cm}", "p{3cm} p{4cm} p{4cm} p{4cm}"
    )
    new_tex, report = repair_layout(tex)
    assert new_tex == tex
    assert report["repaired_tables"] == []


def test_layout_report_text_mentions_overflow_and_budget():
    _, report = repair_layout(BROKEN_TEX, LOG)
    text = layout_report_text(report)
    assert "119.4pt" in text
    assert "18.19cm" in text
    assert "Overfull" in text


def test_single_column_table_gets_half_budget():
    tex = BROKEN_TEX.replace("table*", "table").replace(
        "p{2.1cm} p{4.3cm} r r p{2.0cm} p{4.0cm} p{2.9cm}", "p{4cm} p{4cm} p{4cm}"
    )
    _, report = repair_layout(tex)
    assert report["repaired_tables"]
    assert report["repaired_tables"][0]["budget_cm"] < 10.0
    assert report["repaired_tables"][0]["after_total_cm"] <= report["repaired_tables"][0]["budget_cm"] + 0.01


def test_broken_colspecs_from_real_paper_repair():
    tex2 = BROKEN_TEX.replace(
        "\\begin{tabular}{p{2.1cm} p{4.3cm} r r p{2.0cm} p{4.0cm} p{2.9cm}}",
        "\\begin{tabular}{p{2.1cm} p{4.3cm} r r p{2.0cm} p{4.0cm} p{2.9cm}}",
    )
    new_tex, report = repair_layout(tex2, LOG)
    m = re.search(r"\\begin\{tabular\}\{(.+)\}\n", new_tex)
    assert m and "raggedright" in m.group(1)
    widths = [float(x) for x in re.findall(r"p\{([\d.]+)cm\}", m.group(1))]
    assert len(widths) == 7
    assert sum(widths) + 2 * 7 * 4 * 0.03514559 <= 18.19 + 0.05
