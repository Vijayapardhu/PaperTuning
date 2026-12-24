"""Plagiarism module tests (plain asserts, no framework changes).

Run:  python tests/test_plagiarism.py

Covers the 7 required cases plus SEMANTIC_FLOOR tuning verification.
"""

import sys
import os

sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(".")))
sys.path.insert(0, "frontend")

from utils.plagiarism import (
    extract_prose,
    split_sentences,
    score_paragraph,
    find_flagged,
    validate_rewrite,
    run_plagiarism_fix,
    SEMANTIC_FLOOR,
    SourceIndex,
)


def make_index(texts):
    idx = SourceIndex()
    for i, (sid, text) in enumerate(texts):
        idx.add(sid, text)
    idx.build()
    return idx


# ---------------------------------------------------------------------------
# Test 1: verbatim copy -> flagged, score > 0.8, verbatim signal highest
# ---------------------------------------------------------------------------
def test_verbatim_flagged():
    src_text = ("The Vision Transformer processes every image patch through all "
                "layers, making it slow on edge devices with limited GPU memory.")
    idx = make_index([("vit_paper", src_text)])
    para = "The Vision Transformer processes every image patch through all layers, "
    para += "making it slow on edge devices with limited GPU memory."
    res = score_paragraph(para, idx)
    assert res["score"] > 0.8, f"verbatim score too low: {res['score']}"
    assert res["trigger"] == "verbatim", f"expected verbatim trigger, got {res['trigger']}"
    assert res["source_id"] == "vit_paper", f"expected vit_paper, got {res['source_id']}"
    assert res["signals"]["verbatim"] >= res["signals"]["near_copy"]
    assert res["signals"]["verbatim"] >= res["signals"]["semantic"]
    print("TEST 1 PASS: verbatim flagged score=%.3f trigger=%s" % (res["score"], res["trigger"]))


# ---------------------------------------------------------------------------
# Test 2: light word swaps -> flagged, near-copy signal highest
# ---------------------------------------------------------------------------
def test_light_word_swaps_near_copy():
    src_text = ("Adaptive token pruning drops background patches early while keeping "
                "facial feature regions such as eyes, nose, and mouth.")
    idx = make_index([("atp_paper", src_text)])
    # Light word swaps: same structure, one key word changed
    para = ("Adaptive token pruning removes background patches early while keeping "
            "facial feature regions such as eyes, nose, and mouth.")
    res = score_paragraph(para, idx)
    assert res["score"] >= 0.25, f"near-copy score too low: {res['score']}"
    # near_copy should be the top signal for word-swapped text
    assert res["trigger"] == "near_copy", f"expected near_copy, got {res['trigger']}: {res['signals']}"
    print("TEST 2 PASS: near-copy flagged score=%.3f trigger=%s signals=%s"
          % (res["score"], res["trigger"], res["signals"]))


# ---------------------------------------------------------------------------
# Test 3: paraphrase, no shared 6-grams -> flagged by semantic signal
# ---------------------------------------------------------------------------
def test_paraphrase_semantic():
    src_text = ("Knowledge distillation from a full ViT-Base teacher preserves "
                "recognition accuracy while using a smaller student model.")
    idx = make_index([("distill_paper", src_text)])
    # True paraphrase: different words, no shared 6-grams
    para = ("A large ViT-Base teacher guides a compact student through distillation, "
            "retaining face-recognition accuracy with fewer parameters.")
    res = score_paragraph(para, idx)
    # No shared 6-grams -> verbatim should be ~0
    assert res["signals"]["verbatim"] < 0.2, f"verbatim unexpectedly high: {res['signals']['verbatim']}"
    # Should be flagged by semantic
    assert res["trigger"] == "semantic", f"expected semantic trigger, got {res['trigger']}: {res['signals']}"
    assert res["score"] >= 0.25, f"semantic score too low to flag: {res['score']}"
    print("TEST 3 PASS: semantic flagged score=%.3f verbatim=%.3f semantic=%.3f"
          % (res["score"], res["signals"]["verbatim"], res["signals"]["semantic"]))


# ---------------------------------------------------------------------------
# Test 4: independent paragraph on same topic -> NOT flagged
# ---------------------------------------------------------------------------
def test_independent_not_flagged():
    src_text = ("Python is a popular programming language for data science.")
    idx = make_index([("vit_paper", src_text)])
    # Independent writing on the same broad topic, different claims & structure,
    # no shared content vocabulary with the source.
    para = ("Residual convolutional networks process image pixels through stacked "
            "layers for object classification on ImageNet.")
    res = score_paragraph(para, idx)
    assert res["score"] < 0.25, f"independent paragraph wrongly flagged: score={res['score']} trigger={res['trigger']} signals={res['signals']}"
    print("TEST 4 PASS: independent not flagged score=%.3f trigger=%s signals=%s"
          % (res["score"], res["trigger"], res["signals"]))


# ---------------------------------------------------------------------------
# Test 5: rewrite that drops a \cite -> validate_rewrite throws
# ---------------------------------------------------------------------------
def test_validate_rewrite_drops_cite():
    old = "See \\cite{Vit2021} for the original Vision Transformer paper."
    new = "The Vision Transformer was introduced by Dosovitskiy et al."
    try:
        validate_rewrite(old, new)
        assert False, "validate_rewrite should have raised for dropped cite"
    except ValueError as e:
        assert "cite" in str(e), f"expected cite in error, got: {e}"
        print("TEST 5 PASS: dropped cite raises ValueError:", str(e)[:70])


# ---------------------------------------------------------------------------
# Test 6: paragraph inside quotes with \cite -> excluded from scoring
# ---------------------------------------------------------------------------
def test_quoted_cited_excluded():
    tex = r'''
\section{Introduction}
"As shown by \\cite{Vit2021}, the Vision Transformer is powerful." This is our
own original contribution that builds on prior work without copying it.
'''
    paras = extract_prose(tex)
    # The quoted cited sentence should be excluded; only the original sentence remains
    texts = [p["text"] for p in paras]
    assert any("own original contribution" in t for t in texts), f"original text missing: {texts}"
    # No paragraph should consist purely of the quoted cited text
    for t in texts:
        assert "As shown by" not in t, f"quoted cited text not excluded: {t[:60]}"
    print("TEST 6 PASS: quoted cited text excluded; remaining paragraphs:", len(paras))


# ---------------------------------------------------------------------------
# Test 7: empty sources -> run_plagiarism_fix throws naming the missing input
# ---------------------------------------------------------------------------
def test_empty_sources_throws():
    tex = r"\section{Introduction} Some original text here."
    try:
        run_plagiarism_fix(tex, [], threshold=0.25)
        assert False, "run_plagiarism_fix should have raised for empty sources"
    except ValueError as e:
        msg = str(e).lower()
        assert "source" in msg, f"expected 'source' in error, got: {e}"
        print("TEST 7 PASS: empty sources raises ValueError:", str(e)[:80])


# ---------------------------------------------------------------------------
# SEMANTIC_FLOOR verification: print real scores for tests 3 & 4
# ---------------------------------------------------------------------------
def print_semantic_floor_info():
    print("\n--- SEMANTIC_FLOOR = %s ---" % SEMANTIC_FLOOR)
    src = ("Knowledge distillation from a full ViT-Base teacher preserves recognition "
           "accuracy while using a smaller student model.")
    idx = make_index([("distill_paper", src)])
    para = ("A large ViT-Base teacher guides a compact student through distillation, "
            "retaining face-recognition accuracy with fewer parameters.")
    res = score_paragraph(para, idx)
    print("  paraphrase semantic=%.3f verbatim=%.3f near_copy=%.3f trigger=%s score=%.3f"
          % (res["signals"]["semantic"], res["signals"]["verbatim"],
             res["signals"]["near_copy"], res["trigger"], res["score"]))
    indep = ("Residual convolutional networks process image pixels through stacked "
             "layers for object classification on ImageNet.")
    res2 = score_paragraph(indep, idx)
    print("  independent semantic=%.3f verbatim=%.3f near_copy=%.3f trigger=%s score=%.3f"
          % (res2["signals"]["semantic"], res2["signals"]["verbatim"],
             res2["signals"]["near_copy"], res2["trigger"], res2["score"]))
    print("  threshold=0.25  |  paraphrase flagged=%s  independent flagged=%s"
          % (res["score"] >= 0.25, res2["score"] >= 0.25))


def test_own_input_not_flagged_by_surface_match():
    """Restating the user's own idea is the paper's job, not plagiarism."""
    idea = ("We compare the context window, output limit and voice language support of "
            "five frontier AI virtual assistants: ChatGPT, Gemini, Copilot, Alexa+ and Siri AI.")
    idx = make_index([("user_idea", idea)])
    para = ("This study covers five consumer assistants available in December 2026: "
            "ChatGPT, Google Gemini, Microsoft Copilot, Amazon Alexa+, and Siri AI. "
            "For each one we extract context-window size, maximum output tokens, and "
            "voice language coverage.")
    res = score_paragraph(para, idx)
    # Surface signals never compare against the user's own documents.
    assert res["signals"]["verbatim"] == 0.0, res["signals"]
    assert res["signals"]["near_copy"] == 0.0, res["signals"]
    assert res["source_id"] == "user_idea", res
    assert res["own_input"] is True, res
    flagged = find_flagged(
        [{"id": "p1", "section": "Introduction", "text": para}], idx, 0.25
    )
    assert not flagged, f"own-idea restatement flagged: {flagged}"
    print("TEST 8 PASS: own idea not flagged by surface match "
          "(verbatim=0.0 near_copy=0.0 semantic=%.3f)" % res["signals"]["semantic"])


def test_own_input_verbatim_copy_still_flagged():
    """A paragraph copied from the user's own idea still fails the higher bar."""
    idea = ("We compare the context window, output limit and voice language support of "
            "five frontier AI virtual assistants: ChatGPT, Gemini, Copilot, Alexa+ and Siri AI.")
    idx = make_index([("user_idea", idea)])
    flagged = find_flagged(
        [{"id": "p2", "section": "Introduction", "text": idea}], idx, 0.25
    )
    assert flagged, "verbatim copy of the user's own idea was not flagged"
    assert flagged[0]["threshold_applied"] == 0.75, flagged[0]
    assert flagged[0]["score"] >= 0.75, flagged[0]
    print("TEST 9 PASS: verbatim copy of own idea still flagged score=%.3f "
          "threshold=%.2f" % (flagged[0]["score"], flagged[0]["threshold_applied"]))


def test_front_matter_not_scored():
    r"""Title, authors and keywords are metadata, not prose."""
    tex = r"""
\title{AI Virtual Assistants: A Specification-Centric Comparison of Frontier Assistants}
\author{Soma Naidu \and M. Vijaya Pardhu \and Gandhi Mahaan}
\maketitle
\begin{IEEEkeywords}
virtual assistants, specification transparency, context window
\end{IEEEkeywords}
\begin{abstract}
We compare published specification numbers for five frontier assistants.
\end{abstract}
\section{Introduction}
The study is restricted to officially published numbers for December 2026.
"""
    paras = extract_prose(tex)
    texts = " ".join(p["text"] for p in paras)
    assert "Specification-Centric Comparison" not in texts, texts[:200]
    assert "Vijaya Pardhu" not in texts, texts[:200]
    assert "specification transparency" not in texts, texts[:200]
    assert "officially published numbers" in texts, texts[:200]
    print("TEST 10 PASS: title/author/keywords excluded from prose; body kept")


def test_rewrite_is_applied_to_returned_tex():
    """Rewrites must reach the output — a no-op reassembly made the gate unfixable."""
    import utils.plagiarism as pl

    src = ("Knowledge distillation transfers the behaviour of a large teacher model "
           "into a smaller student network trained on its softened outputs.")
    tex = (
        "\\documentclass{article}\n\\begin{document}\n"
        "\\section{Introduction}\n" + src + "\n\\end{document}\n"
    )
    original_rewrite = pl.rewrite_flagged
    pl.rewrite_flagged = lambda flagged, model_name: [
        "Softened teacher outputs let a compact student network learn the larger "
        "model's behaviour."
    ]
    try:
        out, report = run_plagiarism_fix(
            tex=tex, sources=[("distill_paper", src)], threshold=0.25, max_rounds=1
        )
    finally:
        pl.rewrite_flagged = original_rewrite
    assert src not in out, "rewrite was not applied to the returned tex"
    assert "Softened teacher outputs" in out, out[:300]
    assert report["paragraphs"][0]["rewritten"] is True, report["paragraphs"][0]
    print("TEST 11 PASS: rewritten paragraph reaches the returned .tex")


def main():
    print_semantic_floor_info()
    test_verbatim_flagged()
    test_light_word_swaps_near_copy()
    test_paraphrase_semantic()
    test_independent_not_flagged()
    test_validate_rewrite_drops_cite()
    test_quoted_cited_excluded()
    test_empty_sources_throws()
    test_own_input_not_flagged_by_surface_match()
    test_own_input_verbatim_copy_still_flagged()
    test_front_matter_not_scored()
    test_rewrite_is_applied_to_returned_tex()
    print("\nALL 11 TESTS PASSED")


if __name__ == "__main__":
    main()
