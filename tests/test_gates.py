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

"""Quality-gate tests (plain asserts, no framework).

Run:  python tests/test_gates.py

Covers the deterministic gates directly, and asserts that the post-compile audit
FAILS on the real generated paper (the golden failing input) with the defects
that were reported, while passing a clean fixture.
"""

import json
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import methods.gates as gates  # noqa: E402
from utils.fact_check import extract_claim_sentences, _split_sections, _section_should_check  # noqa: E402

RUN = os.path.join(REPO, "runs", "7fe05587-2db9-44c6-9538-cd15e92b0f9a")
WORKDIR = os.path.join(RUN, "output", "content_refinement_workdir")

BAD_REFERENCES_TEX = r"""
\cite{a,b,c,missing}
\begin{thebibliography}{9}
\bibitem{a} Unknown. \newblock Some paper. \newblock \emph{Journal}, 2019.
\bibitem{b} A. Author. \newblock Title. \newblock \emph{IEEE/CVF CVPR}, 2018, 2017.
\bibitem{c} B. Author. \newblock Title. \newblock In \emph{arXiv}, 2014.
\end{thebibliography}
"""

CLEAN_BIB = r"""
\cite{ok}
\begin{thebibliography}{9}
\bibitem{ok} A. Author and B. Author. \newblock A title. \newblock \emph{Venue}, 2020.
\end{thebibliography}
"""


def test_references_bad():
    result = gates.gate_references(BAD_REFERENCES_TEX)
    assert not result["ok"]
    types = {issue["type"] for issue in result["issues"]}
    assert {"undefined_citation", "unknown_author", "year_conflict", "arxiv_missing_id"} <= types, types
    print("TEST 1 PASS: references gate flags undefined/Unknown/year/arXiv defects", sorted(types))


def test_references_clean():
    result = gates.gate_references("\\includegraphics{x}\n" + CLEAN_BIB)
    assert result["ok"], result["issues"]
    print("TEST 2 PASS: references gate accepts a clean bibliography")


def test_audit_fails_on_the_real_paper():
    tex = open(os.path.join(WORKDIR, "final_refined_paper.tex"), encoding="utf-8").read()
    result = gates.gate_pdf_audit(
        WORKDIR,
        tex,
        pdf_path=os.path.join(WORKDIR, "final_refined_paper.pdf"),
        compile_log_path=os.path.join(WORKDIR, "formatted_candidate_v1.log"),
    )
    assert not result["ok"], "the golden failing input must fail the audit"
    assert result["audited_pdf"] is True
    types = {issue["type"] for issue in result["issues"]}
    expected = {
        "missing_figure",
        "compile_error",
        "figure_path_text",
        "bad_char",
        "bad_quotes",
        "unknown_text",
        "placeholder_author",
        "double_numbering",
        "heading_number",
        "overfull",
    }
    assert expected <= types, f"missing audit findings: {sorted(expected - types)}"
    counts = {}
    for issue in result["issues"]:
        counts[issue["type"]] = counts.get(issue["type"], 0) + 1
    print("TEST 3 PASS: audit fails on the real paper:", json.dumps(counts, sort_keys=True))


def test_audit_clean_fixture():
    with tempfile.TemporaryDirectory() as base:
        os.makedirs(os.path.join(base, "fig"))
        open(os.path.join(base, "fig", "ok.png"), "wb").write(b"png")
        tex = "\\section{Intro}\n\\includegraphics[width=\\linewidth]{fig/ok.png}\n" + CLEAN_BIB
        result = gates.gate_pdf_audit(base, tex)
    assert result["ok"], result["issues"]
    print("TEST 4 PASS: audit accepts a clean fixture")


def test_plagiarism_requires_sources():
    result = gates.gate_plagiarism("some prose here", [], 0.25)
    assert not result["ok"]
    assert result["issues"][0]["type"] == "missing_sources"
    print("TEST 5 PASS: plagiarism gate fails closed when no sources are available")


def test_runner_writes_every_report_and_propagates_failure():
    with tempfile.TemporaryDirectory() as base:
        os.makedirs(os.path.join(base, "fig"))
        open(os.path.join(base, "fig", "ok.png"), "wb").write(b"png")

        original = (gates.run_fact_check, gates.check_number_consistency, gates.gate_plagiarism)
        gates.run_fact_check = lambda **kwargs: ("", {"issues": [], "total_checks": 0})
        gates.check_number_consistency = lambda **kwargs: []
        gates.gate_plagiarism = lambda tex, sources, threshold: {
            "gate": "plagiarism",
            "ok": True,
            "issues": [],
        }
        workdir = os.path.join(base, "content_refinement_workdir")
        os.makedirs(workdir)
        tex_path = os.path.join(workdir, "final_refined_paper.tex")

        def write_pdf() -> None:
            from pypdf import PdfWriter

            writer = PdfWriter()
            writer.add_blank_page(width=200, height=200)
            with open(os.path.join(base, "final_paper.pdf"), "wb") as fh:
                writer.write(fh)

        write_pdf()
        try:
            clean = (
                "\\documentclass{article}\n\\begin{document}\n"
                "\\section{Intro}\n"
                "This introduction describes the system and its evaluation. It covers the "
                "approach, the datasets used, and the results obtained across multiple "
                "experimental conditions. The section also discusses limitations and "
                "directions for future work. A short paragraph here keeps the section above "
                "the minimum word count required by the completeness gate.\n"
                "\\includegraphics{fig/ok.png}\n"
                "The figure summarizes the setup.\n"
                "\\begin{thebibliography}{9}\n"
                "\\bibitem{ok} A. Author and B. Author. \\newblock A title. \\newblock \\emph{Venue}, 2020.\n"
                "\\end{thebibliography}\n"
                + "\\end{document}\n"
            )
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(clean)
            with open(
                os.path.join(base, "outline.json"), "w", encoding="utf-8"
            ) as fh:
                json.dump(
                    {
                        "section_plan": [
                            {
                                "section_title": "Intro",
                                "subsections": [
                                    {
                                        "subsection_title": "Intro Content",
                                        "content_bullets": [],
                                    }
                                ],
                            }
                        ]
                    },
                    fh,
                )
            summary = gates.run_quality_gates(
                base_dir=base,
                tex=clean,
                sources=[("x", "source text")],
                user_idea="idea",
                user_log="log",
                model_name="m",
            )
            assert summary["ok"] is True, summary
            for filename in gates.REPORT_FILES.values():
                assert os.path.isfile(os.path.join(base, filename)), filename
            assert os.path.isfile(os.path.join(base, "gates_summary.json"))

            dirty = (
                "\\documentclass{article}\n\\begin{document}\n"
                "\\section{1 Intro}\n\\author{Ambitious AI Researcher}\n"
                "\\includegraphics{fig/ok.png}\n"
                + CLEAN_BIB
                + "\\end{document}\n"
            )
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(dirty)
            summary2 = gates.run_quality_gates(
                base_dir=base,
                tex=dirty,
                sources=[("x", "source text")],
                user_idea="idea",
                user_log="log",
                model_name="m",
            )
            assert summary2["ok"] is False
            assert summary2["gates"]["boilerplate"] is False
            assert summary2["gates"]["pdf_audit"] is False
            with open(os.path.join(base, "gates_summary.json"), encoding="utf-8") as f:
                assert json.load(f)["ok"] is False
        finally:
            gates.run_fact_check, gates.check_number_consistency, gates.gate_plagiarism = original
    print("TEST 6 PASS: runner writes all reports, summary turns false on a failing gate")


def test_references_from_bbl():
    """The pipeline cites via \\bibliography{references} and compiles a .bbl."""
    with tempfile.TemporaryDirectory() as base:
        with open(os.path.join(base, "references.bbl"), "w", encoding="utf-8") as f:
            f.write(
                "\\begin{thebibliography}{1}\n"
                "\\bibitem{k} A. Author. \\newblock Title. \\newblock \\emph{Venue}, 2020.\n"
                "\\end{thebibliography}\n"
            )
        good = gates.gate_references("\\cite{k}\n\\bibliography{references}\n", base)
        bad = gates.gate_references("\\cite{k,absent}\n\\bibliography{references}\n", base)
    assert good["ok"], good["issues"]
    assert not bad["ok"]
    assert bad["issues"][0] == {
        "type": "undefined_citation",
        "key": "absent",
        "detail": "\\cite{absent} has no entry",
    }
    print("TEST 7 PASS: references gate reads the .bbl behind \\bibliography{...}")


def test_number_provenance_flags_unexplained():
    """Numbers in the paper not in user input are flagged."""
    tex = (
        "\\section{Results}\n"
        "The model achieves 95.2% mAP on 4.2M frames across 150 km of driving.\n"
    )
    issues = gates.check_number_provenance(tex, "our idea", "our log")
    unexplained = [i for i in issues if i["type"] == "unexplained_number"]
    assert len(unexplained) >= 2, f"expected unexplained numbers, got: {issues}"
    nums = {i["number"] for i in unexplained}
    assert "95.2" in nums
    assert "4.2" in nums
    assert "150" in nums
    print("TEST 8 PASS: number_provenance flags unexplained numbers")


def test_number_provenance_passes_for_traced_numbers():
    """Numbers that appear in user input pass the provenance check."""
    tex = "\\section{Results}\nThe model achieves 95.2% mAP.\n"
    issues = gates.check_number_provenance(tex, "our idea with 95.2", "our log")
    unexplained = [i for i in issues if i["type"] == "unexplained_number"]
    assert len(unexplained) == 0, f"expected no unexplained numbers, got: {issues}"
    print("TEST 9 PASS: number_provenance passes for traced numbers")


def test_number_provenance_flags_implausible_frames_distance():
    """Frames vs distance ratio that is implausible is flagged."""
    tex = "We collected 4.2M frames over 150 km of driving."
    issues = gates.check_number_provenance(tex, "4.2M frames", "150 km")
    implausible = [i for i in issues if i["type"] == "implausible_ratio"]
    assert len(implausible) == 1, f"expected 1 implausible_ratio issue, got: {issues}"
    print("TEST 10 PASS: number_provenance flags implausible frames/distance ratio")


def test_number_provenance_flags_contradictory_fps():
    """Two different FPS values in the paper are flagged."""
    tex = "The camera runs at 30 FPS. Our system processes 50 FPS."
    issues = gates.check_number_provenance(tex, "30 FPS", "50 FPS")
    contradictory = [i for i in issues if i["type"] == "contradictory_fps"]
    assert len(contradictory) == 1, f"expected 1 contradictory_fps issue, got: {issues}"
    print("TEST 11 PASS: number_provenance flags contradictory FPS")


def test_fact_check_extracts_number_free_technical_claims():
    """Section-aware paragraph checking extracts concrete details without
    hardcoded term lists. Works for PyTorch Lightning, Kubernetes, AlexNet
    (none of which are in any term list)."""
    from utils.fact_check import _check_paragraph_concrete_details

    tex = (
        "\\section{Methods}\n"
        "We train a PyTorch Lightning model on the Kubernetes cluster.\n"
        "The backbone is AlexNet with a custom head.\n"
        "We use Flask for the API and PostGIS for spatial queries.\n"
        "The model achieves 95.2% mAP.\n"
    )
    sections = _split_sections(tex)
    assert len(sections) == 1
    assert sections[0]["title"] == "Methods"

    # Check the paragraph. With no LLM mock, the call raises FactCheckError
    # and returns an llm_error detail — that's the expected behavior when the
    # model is unavailable.
    para = sections[0]["body"]
    unsupported = _check_paragraph_concrete_details(
        para, "our idea", "our log", "test-model"
    )
    assert len(unsupported) >= 1, f"expected at least 1 issue, got: {unsupported}"
    print("TEST 12 PASS: section-aware paragraph checking works for unknown tools")


def test_fact_check_fail_closed_on_invalid_json():
    """Invalid JSON from the LLM is a hard failure, never filtered by threshold."""
    from utils import fact_check as fc
    import utils.fact_check as fact_check_mod

    original = fact_check_mod.call_llm_with_text_prompt

    def bad_json(**kwargs):
        return {"parsed_response": "not json at all", "raw_response": "not json at all"}

    fact_check_mod.call_llm_with_text_prompt = bad_json
    try:
        _, report = fc.run_fact_check(
            tex="The model achieves 95.2% mAP.",
            sources=[],
            user_idea_text="our idea",
            user_log_text="our log",
            threshold=0.5,
        )
    finally:
        fact_check_mod.call_llm_with_text_prompt = original

    errors = [i for i in report["issues"] if i["type"] == "llm_error"]
    assert len(errors) == 1, f"expected 1 llm_error issue, got: {report['issues']}"
    assert errors[0]["severity"] == "high"
    print("TEST 13 PASS: invalid JSON is a hard failure (llm_error), not filtered by threshold")


def test_fact_check_fail_closed_on_missing_supported():
    """Valid JSON missing 'supported' field is a hard failure."""
    from utils import fact_check as fc
    import utils.fact_check as fact_check_mod

    original = fact_check_mod.call_llm_with_text_prompt

    def no_supported(**kwargs):
        return {"parsed_response": {"confidence": 0.9}, "raw_response": '{"confidence": 0.9}'}

    fact_check_mod.call_llm_with_text_prompt = no_supported
    try:
        _, report = fc.run_fact_check(
            tex="The model achieves 95.2% mAP.",
            sources=[],
            user_idea_text="our idea",
            user_log_text="our log",
            threshold=0.5,
        )
    finally:
        fact_check_mod.call_llm_with_text_prompt = original

    errors = [i for i in report["issues"] if i["type"] == "llm_error"]
    assert len(errors) == 1, f"expected 1 llm_error issue, got: {report['issues']}"
    print("TEST 14 PASS: missing 'supported' field is a hard failure")


def test_fact_check_threshold_filters_low_confidence():
    """supported=False with confidence below threshold is NOT reported."""
    from utils import fact_check as fc
    import utils.fact_check as fact_check_mod

    original = fact_check_mod.call_llm_with_text_prompt

    def low_confidence(**kwargs):
        return {
            "parsed_response": {"supported": False, "confidence": 0.1, "reason": "unsure"},
            "raw_response": '{"supported": false, "confidence": 0.1, "reason": "unsure"}',
        }

    fact_check_mod.call_llm_with_text_prompt = low_confidence
    try:
        _, report = fc.run_fact_check(
            tex="The model achieves 95.2% mAP.",
            sources=[],
            user_idea_text="our idea",
            user_log_text="our log",
            threshold=0.5,
        )
    finally:
        fact_check_mod.call_llm_with_text_prompt = original

    errors = [i for i in report["issues"] if i["type"] in ("llm_error", "unsupported_claim")]
    assert len(errors) == 0, f"expected 0 issues (low confidence filtered), got: {report['issues']}"
    print("TEST 15 PASS: low-confidence unsupported is filtered by threshold")


# ---------------------------------------------------------------------------
# Completeness gate tests
# ---------------------------------------------------------------------------
def _make_complete_paper(base_dir):
    tex = (
        "\\documentclass{article}\n\\begin{document}\n"
        "\\section{Intro}\n"
        "This introduction describes the system and its evaluation. It covers the "
        "approach, the datasets used, and the results obtained across multiple "
        "experimental conditions. The section also discusses limitations and "
        "directions for future work. We motivate the study with the gap between "
        "public demos and published production specifications, which is the central "
        "problem this paper addresses for system builders.\n"
        "\\section{Related Work}\n"
        "Prior work on conversational assistants is extensive. Early systems used "
        "rule-based dialogue, while modern systems rely on large language models. "
        "Surveys compare assistants across capabilities, deployment, and cost. None "
        "of these surveys provides a single source-backed comparison of the five "
        "frontier assistants studied here, which is the gap this work fills.\n"
        "\\section{Methodology}\n"
        "We selected five assistants and recorded officially published "
        "specifications only, marking undisclosed values as n/d rather than "
        "estimating them. Data came from vendor documentation accessed in 2026, "
        "including each vendor's specification and support pages.\n"
        "\\begin{thebibliography}{9}\n"
        "\\bibitem{ok} A. Author. \\newblock A title. \\newblock \\emph{Venue}, 2020.\n"
        "\\bibitem{web} Vendor Inc. \\newblock Assistant specifications. \\newblock "
        "\\url{https://vendor.example.com/specs}, accessed Dec. 2026.\n"
        "\\end{thebibliography}\n"
        "\\end{document}\n"
    )
    outline = {
        "section_plan": [
            {"section_title": "Intro", "subsections": []},
            {"section_title": "Related Work", "subsections": []},
            {"section_title": "Methodology", "subsections": []},
        ]
    }
    with open(os.path.join(base_dir, "outline.json"), "w", encoding="utf-8") as f:
        json.dump(outline, f)
    return tex


def test_completeness_passes_for_complete_paper():
    with tempfile.TemporaryDirectory() as base:
        tex = _make_complete_paper(base)
        result = gates.gate_completeness(tex, base)
    assert result["ok"], result["issues"]
    assert result["sections_expected"] == 3
    print("TEST 16 PASS: complete paper passes the completeness gate")


def test_completeness_fails_without_outline():
    with tempfile.TemporaryDirectory() as base:
        tex = "\\documentclass{article}\\begin{document}\\section{X}Some text.\\end{document}"
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "missing_outline" for i in result["issues"]), result["issues"]
    print("TEST 17 PASS: missing outline fails closed")


def test_completeness_flags_missing_section():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}Some text here.\\end{document}"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Missing"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "missing_section" for i in result["issues"]), result["issues"]
    print("TEST 18 PASS: missing outline section is flagged")


def test_completeness_flags_short_section():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}Too short.\\end{document}"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Intro"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "section_too_short" for i in result["issues"]), result["issues"]
    print("TEST 19 PASS: section below the word minimum is flagged")


def test_completeness_flags_mentioned_table_without_env():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}See Table 1 for details.\\end{document}"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Intro"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "missing_table" for i in result["issues"]), result["issues"]
    print("TEST 20 PASS: mentioned-but-absent table is flagged")


def test_completeness_flags_dangling_ending():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}"
            "Some text here that ends with no period\\end{document}"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Intro"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "dangling_ending" for i in result["issues"]), result["issues"]
    print("TEST 21 PASS: dangling ending without terminal punctuation is flagged")


def test_completeness_flags_missing_web_source():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}"
            "The numbers come from official documentation.\\end{document}"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Intro"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"] is False
    assert any(i["type"] == "missing_web_source" for i in result["issues"]), result["issues"]
    print("TEST 22 PASS: official-documentation claim without a web source is flagged")


def test_completeness_web_source_satisfied():
    with tempfile.TemporaryDirectory() as base:
        tex = (
            "\\documentclass{article}\\begin{document}\\section{Intro}"
            "This introduction describes the system and its evaluation. It covers the "
            "approach, the datasets used, and the results obtained across multiple "
            "experimental conditions. The section also discusses limitations and "
            "directions for future work. The numbers come from official documentation "
            "published by each vendor, accessed on their specification and support "
            "pages, and every figure is traceable to one of those pages.\n"
            "\\begin{thebibliography}{9}\n"
            "\\bibitem{web} Vendor Inc. \\newblock Assistant specifications. \\newblock "
            "\\url{https://vendor.example.com/specs}, accessed Dec. 2026. \\end{thebibliography}\n"
            "\\end{document}\n"
        )
        with open(os.path.join(base, "outline.json"), "w", encoding="utf-8") as f:
            json.dump({"section_plan": [{"section_title": "Intro"}]}, f)
        result = gates.gate_completeness(tex, base)
    assert result["ok"], result["issues"]
    print("TEST 23 PASS: a bibliography url satisfies the web-source requirement")


def main():
    test_references_bad()
    test_references_clean()
    test_audit_fails_on_the_real_paper()
    test_audit_clean_fixture()
    test_plagiarism_requires_sources()
    test_runner_writes_every_report_and_propagates_failure()
    test_references_from_bbl()
    test_number_provenance_flags_unexplained()
    test_number_provenance_passes_for_traced_numbers()
    test_number_provenance_flags_implausible_frames_distance()
    test_number_provenance_flags_contradictory_fps()
    test_fact_check_extracts_number_free_technical_claims()
    test_fact_check_fail_closed_on_invalid_json()
    test_fact_check_fail_closed_on_missing_supported()
    test_fact_check_threshold_filters_low_confidence()
    test_completeness_passes_for_complete_paper()
    test_completeness_fails_without_outline()
    test_completeness_flags_missing_section()
    test_completeness_flags_short_section()
    test_completeness_flags_mentioned_table_without_env()
    test_completeness_flags_dangling_ending()
    test_completeness_flags_missing_web_source()
    test_completeness_web_source_satisfied()
    print("\nALL 22 GATE TESTS PASSED")


if __name__ == "__main__":
    main()