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

"""Resume / checkpoint tests (plain asserts, no framework).

Run:  python tests/test_resume.py

These prove the pipeline actually resumes: with a seeded checkpoint the already
completed steps are NOT re-executed, and the persisted draft survives the
latex_writeup_dir wipe. Before the fix, methods.paper_writer had no skip logic
at all (every step re-ran) and the draft was lost on resume.
"""

import contextlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from methods import checkpoint as ckpt  # noqa: E402
import methods.paper_writer as pw  # noqa: E402
import methods.paper_writer_with_plotting as pwp  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _mk_template(d):
    _write(os.path.join(d, "guidelines.md"), "# guidelines\n")
    _write(os.path.join(d, "template.tex"), "\\documentclass{article}\n")


def _mk_inputs(base):
    rm = os.path.join(base, "raw_materials")
    _write(os.path.join(rm, "idea_sparse.md"), "an idea\n")
    _write(os.path.join(rm, "experimental_log.md"), "a log\n")


WRITER_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
REFLECTION_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
CUTOFF = "2024-11"


def _fp_base(base, tpl, idea="idea_sparse.md", log="experimental_log.md"):
    """The non-plotting writer's fingerprint for these inputs."""
    return pw.run_fingerprint(
        os.path.join(base, "raw_materials", idea),
        os.path.join(base, "raw_materials", log),
        os.path.join(tpl, "template.tex"),
        os.path.join(tpl, "guidelines.md"),
        WRITER_MODEL,
        REFLECTION_MODEL,
        CUTOFF,
    )


def _fp_plotting(base, tpl, idea="idea_sparse.md", log="experimental_log.md"):
    """The plotting writer's fingerprint for these inputs."""
    return pwp.run_fingerprint(
        base,
        os.path.join(base, "raw_materials", idea),
        os.path.join(base, "raw_materials", log),
        os.path.join(tpl, "template.tex"),
        os.path.join(tpl, "guidelines.md"),
        os.path.join(base, "raw_materials"),
        WRITER_MODEL,
        REFLECTION_MODEL,
        WRITER_MODEL,
        CUTOFF,
    )


def _seed_checkpoint(base, steps, fingerprint=None, fingerprints=None, **extra):
    state = {"sid": os.path.basename(base), "s": 1.0, "u": 1.0, "steps": {}}
    for name in steps:
        state["steps"][name] = {"ok": 1, "t": 1.0, "out": []}
        fp = fingerprints.get(name) if fingerprints else None
        if fp is not None:
            state["steps"][name]["inputs"] = fp
        elif fingerprint is not None:
            state["steps"][name]["inputs"] = fingerprint
    state.update(extra)
    with open(os.path.join(base, "checkpoint.json"), "w", encoding="utf-8") as f:
        json.dump(state, f)


def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _fp_for(base, tpl, prev_outputs=None):
    """Per-step fingerprint for the non-plotting writer.

    Chains on `prev_outputs` (list of paths whose sha256 are folded in) so a
    changed upstream step invalidates every downstream step.
    """
    fields = {
        "pipeline_version": ckpt.PIPELINE_VERSION,
        "provider": None,
        "idea": _read(os.path.join(base, "raw_materials", "idea_sparse.md")),
        "experimental_log": _read(os.path.join(base, "raw_materials", "experimental_log.md")),
        "template": _read(os.path.join(tpl, "template.tex")),
        "guidelines": _read(os.path.join(tpl, "guidelines.md")),
        "writer_model": WRITER_MODEL,
        "reflection_model": REFLECTION_MODEL,
        "research_cutoff": CUTOFF,
    }
    return ckpt.step_fingerprint(fields, prev_outputs)[0]


def _fp_for_plotting(base, tpl, prev_outputs=None):
    """Per-step fingerprint for the plotting writer.

    Mirrors `_base_fields` in `paper_writer_with_plotting` (adds raw_materials
    digest and the plotting/image models) plus chaining on `prev_outputs`.
    """
    import hashlib

    materials_dir = os.path.join(base, "raw_materials")
    digest = hashlib.sha256()
    for name in sorted(os.listdir(materials_dir)):
        path = os.path.join(materials_dir, name)
        if not os.path.isfile(path):
            continue
        digest.update(name.encode("utf-8"))
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                digest.update(chunk)
    fields = {
        "pipeline_version": ckpt.PIPELINE_VERSION,
        "provider": None,
        "idea": _read(os.path.join(materials_dir, "idea_sparse.md")),
        "experimental_log": _read(os.path.join(materials_dir, "experimental_log.md")),
        "template": _read(os.path.join(tpl, "template.tex")),
        "guidelines": _read(os.path.join(tpl, "guidelines.md")),
        "raw_materials": digest.hexdigest(),
        "writer_model": WRITER_MODEL,
        "reflection_model": REFLECTION_MODEL,
        "plotting_model": WRITER_MODEL,
        "research_cutoff": CUTOFF,
    }
    return ckpt.step_fingerprint(fields, prev_outputs)[0]


def _write_literature_dir(d):
    _write(os.path.join(d, "outline_v1.json"), "{}\n")
    _write(os.path.join(d, "updated_template.tex"), "\\documentclass{article}\n")
    _write(os.path.join(d, "references.bib"), "@article{x}\n")
    _write(os.path.join(d, "citation_map.json"), "{}\n")


def _seed_literature_outputs(base):
    _write_literature_dir(os.path.join(base, "literature_agent_output"))


@contextlib.contextmanager
def _patched(module, **attrs):
    old = {k: getattr(module, k) for k in attrs}
    for k, v in attrs.items():
        setattr(module, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(module, k, v)


def _never():
    """A step agent that must not be constructed on a correct resume."""
    class Never:
        count = 0

        def __init__(self, *a, **k):
            Never.count += 1

        def run(self, *a, **k):
            Never.count += 1
            raise RuntimeError("agent ran although its step was already complete")
    return Never


class FakeOutline:
    count = 0

    def __init__(self, *a, **k):
        FakeOutline.count += 1

    def run(self, output_filepath, **k):
        _write(output_filepath, "{}\n")


class FakeLiterature:
    def __init__(self, output_dir, **k):
        self.output_dir = output_dir

    def run(self, outline_path, cutoff_date):
        _write_literature_dir(self.output_dir)


class FakeSection:
    def __init__(self, *a, **k):
        pass

    def run(self, output_path):
        _write(output_path, "\\documentclass{article}\\begin{document}NEW DRAFT\\end{document}\n")


class FakeRefinement:
    seen: list[str] = []

    def __init__(self, work_dir=None, *a, **k):
        self.work_dir = work_dir

    def run(self, texfile_path):
        with open(texfile_path, "r", encoding="utf-8") as f:
            FakeRefinement.seen.append(f.read())
        pdf = os.path.join(self.work_dir, "final_refined_paper.pdf")
        _write(pdf, "%PDF-1.4\n")
        return pdf


# ---------------------------------------------------------------------------
# Test 1: checkpoint helper semantics
# ---------------------------------------------------------------------------
def test_checkpoint_helper():
    with tempfile.TemporaryDirectory() as base:
        state = ckpt.load_checkpoint(base)
        assert state["steps"] == {}
        ckpt.record_step(state, base, "outline", 0.0, ["x"])
        assert ckpt.step_done(state, "outline")
        assert ckpt.completed_steps(state) == {"outline"}

        # requires: a step whose output is missing is not "done".
        assert not ckpt.step_done(state, "outline", requires=["/does/not/exist"])
        assert ckpt.step_done(state, "outline", requires=[])

        # ok=False must not count as done.
        ckpt.record_step(state, base, "literature", 0.0, ok=False)
        assert not ckpt.step_done(state, "literature")

        # touch preserves recorded steps.
        ckpt.touch(base, "alive")
        reloaded = ckpt.load_checkpoint(base)
        assert ckpt.step_done(reloaded, "outline")
        assert reloaded["last"] == "alive"

        # legacy draft location is still read.
        legacy = {"steps": {"section_writing": {"ok": 1, "tex": "LEGACY"}}}
        assert ckpt.saved_draft(legacy) == "LEGACY"
        assert ckpt.saved_draft({"draft": "TOP"}) == "TOP"
        assert ckpt.saved_draft({}) is None

        # writer shape: record_step(..., extra={"draft": ...}) must round-trip.
        ckpt.record_step(state, base, "section_writing", 0.0, [], extra={"draft": "RT"})
        assert ckpt.saved_draft(ckpt.load_checkpoint(base)) == "RT"
        assert ckpt.saved_draft(
            {"steps": {"section_writing": {"ok": 1, "draft": "D"}}}
        ) == "D"
    print("TEST 1 PASS: checkpoint helper (step_done/requires/ok/touch/draft round-trip)")


# ---------------------------------------------------------------------------
# Test 2: non-plotting writer skips a completed outline step
# ---------------------------------------------------------------------------
def test_outline_skipped_on_resume():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        _write(os.path.join(base, "outline.json"), "{}\n")
        _seed_checkpoint(base, ["outline"], fingerprint=_fp_base(base, tpl))

        Never = _never()
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=Never,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )

        assert Never.count == 0, f"outline was re-run on resume (count={Never.count})"
        assert ok is True
        assert os.path.exists(os.path.join(base, "final_paper.pdf"))
        reloaded = ckpt.load_checkpoint(base)
        steps = ckpt.completed_steps(reloaded)
        assert {"outline", "literature", "section_writing", "content_refinement", "compile"} <= steps, steps
        # The draft the writer persisted must be readable by the resume reader.
        assert ckpt.saved_draft(reloaded) == (
            "\\documentclass{article}\\begin{document}NEW DRAFT\\end{document}\n"
        ), "writer/reader disagree on where the draft lives"
    print("TEST 2 PASS: reseed with outline done -> OutlineAgent never constructed")


# ---------------------------------------------------------------------------
# Test 3 (control / known-bad): with NO checkpoint the outline DOES run
# ---------------------------------------------------------------------------
def test_outline_runs_without_checkpoint():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        FakeOutline.count = 0
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=FakeOutline,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert FakeOutline.count == 1, "outline should run on a fresh (no-checkpoint) run"
        assert ok is True
    print("TEST 3 PASS: no checkpoint -> outline runs (skip logic is checkpoint-driven)")


# ---------------------------------------------------------------------------
# Test 4: draft survives the latex_writeup_dir wipe on resume
# ---------------------------------------------------------------------------
def test_draft_restored_on_resume():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        _write(os.path.join(base, "outline.json"), "{}\n")
        _seed_literature_outputs(base)
        draft = "\\documentclass{article}\\begin{document}KEEP ME\\end{document}\n"
        lit_dir = os.path.join(base, "literature_agent_output")
        _seed_checkpoint(
            base,
            ["outline", "literature", "section_writing"],
            fingerprints={
                "outline": _fp_for(base, tpl),
                "literature": _fp_for(
                    base, tpl, prev_outputs=[os.path.join(base, "outline.json")]
                ),
                "section_writing": _fp_for(
                    base,
                    tpl,
                    prev_outputs=[
                        os.path.join(lit_dir, "outline_v1.json"),
                        os.path.join(lit_dir, "updated_template.tex"),
                        os.path.join(lit_dir, "references.bib"),
                    ],
                ),
            },
            draft=draft,
        )

        Never = _never()
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=Never,
            HybridLiteratureAgent=Never,
            SectionWritingAgent=Never,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )

        assert Never.count == 0, "a completed step's agent was re-constructed on resume"
        assert ok is True
        restored = os.path.join(base, "latex_writeup", "raw_draft_paper.tex")
        with open(restored, "r", encoding="utf-8") as f:
            assert f.read() == draft
        assert FakeRefinement.seen and FakeRefinement.seen[0] == draft, \
            "content refinement did not receive the restored draft"
    print("TEST 4 PASS: draft restored from checkpoint after the output-dir wipe")


# ---------------------------------------------------------------------------
# Test 5: plotting writer resumes a fully-completed pipeline with zero agents
# ---------------------------------------------------------------------------
def test_plotting_writer_full_resume():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        _write(os.path.join(base, "outline.json"), "{}\n")
        _seed_literature_outputs(base)
        _write(
            os.path.join(base, "literature_agent_output", "outline_v1.json"),
            '{"cited": true}\n',
        )
        _write(os.path.join(base, "plotting_results.json"), "[]\n")

        workdir = os.path.join(base, "content_refinement_workdir")
        refined_pdf = os.path.join(workdir, "final_refined_paper.pdf")
        _write(refined_pdf, "%PDF-1.4\nFINAL\n")
        _write(
            os.path.join(workdir, "final_refined_paper.tex"),
            "\\documentclass{article}\\begin{document}FINAL\\end{document}\n",
        )

        draft = "\\documentclass{article}\\begin{document}DONE\\end{document}\n"
        # raw_draft and the refined PDF must exist so the plagiarism,
        # content-refinement and compile fingerprints can chain on their bytes.
        raw_draft_path = os.path.join(base, "latex_writeup", "raw_draft_paper.tex")
        os.makedirs(os.path.dirname(raw_draft_path), exist_ok=True)
        _write(raw_draft_path, draft)
        _write(os.path.join(base, "latex_writeup", "paper_original.tex"), "\\documentclass{article}\n")
        lit_dir = os.path.join(base, "literature_agent_output")
        refined_pdf = os.path.join(base, "content_refinement_workdir", "final_refined_paper.pdf")
        _seed_checkpoint(
            base,
            [
                "outline",
                "literature",
                "plotting",
                "section_writing",
                "plagiarism_check",
                "content_refinement",
                "compile",
                "fact_check",
            ],
            fingerprints={
                "outline": _fp_for_plotting(base, tpl),
                "literature": _fp_for_plotting(
                    base, tpl, prev_outputs=[os.path.join(base, "outline.json")]
                ),
                "plotting": _fp_for_plotting(
                    base, tpl, prev_outputs=[os.path.join(base, "outline.json")]
                ),
                "section_writing": _fp_for_plotting(
                    base,
                    tpl,
                    prev_outputs=[
                        os.path.join(lit_dir, "outline_v1.json"),
                        os.path.join(lit_dir, "updated_template.tex"),
                        os.path.join(lit_dir, "references.bib"),
                    ],
                ),
                "plagiarism_check": _fp_for_plotting(base, tpl, prev_outputs=[raw_draft_path]),
                "content_refinement": _fp_for_plotting(
                    base, tpl, prev_outputs=[raw_draft_path]
                ),
                "compile": _fp_for_plotting(base, tpl, prev_outputs=[refined_pdf]),
                "fact_check": _fp_for_plotting(base, tpl),
            },
            draft=draft,
            original="\\documentclass{article}\n",
        )

        Never = _never()
        with _patched(
            pwp,
            OutlineAgent=Never,
            HybridLiteratureAgent=Never,
            PlottingAgent=Never,
            SectionWritingAgent=Never,
            ContentRefinementAgent=Never,
        ):
            ok = pwp.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )

        assert Never.count == 0, "a completed step's agent was re-constructed on resume"
        assert ok is True
        final = os.path.join(base, "final_paper.pdf")
        assert os.path.exists(final)
        with open(final, "r", encoding="utf-8") as f:
            assert f.read() == "%PDF-1.4\nFINAL\n"
        restored = os.path.join(base, "latex_writeup", "raw_draft_paper.tex")
        with open(restored, "r", encoding="utf-8") as f:
            assert f.read() == draft
        original = os.path.join(base, "latex_writeup", "paper_original.tex")
        assert os.path.exists(original)
        with open(os.path.join(base, "outline.json"), "r", encoding="utf-8") as f:
            assert f.read() == "{}\n", "writer overwrote the fingerprinted outline.json"
        with open(
            os.path.join(base, "outline_with_citations.json"), "r", encoding="utf-8"
        ) as f:
            assert json.loads(f.read()) == {"cited": True}
    print("TEST 5 PASS: plotting writer resumed a fully-complete checkpoint (0 agents)")


# ---------------------------------------------------------------------------
# Test 7 (concern #1): chained fingerprints invalidate downstream steps.
# Changing an upstream input (the experimental log) reruns the outline, and
# because the outline output changes, literature, section writing, content
# refinement and compile all rerun too.
# ---------------------------------------------------------------------------
class ChainOutline:
    count = 0

    def __init__(self, *a, **k):
        pass

    def run(self, idea_file, experimental_log_file, **k):
        ChainOutline.count += 1
        log = open(experimental_log_file).read()
        _write(
            k.get("output_filepath", "outline.json"),
            json.dumps({"log": log, "n": ChainOutline.count}),
        )


class ChainLit:
    count = 0

    def __init__(self, output_dir, **k):
        self.output_dir = output_dir

    def run(self, outline_path, cutoff_date):
        ChainLit.count += 1
        _write_literature_dir(self.output_dir)
        with open(os.path.join(self.output_dir, "outline_v1.json"), "w") as f:
            f.write(
                json.dumps({"outline": open(outline_path).read(), "n": ChainLit.count})
            )


class ChainSection:
    count = 0

    def __init__(self, *a, **k):
        pass

    def run(self, output_path):
        ChainSection.count += 1
        _write(
            output_path,
            "\\documentclass{article}\\begin{document}DRAFT %d\\end{document}\n"
            % ChainSection.count,
        )


class ChainRef:
    count = 0
    seen: list[str] = []

    def __init__(self, work_dir=None, *a, **k):
        self.work_dir = work_dir

    def run(self, texfile_path):
        ChainRef.count += 1
        with open(texfile_path, "r", encoding="utf-8") as f:
            ChainRef.seen.append(f.read())
        pdf = os.path.join(self.work_dir, "final_refined_paper.pdf")
        _write(pdf, "%%PDF-1.4\nREF %d\n" % ChainRef.count)
        return pdf


def test_chained_fingerprint_invalidates_downstream():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)

        ChainOutline.count = ChainLit.count = ChainSection.count = ChainRef.count = 0
        ChainRef.seen = []

        # Pass 1: fresh run, every step runs once.
        with _patched(
            pw,
            OutlineAgent=ChainOutline,
            HybridLiteratureAgent=ChainLit,
            SectionWritingAgent=ChainSection,
            ContentRefinementAgent=ChainRef,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert ChainOutline.count == 1
        assert ChainLit.count == 1
        assert ChainSection.count == 1
        assert ChainRef.count == 1

        # Pass 2: change the experimental log. The outline's fingerprint
        # changes (input changed), so the outline reruns; its new output
        # changes the literature fingerprint, and the chain reruns every
        # downstream step.
        _write(os.path.join(base, "raw_materials", "experimental_log.md"), "changed log\n")
        with _patched(
            pw,
            OutlineAgent=ChainOutline,
            HybridLiteratureAgent=ChainLit,
            SectionWritingAgent=ChainSection,
            ContentRefinementAgent=ChainRef,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert ChainOutline.count == 2, "outline did not rerun after log changed"
        assert ChainLit.count == 2, "literature did not rerun after outline changed"
        assert (
            ChainSection.count == 2
        ), "section writing did not rerun after outline changed"
        assert (
            ChainRef.count == 2
        ), "content refinement did not rerun after outline changed"
    print("TEST 7 PASS: chained fingerprints invalidate downstream steps")


# ---------------------------------------------------------------------------
# Test 6 (control / known-bad): changing an input invalidates recorded steps
# ---------------------------------------------------------------------------
def test_changed_input_invalidates_checkpoint():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        _write(os.path.join(base, "outline.json"), "{}\n")

        fp = _fp_base(base, tpl)

        # First pass: outline done, recorded with the original fingerprint.
        # The matching fingerprint must skip the outline agent entirely.
        _seed_checkpoint(base, ["outline"], fingerprint=fp)

        Never = _never()
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=Never,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert Never.count == 0, f"outline was re-run on resume (count={Never.count})"

        # Second pass: same inputs on disk except the experimental log changed.
        # The recorded outline's fingerprint no longer matches, so the outline
        # agent MUST re-run (FakeOutline runs successfully and counts itself).
        _write(os.path.join(base, "raw_materials", "experimental_log.md"), "a changed log\n")
        FakeOutline.count = 0
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=FakeOutline,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert FakeOutline.count == 1, f"outline did not re-run after log changed (count={FakeOutline.count})"
    print("TEST 6 PASS: changed experimental log invalidates the recorded outline step")


# ---------------------------------------------------------------------------
# Test 8 (concern #4): legacy steps recorded before fingerprints existed must rerun
# ---------------------------------------------------------------------------
def test_legacy_step_without_inputs_reruns():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        _write(os.path.join(base, "outline.json"), "{}\n")

        # Legacy shape: no "inputs" key (recorded before fingerprints existed).
        state = {"sid": os.path.basename(base), "s": 1.0, "u": 1.0, "steps": {
            "outline": {"ok": 1, "t": 1.0, "out": [os.path.join(base, "outline.json")]},
        }}
        with open(os.path.join(base, "checkpoint.json"), "w", encoding="utf-8") as f:
            json.dump(state, f)

        fp = _fp_base(base, tpl)
        FakeOutline.count = 0
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=FakeOutline,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert FakeOutline.count == 1, "legacy step without inputs did not rerun (count=%d)" % FakeOutline.count
    print("TEST 8 PASS: legacy step without inputs reruns on resume")


# ---------------------------------------------------------------------------
# Test 9 (concern #5): a recorded output whose hash no longer matches must rerun
# ---------------------------------------------------------------------------
def test_output_hash_mismatch_reruns():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)
        outline_path = os.path.join(base, "outline.json")
        _write(outline_path, "{}\n")

        fp = _fp_base(base, tpl)
        # Record outline as done with a WRONG output sha256.
        state = {"sid": os.path.basename(base), "s": 1.0, "u": 1.0, "steps": {
            "outline": {"ok": 1, "t": 1.0, "inputs": fp,
                        "outputs": [{"path": outline_path, "sha256": "deadbeef"}]},
        }}
        with open(os.path.join(base, "checkpoint.json"), "w", encoding="utf-8") as f:
            json.dump(state, f)

        FakeOutline.count = 0
        FakeRefinement.seen = []
        with _patched(
            pw,
            OutlineAgent=FakeOutline,
            HybridLiteratureAgent=FakeLiterature,
            SectionWritingAgent=FakeSection,
            ContentRefinementAgent=FakeRefinement,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert FakeOutline.count == 1, "step with mismatched output hash did not rerun (count=%d)" % FakeOutline.count
    print("TEST 9 PASS: output hash mismatch reruns the step")


class CaptureSection(ChainSection):
    seen_outline_path = None
    seen_outline_text = None

    def __init__(self, *a, **k):
        super().__init__()
        CaptureSection.seen_outline_path = k.get("outline_path")
        CaptureSection.seen_outline_text = None
        if CaptureSection.seen_outline_path and os.path.exists(
            CaptureSection.seen_outline_path
        ):
            with open(CaptureSection.seen_outline_path, "r", encoding="utf-8") as f:
                CaptureSection.seen_outline_text = f.read()


def test_outline_not_overwritten_by_literature():
    with tempfile.TemporaryDirectory() as base:
        tpl = os.path.join(base, "tpl")
        _mk_template(tpl)
        _mk_inputs(base)

        ChainOutline.count = ChainLit.count = ChainSection.count = ChainRef.count = 0
        ChainRef.seen = []
        CaptureSection.seen_outline_path = None
        CaptureSection.seen_outline_text = None

        with _patched(
            pw,
            OutlineAgent=ChainOutline,
            HybridLiteratureAgent=ChainLit,
            SectionWritingAgent=CaptureSection,
            ContentRefinementAgent=ChainRef,
        ):
            ok = pw.write_single_paper(
                base_dir=base,
                latex_template_dir=tpl,
                idea_filename="idea_sparse.md",
                experimental_log_filename="experimental_log.md",
            )
        assert ok is True
        assert ChainOutline.count == 1 and ChainLit.count == 1

        outline_path = os.path.join(base, "outline.json")
        with open(outline_path, "r", encoding="utf-8") as f:
            outline = json.loads(f.read())
        assert "log" in outline and "outline" not in outline, \
            "outline.json was overwritten by the citation-injected outline"

        cited_path = os.path.join(base, "outline_with_citations.json")
        with open(cited_path, "r", encoding="utf-8") as f:
            cited = json.loads(f.read())
        assert "outline" in cited

        assert CaptureSection.seen_outline_path == cited_path, \
            "section writing did not receive the citation-injected outline"
        assert CaptureSection.seen_outline_text is not None
        assert json.loads(CaptureSection.seen_outline_text) == cited

        lit_dir = os.path.join(base, "literature_agent_output")
        reloaded = ckpt.load_checkpoint(base)
        assert ckpt.step_done(
            reloaded, "outline", requires=[outline_path],
            fingerprint=_fp_for(base, tpl),
        ), "outline step lost its cache after one full run"
        assert ckpt.step_done(
            reloaded, "literature",
            requires=[
                os.path.join(lit_dir, "outline_v1.json"),
                os.path.join(lit_dir, "updated_template.tex"),
                os.path.join(lit_dir, "references.bib"),
            ],
            fingerprint=_fp_for(base, tpl, prev_outputs=[outline_path]),
        ), "literature step lost its cache after one full run"
    print("TEST 10 PASS: cited outline no longer overwrites outline.json (lit step stays cached)")


def main():
    test_checkpoint_helper()
    test_outline_skipped_on_resume()
    test_outline_runs_without_checkpoint()
    test_draft_restored_on_resume()
    test_plotting_writer_full_resume()
    test_chained_fingerprint_invalidates_downstream()
    test_changed_input_invalidates_checkpoint()
    test_legacy_step_without_inputs_reruns()
    test_output_hash_mismatch_reruns()
    test_outline_not_overwritten_by_literature()
    print("\nALL 10 RESUME TESTS PASSED")


if __name__ == "__main__":
    main()
