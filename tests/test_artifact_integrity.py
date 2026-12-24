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

"""A truncated paper is not a paper: every such artifact must fail loudly.

Run:  python tests/test_artifact_integrity.py

Covers the failure that made a whole run produce garbage: a generation cut off
mid-stream was written as `final_refined_paper.tex`, copied over
`final_paper.pdf` (header `b'```la'`), and the LaTeX/pipeline steps reported
errors four layers away from the cause.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import methods.artifacts as artifacts  # noqa: E402
import utils.paper_banana_utils as pb  # noqa: E402
from utils.pdf_utils import (  # noqa: E402
    LatexSourceIncomplete,
    PdfArtifactInvalid,
    assert_complete_latex,
    assert_pdf_artifact,
    strip_markdown_fence,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

COMPLETE = (
    "\\documentclass[conference]{IEEEtran}\n"
    "\\begin{document}\n"
    "\\section{Introduction}\nText.\n"
    "\\end{document}\n"
)


def _truncated() -> str:
    """The shape of a cut-off generation: a fence, and no \\end{document}."""
    return "```latex\n" + COMPLETE[: int(len(COMPLETE) * 0.7)]


def _expect_incomplete(text: str, where: str) -> str:
    try:
        assert_complete_latex(text, where)
    except LatexSourceIncomplete as e:
        return str(e)
    raise AssertionError(f"{where}: truncated LaTeX was accepted: {text[-80:]!r}")


# ---------------------------------------------------------------------------
# Test 1: a truncated document is rejected and the message says why
# ---------------------------------------------------------------------------
def test_truncated_latex_rejected():
    message = _expect_incomplete(_truncated(), "truncated")
    assert "truncated" in message, message
    assert "\\end{document}" in message, message

    # Known-bad body with no document at all (the old refinement fallback).
    _expect_incomplete("\\section{Intro}\nText.\n", "body-only")
    _expect_incomplete("", "empty")
    print(f"TEST 1 PASS: truncated/partial LaTeX rejected ({message[:70]}...)")


# ---------------------------------------------------------------------------
# Test 2: the markdown fence never reaches the file
# ---------------------------------------------------------------------------
def test_fence_is_stripped():
    doc = "```latex\n" + COMPLETE + "```\n"
    cleaned = assert_complete_latex(doc, "fenced")
    assert cleaned.startswith("\\documentclass"), cleaned[:40]
    assert "```" not in cleaned, cleaned[:40]
    assert strip_markdown_fence("```latex\nABC").strip() == "ABC"
    print("TEST 2 PASS: ```latex fences stripped before validation and write")


# ---------------------------------------------------------------------------
# Test 3: a .tex copied over a .pdf is rejected
# ---------------------------------------------------------------------------
def test_tex_masquerading_as_pdf_rejected():
    with tempfile.TemporaryDirectory() as d:
        fake = os.path.join(d, "final_paper.pdf")
        with open(fake, "wb") as f:
            f.write(b"```la\\documentclass{article}")
        try:
            assert_pdf_artifact(fake, "fake pdf")
        except PdfArtifactInvalid as e:
            assert "not a PDF" in str(e), str(e)
        else:
            raise AssertionError("a .tex file was accepted as a PDF")

        empty = os.path.join(d, "empty.pdf")
        open(empty, "wb").close()
        try:
            assert_pdf_artifact(empty, "empty pdf")
        except PdfArtifactInvalid as e:
            assert "empty" in str(e), str(e)
        else:
            raise AssertionError("an empty file was accepted as a PDF")

        try:
            assert_pdf_artifact(os.path.join(d, "missing.pdf"), "missing pdf")
        except PdfArtifactInvalid as e:
            assert "not found" in str(e), str(e)
        else:
            raise AssertionError("a missing file was accepted as a PDF")
    print("TEST 3 PASS: non-PDF, empty and missing PDF artifacts rejected")


# ---------------------------------------------------------------------------
# Test 4: artifacts.final_tex_path only accepts the refined, complete paper
# ---------------------------------------------------------------------------
def test_final_tex_path_rejects_draft_and_truncated():
    with tempfile.TemporaryDirectory() as base:
        draft_dir = os.path.join(base, "latex_writeup")
        os.makedirs(draft_dir)
        with open(os.path.join(draft_dir, "raw_draft_paper.tex"), "w", encoding="utf-8") as f:
            f.write(COMPLETE)
        try:
            artifacts.final_tex_path(base)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("the pre-refinement draft was used as the final paper")

        workdir = os.path.join(base, "content_refinement_workdir")
        os.makedirs(workdir)
        final = os.path.join(workdir, "final_refined_paper.tex")
        with open(final, "w", encoding="utf-8") as f:
            f.write(_truncated())
        try:
            artifacts.final_tex_path(base)
        except LatexSourceIncomplete:
            pass
        else:
            raise AssertionError("a truncated refinement output was accepted")

        with open(final, "w", encoding="utf-8") as f:
            f.write(COMPLETE)
        assert artifacts.final_tex_path(base) == final
    print("TEST 4 PASS: final_tex_path refuses drafts and truncated output")


# ---------------------------------------------------------------------------
# Test 5: the plot data guard ignores layout/styling numbers
# ---------------------------------------------------------------------------
def test_plot_guard_uses_measured_data_only():
    description = (
        "Figure size 7.2 x 3.6 in, subplots_adjust(left=0.07, right=0.99, "
        "top=0.74, bottom=0.28), rotation=45, fontsize 8.5, bar width 0.62. "
        "Panel (a) values [1050, 1048.6, None]; panel (b) values [128, 65.5]."
    )
    data_context = (
        "ChatGPT context window: 1050k tokens; Gemini: 1048.6k tokens; "
        "ChatGPT max output: 128k; Gemini max output: 65.5k"
    )
    expected = pb._expected_decimal_values(description, data_context)
    assert expected == [65.5, 1048.6], expected
    # Styling decimals from the description are never demanded from the code.
    assert 3.6 not in expected and 8.5 not in expected and 0.07 not in expected

    code_ok = "values = [1048.6, 65.5, 1050, 128]\n"
    assert pb._missing_data_values(description, code_ok, data_context) == []

    code_bad = "values = [941.0, 65.5, 1050, 128]\n"
    missing = pb._missing_data_values(description, code_bad, data_context)
    assert missing == [1048.6], missing
    print("TEST 5 PASS: guard requires measured values only (no figsize/fontsize)")


# ---------------------------------------------------------------------------
# Test 6: the safety check inspects the AST, not the text
# ---------------------------------------------------------------------------
def test_safety_check_ignores_label_text():
    labelled = (
        "import matplotlib.pyplot as plt\n"
        "fig, ax = plt.subplots()\n"
        "ax.set_title('Open (weights) models')\n"
        "ax.text(0.1, 0.1, 'open(s)ource')\n"
    )
    assert pb._disallowed_code_reason(labelled) is None

    assert pb._disallowed_code_reason("import os\nos.system('x')\n").startswith("imports")
    assert pb._disallowed_code_reason("from subprocess import run\n").startswith("imports")
    assert pb._disallowed_code_reason("open('/etc/passwd').read()\n") == "calls open()"
    assert pb._disallowed_code_reason("eval('1')\n") == "calls eval()"
    # Unparseable code is reported by the syntax step, not mistaken for unsafe.
    assert pb._disallowed_code_reason("ax.set_title('unterminated\n") is None
    print("TEST 6 PASS: label text no longer trips the import/call guard")


def main():
    test_truncated_latex_rejected()
    test_fence_is_stripped()
    test_tex_masquerading_as_pdf_rejected()
    test_final_tex_path_rejects_draft_and_truncated()
    test_plot_guard_uses_measured_data_only()
    test_safety_check_ignores_label_text()
    print("\nALL 6 ARTIFACT-INTEGRITY TESTS PASSED")


if __name__ == "__main__":
    main()
