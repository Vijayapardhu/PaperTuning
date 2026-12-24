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

import os
import os.path as osp
import shutil
import traceback
import json
import time
import tqdm
from concurrent.futures import ProcessPoolExecutor, as_completed

from concurrent.futures import ThreadPoolExecutor
from methods import checkpoint as ckpt

from methods.agents.outline_agent import OutlineAgent
from methods.agents.literature_review_agent import HybridLiteratureAgent
from methods.agents.section_writing_agent import SectionWritingAgent
from methods.agents.content_refinement_agent import ContentRefinementAgent
from methods.agents.plotting_agent import PlottingAgent

from utils.common_utils import (
    create_log_folder,
)
from utils.plagiarism import run_plagiarism_fix
from utils.pdf_utils import assert_complete_latex, assert_pdf_artifact, tex_to_docx
from utils.fact_check import (
    check_boilerplate_text,
    deduplicate_bibliography,
)


# ============================================================================
# Checkpoint / resume helpers live in methods.checkpoint so both writers
# (with and without plotting) record and skip steps identically.
# ============================================================================


def _base_fields(
    provider,
    idea_file_path,
    experimental_log_file_path,
    latex_template_path,
    guidelines_path,
    materials_dir,
    writer_model_name,
    reflection_model_name,
    plotting_model_name,
    research_cutoff,
):
    """Stable fields every step fingerprint depends on.

    Only file *contents* (never paths), model names, provider id, the pipeline
    version, raw-material digest, and the cutoff. No run ids, timestamps,
    absolute paths, or secrets.
    """
    import hashlib

    digest = hashlib.sha256()
    for name in sorted(os.listdir(materials_dir)):
        path = osp.join(materials_dir, name)
        if not osp.isfile(path):
            continue
        digest.update(name.encode("utf-8"))
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                digest.update(chunk)
    return {
        "pipeline_version": ckpt.PIPELINE_VERSION,
        "provider": provider,
        "idea": _read_text(idea_file_path),
        "experimental_log": _read_text(experimental_log_file_path),
        "template": _read_text(latex_template_path),
        "guidelines": _read_text(guidelines_path),
        "raw_materials": digest.hexdigest(),
        "writer_model": writer_model_name,
        "reflection_model": reflection_model_name,
        "plotting_model": plotting_model_name,
        "research_cutoff": research_cutoff,
    }


def run_fingerprint(
    base_dir: str,
    idea_file_path: str,
    experimental_log_file_path: str,
    latex_template_path: str,
    guidelines_path: str,
    materials_dir: str,
    writer_model_name: str,
    reflection_model_name: str,
    plotting_model_name: str,
    research_cutoff: str,
    provider: str | None = None,
) -> str:
    """Hash of everything the recorded steps depend on.

    The plotting path additionally depends on the raw materials (the plotting
    agent reads them) and on the plotting model, so it changes the
    fingerprint and invalidate the recorded steps.
    """
    fields = _base_fields(
        provider,
        idea_file_path,
        experimental_log_file_path,
        latex_template_path,
        guidelines_path,
        materials_dir,
        writer_model_name,
        reflection_model_name,
        plotting_model_name,
        research_cutoff,
    )
    return ckpt.inputs_fingerprint(fields)


def _apply_runtime_length(guidelines_path, target_pages):
    """Append the per-run total-length requirement to this run's copy of
    guidelines.md (the template dir itself is never modified). The appended
    text is inside the fingerprinted guidelines content, so changing
    target_pages correctly invalidates checkpointed steps on resume.
    """
    if not target_pages:
        return
    # Idempotent on resume: never append twice (would change the fingerprint
    # and wrongly invalidate checkpointed steps whose inputs already match).
    with open(guidelines_path, encoding="utf-8") as f:
        if "Runtime length requirement (this run)" in f.read():
            return
    note = (
        f"\n\n## Runtime length requirement (this run)\n\n"
        f"- **Total length: at most {target_pages} pages including references.** "
        f"The reference list (and appendices, if any) count toward that total: "
        f"budget the outline and every section so the complete document, "
        f"bibliography included, fits within {target_pages} pages.\n"
    )
    with open(guidelines_path, "a", encoding="utf-8") as f:
        f.write(note)
    print(
        f">> Runtime length requirement appended: <= {target_pages} pages "
        "including references"
    )


def write_single_paper(
    base_dir,
    latex_template_dir,
    idea_filename="idea_dense.md",
    experimental_log_filename="experimental_log.md",
    writer_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    reflection_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    plotting_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    research_cutoff: str = "2024-11",
    plotting_max_critic_rounds: int = 3,
    plagiarism_threshold: float = 0.25,
    fact_check_threshold: float = 0.5,
    provider: str | None = None,
    target_pages: int | None = None,
):
    latex_writeup_dir = osp.join(base_dir, "latex_writeup")
    pdf_file = osp.join(base_dir, "final_paper.pdf")

    time_log = {}
    time_log["Start_Time_Absolute"] = time.time()

    if osp.exists(latex_writeup_dir):
        shutil.rmtree(latex_writeup_dir)
    if osp.exists(pdf_file):
        os.remove(pdf_file)

    materials_dir = osp.join(base_dir, "raw_materials")

    figures_dir = osp.join(latex_writeup_dir, "figures")
    os.makedirs(figures_dir, exist_ok=True)

    max_n_tries = 3
    cur_try = 0
    succeed = False

    while (not succeed) and (cur_try < max_n_tries):
        try:
            assert osp.exists(
                materials_dir
            ), f"Please make sure '{materials_dir}' exists!"

            shutil.copytree(latex_template_dir, latex_writeup_dir, dirs_exist_ok=True)

            guidelines_path = osp.join(latex_writeup_dir, "guidelines.md")
            latex_template_path = osp.join(latex_writeup_dir, "template.tex")

            idea_file_path = osp.join(materials_dir, idea_filename)
            experimental_log_file_path = osp.join(
                materials_dir, experimental_log_filename
            )

            assert osp.exists(
                guidelines_path
            ), f"No guidelines file detected at '{guidelines_path}'!"
            assert osp.exists(
                latex_template_path
            ), f"No template file detected at '{latex_template_path}'!"
            assert osp.exists(
                idea_file_path
            ), f"No idea file detected at '{idea_file_path}'!"
            assert osp.exists(
                experimental_log_file_path
            ), f"No experimental log file detected at '{experimental_log_file_path}'!"

            _apply_runtime_length(guidelines_path, target_pages)

            # --- Checkpoint / resume -------------------------------------------------
            checkpoint = ckpt.load_checkpoint(base_dir)
            # Fingerprint everything a step's result depends on. Steps recorded
            # before fingerprints existed (no `inputs` key) always re-run.
            fields = _base_fields(
                provider,
                idea_file_path,
                experimental_log_file_path,
                latex_template_path,
                guidelines_path,
                materials_dir,
                writer_model_name,
                reflection_model_name,
                plotting_model_name,
                research_cutoff,
            )
            base_fp = ckpt.inputs_fingerprint(fields)
            print(
                ">> Resume fingerprint fields: "
                + json.dumps(fields, sort_keys=True)
            )
            done = list(checkpoint.get("steps", {}).keys())
            cp_path = ckpt.checkpoint_path(base_dir)
            print(
                f">> Debug: checkpoint path={cp_path}, exists={osp.exists(cp_path)}, "
                f"done_steps={done}"
            )
            if done:
                print(
                    f">> Resuming from checkpoint: already done: {', '.join(done)}"
                )

            ###############################################################################################
            # Step 1: Call outline agent
            outline_file_path = osp.join(base_dir, "outline.json")
            outline_fp = base_fp
            if not ckpt.step_done(
                checkpoint,
                "outline",
                requires=[outline_file_path],
                fingerprint=outline_fp,
            ):
                _t0 = time.time()
                outline_agent = OutlineAgent(
                    model_name=writer_model_name, cutoff_date=research_cutoff
                )
                outline_agent.run(
                    idea_file=idea_file_path,
                    experimental_log_file=experimental_log_file_path,
                    latex_template_file=latex_template_path,
                    conference_guidelines_file=guidelines_path,
                    output_filepath=outline_file_path,
                )
                time_log["OutlineAgent"] = time.time() - _t0
                ckpt.record_step(
                    checkpoint,
                    base_dir,
                    "outline",
                    _t0,
                    [outline_file_path],
                    fingerprint=outline_fp,
                )
            else:
                print(">> Checkpoint: Outline already complete, skipping.")
                outline_file_path = osp.join(base_dir, "outline.json")
                time_log["OutlineAgent"] = 0.0

            ###############################################################################################
            # Step 2: Call HybridLiteratureAgent and PlottingAgent in parallel
            literature_agent_output_dir = osp.join(base_dir, "literature_agent_output")
            plotting_results_path = osp.join(base_dir, "plotting_results.json")

            def run_literature_agent():
                print("[DEBUG] Starting run_literature_agent")
                literature_agent = HybridLiteratureAgent(
                    idea_path=idea_file_path,
                    experimental_log_path=experimental_log_file_path,
                    latex_template_path=latex_template_path,
                    conference_guidelines_path=guidelines_path,
                    output_dir=literature_agent_output_dir,
                    model_name=writer_model_name,
                    max_workers=3,
                )
                literature_agent.run(
                    outline_path=outline_file_path,
                    cutoff_date=research_cutoff,
                )
                print("[DEBUG] Finished run_literature_agent")
                return True

            def run_plotting_agent():
                print("[DEBUG] Starting run_plotting_agent")
                from utils.diagram_layout import profile_from_template_file
                plotting_agent = PlottingAgent(
                    model_name=plotting_model_name,
                    max_critic_rounds=plotting_max_critic_rounds,
                    venue_profile=profile_from_template_file(latex_template_path),
                )
                res = plotting_agent.run(
                    outline_json_path=outline_file_path,
                    raw_materials_dir=materials_dir,
                    output_filepath=plotting_results_path,
                )
                print("[DEBUG] Finished run_plotting_agent")
                return res

            lit_outline_v1 = osp.join(literature_agent_output_dir, "outline_v1.json")
            lit_updated_template = osp.join(
                literature_agent_output_dir, "updated_template.tex"
            )
            lit_references = osp.join(literature_agent_output_dir, "references.bib")
            cited_outline_path = osp.join(base_dir, "outline_with_citations.json")
            lit_fp, _ = ckpt.step_fingerprint(fields, [outline_file_path])
            need_lit = not ckpt.step_done(
                checkpoint,
                "literature",
                requires=[lit_outline_v1, lit_updated_template, lit_references],
                fingerprint=lit_fp,
            )
            need_plot = not ckpt.step_done(
                checkpoint,
                "plotting",
                requires=[plotting_results_path],
                fingerprint=lit_fp,
            )

            if need_lit or need_plot:
                _t1 = time.time()
                with ThreadPoolExecutor(max_workers=2) as executor:
                    futures = []
                    if need_lit:
                        futures.append(("literature", executor.submit(run_literature_agent)))
                    if need_plot:
                        futures.append(("plotting", executor.submit(run_plotting_agent)))

                    plot_results = []
                    for name, fut in futures:
                        res = fut.result()
                        if name == "plotting":
                            plot_results = res
                time_log["Parallel_Lit_and_Plot"] = time.time() - _t1

                _t_now = time.time()
                if need_lit:
                    ckpt.record_step(
                        checkpoint,
                        base_dir,
                        "literature",
                        _t1,
                        [lit_outline_v1, lit_updated_template, lit_references],
                        fingerprint=lit_fp,
                    )
                if need_plot:
                    ckpt.record_step(
                        checkpoint,
                        base_dir,
                        "plotting",
                        _t1,
                        [plotting_results_path],
                        fingerprint=lit_fp,
                    )
            else:
                print(">> Checkpoint: Literature and Plotting already complete, skipping.")
                if osp.exists(plotting_results_path):
                    with open(plotting_results_path, "r", encoding="utf-8") as f:
                        plot_results = json.load(f)
                else:
                    plot_results = []

            figures_info = []
            for plot_obj in plot_results:
                if "image_path" in plot_obj:
                    src_plot = osp.join(base_dir, plot_obj["image_path"])
                    dst_plot = osp.join(latex_writeup_dir, plot_obj["image_path"])
                    if osp.exists(src_plot):
                        os.makedirs(osp.dirname(dst_plot), exist_ok=True)
                        shutil.copy(src_plot, dst_plot)
                        clean_name = osp.basename(dst_plot)
                        figures_info.append(
                            {"name": clean_name, "caption": plot_obj.get("caption", "")}
                        )

            with open(osp.join(figures_dir, "info.json"), "w") as f:
                json.dump(figures_info, f, indent=4)

            # Copy literature agent outputs into latex_writeup_dir (needed even
            # when resuming, since latex_writeup_dir is recreated from the base
            # template at the start of every run).
            if need_lit or ckpt.step_done(
                checkpoint, "literature", fingerprint=lit_fp
            ):
                shutil.copy(
                    osp.join(literature_agent_output_dir, "outline_v1.json"),
                    cited_outline_path,
                )
                shutil.copy(
                    osp.join(literature_agent_output_dir, "updated_template.tex"),
                    osp.join(latex_writeup_dir, "template.tex"),
                )
                shutil.copy(
                    osp.join(literature_agent_output_dir, "references.bib"),
                    osp.join(latex_writeup_dir, "references.bib"),
                )

            ###############################################################################################
            # Step 3. Call SectionWritingAgent
            citation_map_path = osp.join(
                literature_agent_output_dir, "citation_map.json"
            )
            raw_draft_tex_path = osp.join(latex_writeup_dir, "raw_draft_paper.tex")
            # latex_writeup_dir is recreated from the base template on every
            # attempt, so a completed draft is restored from the checkpoint.
            draft_tex = ckpt.saved_draft(checkpoint)
            sec_fp, _ = ckpt.step_fingerprint(
                fields, [lit_outline_v1, lit_updated_template, lit_references]
            )
            section_writing_done = ckpt.step_done(
                checkpoint, "section_writing", fingerprint=sec_fp
            )
            if not section_writing_done or draft_tex is None:
                _t2 = time.time()
                section_writing_agent = SectionWritingAgent(
                    outline_path=cited_outline_path
                    if osp.exists(cited_outline_path)
                    else outline_file_path,
                    template_path=osp.join(latex_writeup_dir, "template.tex"),
                    idea_path=idea_file_path,
                    experimental_log_path=experimental_log_file_path,
                    citation_map_path=citation_map_path,
                    figures_info_path=osp.join(figures_dir, "info.json"),
                    guidelines_path=guidelines_path,
                    model_name=writer_model_name,
                )
                section_writing_agent.run(output_path=raw_draft_tex_path)
                time_log["SectionWritingAgent"] = time.time() - _t2
                # Persist tex content so it survives latex_writeup_dir recreation on resume.
                with open(raw_draft_tex_path, "r", encoding="utf-8") as f:
                    draft_tex = f.read()
                ckpt.record_step(
                    checkpoint,
                    base_dir,
                    "section_writing",
                    _t2,
                    [raw_draft_tex_path],
                    extra={"draft": draft_tex},
                    fingerprint=sec_fp,
                )
            else:
                print(">> Checkpoint: Section Writing already complete, skipping.")
                time_log["SectionWritingAgent"] = 0.0
                # Restore raw_draft_paper.tex (latex_writeup_dir was recreated
                # from the base template, deleting the previous output).
                with open(raw_draft_tex_path, "w", encoding="utf-8") as f:
                    f.write(draft_tex)

            ###############################################################################################
            # Step 3.5: Plagiarism Check & Auto-Fix
            paper_original_tex_path = osp.join(latex_writeup_dir, "paper_original.tex")
            plagiarism_report_path = osp.join(base_dir, "plagiarism_report.json")
            pl_fp, _ = ckpt.step_fingerprint(fields, [raw_draft_tex_path])
            if not ckpt.step_done(
                checkpoint, "plagiarism_check", fingerprint=pl_fp
            ):
                _t_pl = time.time()
                # Keep the original draft as paper_original.tex
                shutil.copy(raw_draft_tex_path, paper_original_tex_path)

                # Build sources: literature abstracts + user idea + experimental log
                sources = []
                citation_map_path = osp.join(
                    literature_agent_output_dir, "citation_map.json"
                )
                if osp.exists(citation_map_path):
                    try:
                        with open(citation_map_path, "r", encoding="utf-8") as f:
                            citation_map = json.load(f)
                        for key, entry in citation_map.items():
                            abs_text = entry.get("abstract", "").strip()
                            title = entry.get("title", key)
                            if abs_text:
                                sources.append(
                                    (key, f"Title: {title}\nAbstract: {abs_text}")
                                )
                    except (json.JSONDecodeError, OSError):
                        pass
                # Add user idea and log as sources
                if osp.exists(idea_file_path):
                    try:
                        with open(idea_file_path, "r", encoding="utf-8") as f:
                            idea_text = f.read().strip()
                        if idea_text:
                            sources.append(("user_idea", idea_text))
                    except OSError:
                        pass
                if osp.exists(experimental_log_file_path):
                    try:
                        with open(experimental_log_file_path, "r", encoding="utf-8") as f:
                            log_text = f.read().strip()
                        if log_text:
                            sources.append(("user_experimental_log", log_text))
                    except OSError:
                        pass

                print(f">> Plagiarism check: {len(sources)} sources loaded, "
                      f"threshold={plagiarism_threshold}")
                try:
                    clean_tex, report = run_plagiarism_fix(
                        tex=open(raw_draft_tex_path, "r", encoding="utf-8").read(),
                        sources=sources,
                        threshold=plagiarism_threshold,
                        max_rounds=2,
                        model_name=writer_model_name,
                    )
                    # Overwrite draft with cleaned tex
                    with open(raw_draft_tex_path, "w", encoding="utf-8") as f:
                        f.write(clean_tex)
                    with open(plagiarism_report_path, "w", encoding="utf-8") as f:
                        json.dump(report, f, indent=2)
                    time_log["PlagiarismCheck"] = time.time() - _t_pl
                    print(f">> Plagiarism check done: "
                          f"before={report['overall_similarity_before']:.3f}, "
                          f"after={report['overall_similarity_after']:.3f}, "
                          f"rounds={report['rounds_used']}")
                    if report.get("still_above_threshold"):
                        detail = "; ".join(
                            f"{s['id']} (score {s['score']}, source {s['source_id']})"
                            for s in report["still_above_threshold"]
                        )
                        raise ValueError(
                            f"Plagiarism check FAILED: {len(report['still_above_threshold'])} "
                            f"paragraph(s) still above threshold {plagiarism_threshold} "
                            f"after {report['rounds_used']} rounds: {detail}"
                        )
                except ValueError:
                    raise
                ckpt.record_step(
                    checkpoint,
                    base_dir,
                    "plagiarism_check",
                    _t_pl,
                    [raw_draft_tex_path, plagiarism_report_path],
                    fingerprint=pl_fp,
                )
                # Persist the cleaned draft and the pre-fix original so a resume
                # keeps the plagiarism fixes (the output dir is wiped on retry).
                with open(raw_draft_tex_path, "r", encoding="utf-8") as f:
                    checkpoint["draft"] = f.read()
                if osp.exists(paper_original_tex_path):
                    with open(paper_original_tex_path, "r", encoding="utf-8") as f:
                        checkpoint["original"] = f.read()
                ckpt.save_checkpoint(base_dir, checkpoint)
            else:
                print(">> Checkpoint: Plagiarism Check already complete, skipping.")
                time_log["PlagiarismCheck"] = 0.0
                if checkpoint.get("original"):
                    with open(paper_original_tex_path, "w", encoding="utf-8") as f:
                        f.write(checkpoint["original"])

            ###############################################################################################
            # Step 4: Content Reflection
            content_refinement_workdir = os.path.join(
                base_dir, "content_refinement_workdir"
            )
            content_refinment_agent_output_pdf_path = os.path.join(
                content_refinement_workdir, "final_refined_paper.pdf"
            )
            ref_fp, _ = ckpt.step_fingerprint(fields, [raw_draft_tex_path])
            if not ckpt.step_done(
                checkpoint,
                "content_refinement",
                requires=[
                    content_refinment_agent_output_pdf_path,
                    osp.join(content_refinement_workdir, "final_refined_paper.tex"),
                ],
                fingerprint=ref_fp,
            ):
                if os.path.exists(content_refinement_workdir):
                    shutil.rmtree(content_refinement_workdir)
                os.makedirs(content_refinement_workdir, exist_ok=True)

                shutil.copytree(
                    latex_writeup_dir,
                    content_refinement_workdir,
                    dirs_exist_ok=True,
                )

                _t3 = time.time()
                content_refinement_agent = ContentRefinementAgent(
                    experimental_log_path=experimental_log_file_path,
                    citation_map_path=citation_map_path,
                    guidelines_path=guidelines_path,
                    model_name=reflection_model_name,
                    max_reflections=3,
                    work_dir=content_refinement_workdir,
                )
                content_refinment_agent_output_pdf_path = content_refinement_agent.run(
                    texfile_path=raw_draft_tex_path
                )
                time_log["ContentRefinementAgent"] = time.time() - _t3
                time_log["Total_Time_Span"] = (
                    time.time() - time_log["Start_Time_Absolute"]
                )

                with open(osp.join(base_dir, "time_breakdown.json"), "w") as f:
                    json.dump(time_log, f, indent=4)

                assert osp.exists(
                    content_refinment_agent_output_pdf_path
                ), f"Content Refinement Agent failed to produce final PDF at {content_refinment_agent_output_pdf_path}!"

                ckpt.record_step(
                    checkpoint,
                    base_dir,
                    "content_refinement",
                    _t3,
                    [content_refinment_agent_output_pdf_path],
                    fingerprint=ref_fp,
                )
                ckpt.save_checkpoint(base_dir, checkpoint)
            else:
                print(">> Checkpoint: Content Refinement already complete, skipping.")
                time_log["ContentRefinementAgent"] = 0.0

            ###############################################################################################
            # Step 4.1: Boilerplate / Pipeline-Text Failure Check
            # Runs on the refined tex (the artifact that ships), not the
            # pre-refinement draft.
            final_refined_tex_path = osp.join(
                content_refinement_workdir, "final_refined_paper.tex"
            )
            _t_bp = time.time()
            tex_for_bp = open(final_refined_tex_path, "r", encoding="utf-8").read()
            bp_found = check_boilerplate_text(tex_for_bp)
            if bp_found:
                print(f">> Boilerplate check FAILED: found {len(bp_found)} boilerplate instance(s):")
                for b in bp_found:
                    print(f"    - {b}")
                raise ValueError(
                    f"Boilerplate/template text found in refined paper: {bp_found}. "
                    f"Remove pipeline boilerplate before continuing."
                )
            print(f">> Boilerplate check passed: clean draft.")
            time_log["BoilerplateCheck"] = time.time() - _t_bp

            ###############################################################################################
            # Step 4.2: Bibliography Deduplication
            _t_bd = time.time()
            tex_for_dedup = open(final_refined_tex_path, "r", encoding="utf-8").read()
            deduped_tex, removed_keys = deduplicate_bibliography(tex_for_dedup)
            if removed_keys:
                print(
                    f">> Bibliography dedup: removed {len(removed_keys)} duplicate entry(ies): {removed_keys}"
                )
                with open(final_refined_tex_path, "w", encoding="utf-8") as f:
                    f.write(deduped_tex)
            else:
                print(">> Bibliography dedup: no duplicates found.")
            time_log["BibliographyDedup"] = time.time() - _t_bd

            ###############################################################################################
            # Number consistency and the fact check are quality gates, not writer
            # steps: they run once, in methods/pipeline.py, for every run.

            # (The fact check runs as a gate in methods/pipeline.py.)

            final_pdf_path = osp.join(base_dir, "final_paper.pdf")
            src_path = content_refinment_agent_output_pdf_path
            final_refined_tex_path = osp.join(
                content_refinement_workdir, "final_refined_paper.tex"
            )
            # Fail fast on a truncated or incomplete refined tex before
            # registering any artifact. (The real ContentRefinementAgent always
            # writes this file; generate_paper's final_tex_path() catches a
            # missing one.)
            if osp.exists(final_refined_tex_path):
                assert_complete_latex(
                    open(final_refined_tex_path, encoding="utf-8").read(),
                    "write_single_paper final tex",
                )
            print(
                f" >> Copying final PDF from  {src_path} to {final_pdf_path}...\n"
            )
            assert_pdf_artifact(src_path, "write_single_paper")
            shutil.copy(src_path, final_pdf_path)
            assert_pdf_artifact(final_pdf_path, "write_single_paper final copy")
            print(" >> Final PDF saved to:\n", final_pdf_path)

            # Generate a Word document alongside the PDF (when the refined tex
            # exists; mocked test refinements may only produce the PDF).
            if osp.exists(final_refined_tex_path):
                final_docx_path = osp.join(base_dir, "final_paper.docx")
                tex_to_docx(final_refined_tex_path, final_docx_path, base_dir=base_dir)
                print(f" >> Final Word document saved to:\n  {final_docx_path}")

            succeed = True
            _t_compile = time.time()
            comp_fp, _ = ckpt.step_fingerprint(
                fields, [content_refinment_agent_output_pdf_path]
            )
            ckpt.record_step(
                checkpoint,
                base_dir,
                "compile",
                _t_compile,
                [final_pdf_path],
                fingerprint=comp_fp,
            )
            ckpt.save_checkpoint(base_dir, checkpoint)
            return True

        except Exception:
            print(f"[Try {cur_try+1}/{max_n_tries}] EXCEPTION in perform_writeup:")
            print(traceback.format_exc())
            cur_try += 1
            if cur_try < max_n_tries:
                print("Try again now...")

    print(f"Writeup failed after {max_n_tries}! Stop here.")
    return False


def _read_text(path: str) -> str:
    """Input file contents for the resume fingerprint; missing is an error."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def process_paper_task(
    paper,
    output_dir,
    latex_template_dir,
    idea_filename,
    experimental_log_filename,
    writer_model_name,
    plotting_model_name,
    plotting_max_critic_rounds,
    research_cutoff,
):
    """
    Worker function to process a single paper.
    Returns a dictionary with results to be handled by the main thread.
    """
    try:
        paper_id = paper["paper_id"]
        print(f"Starting processing for paper '{paper_id}'...")

        paper_dest_dir = osp.join(output_dir, paper_id)
        os.makedirs(paper_dest_dir, exist_ok=True)
        final_paper_path = osp.join(paper_dest_dir, "final_paper.pdf")

        result = {
            "paper_id": paper_id,
            "status": "failed",
            "paper_path": "",
        }

        if True:
            shutil.rmtree(paper_dest_dir, ignore_errors=True)
            os.makedirs(paper_dest_dir, exist_ok=True)

            content_dest_dir = osp.join(paper_dest_dir, "raw_materials")
            os.makedirs(content_dest_dir, exist_ok=True)
            print(
                f"Copying content_folder from {paper['content_folder']} to {content_dest_dir}..."
            )
            shutil.copytree(
                src=paper["content_folder"], dst=content_dest_dir, dirs_exist_ok=True
            )
            print(f"Copying original paper to {content_dest_dir}...")
            shutil.copy(
                src=paper["pdf_path"],
                dst=osp.join(content_dest_dir, "original_paper.pdf"),
            )

            success = write_single_paper(
                base_dir=paper_dest_dir,
                latex_template_dir=latex_template_dir,
                idea_filename=idea_filename,
                experimental_log_filename=experimental_log_filename,
                writer_model_name=writer_model_name,
                plotting_model_name=plotting_model_name,
                plotting_max_critic_rounds=plotting_max_critic_rounds,
                research_cutoff=research_cutoff,
            )

            if success:
                result["status"] = "success"
                result["paper_path"] = final_paper_path
                print(f"Paper {paper_id} successfully written!")
            else:
                print(f"Paper {paper_id} writing failed.")
                return result

        return result

    except Exception as e:
        print(f"CRITICAL ERROR in worker for paper {paper['paper_id']}: {e}")
        print(traceback.format_exc())
        return {"paper_id": paper["paper_id"], "status": "error", "error": str(e)}


def _load_papers_from_config(
    process_root_folder: bool,
    root_input_folder: str,
    paper_info_path: str,
    n_papers: int,
):
    """Loads a list of paper dictionaries from either a root folder or a JSON file."""
    if process_root_folder:
        if not root_input_folder:
            raise ValueError(
                "Please provide root_input_folder if process_root_folder is True."
            )
        all_papers_candidates = []
        all_paper_ids_raw = os.listdir(root_input_folder)
        all_paper_ids = [
            paper_id
            for paper_id in all_paper_ids_raw
            if os.path.isdir(os.path.join(root_input_folder, paper_id))
        ]
        for paper_id in all_paper_ids:
            content_folder = os.path.join(root_input_folder, paper_id, "raw_materials")
            pdf_path = os.path.join(root_input_folder, paper_id, f"{paper_id}.pdf")
            if not os.path.exists(content_folder) or not os.path.exists(pdf_path):
                continue
            paper_entry = {
                "paper_id": paper_id,
                "content_folder": content_folder,
                "pdf_path": pdf_path,
            }
            all_papers_candidates.append(paper_entry)
    else:
        if not paper_info_path:
            raise ValueError(
                "Please provide paper_info_path if process_root_folder is False."
            )
        with open(paper_info_path, "r") as f:
            all_papers_candidates = json.load(f)

    if n_papers < 0:
        n_papers = len(all_papers_candidates)
    else:
        n_papers = min(n_papers, len(all_papers_candidates))

    return all_papers_candidates[:n_papers]


def _load_logs(output_dir: str):
    """Loads existing logs to support resuming a batch job."""
    paper_writing_log_path = osp.join(output_dir, "paper_writing_log.json")
    write_log = {}
    if osp.exists(paper_writing_log_path):
        with open(paper_writing_log_path, "r") as f:
            write_log = json.load(f)
        print(f"Loaded existing writing log with {len(write_log)} entries.")

    return write_log


def _filter_and_prepare_papers(
    all_papers, write_log, process_root_folder, paper_info_path
):
    """Filters out completed papers and resolves paths."""
    papers_to_process = []
    base_info_dir = ""
    if (not process_root_folder) and (paper_info_path != ""):
        base_info_dir = osp.dirname(paper_info_path)

    for paper in all_papers:
        # Check if already successfully processed in log
        if (
            paper["paper_id"] in write_log
            and write_log[paper["paper_id"]].get("status") == "success"
            and osp.exists(write_log[paper["paper_id"]].get("paper_path", ""))
        ):
            continue

        if not osp.isabs(paper["content_folder"]):
            paper["content_folder"] = osp.join(base_info_dir, paper["content_folder"])
        if not osp.isabs(paper["pdf_path"]):
            paper["pdf_path"] = osp.join(base_info_dir, paper["pdf_path"])

        papers_to_process.append(paper)

    return papers_to_process


def run_batch_writeup(
    latex_template_dir: str,
    process_root_folder: bool = True,
    root_input_folder: str = "",
    paper_info_path: str = "",
    output_dir: str = "",
    output_dir_prefix: str = "",
    date_str: str = "",
    idea_filename: str = "idea_sparse.md",
    experimental_log_filename: str = "experimental_log.md",
    writer_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    plotting_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    plotting_max_critic_rounds: int = 3,
    research_cutoff: str = "2024-11",
    n_papers=-1,
    max_workers=4,
):
    if output_dir == "":
        output_dir = create_log_folder(prefix=output_dir_prefix, date_str=date_str)
    else:
        print(f"Resuming from output_dir = {output_dir}")
    os.makedirs(output_dir, exist_ok=True)

    all_papers = _load_papers_from_config(
        process_root_folder, root_input_folder, paper_info_path, n_papers
    )
    write_log = _load_logs(output_dir)

    papers_to_process = _filter_and_prepare_papers(
        all_papers, write_log, process_root_folder, paper_info_path
    )

    print(
        f"Starting batch writeup for {len(papers_to_process)} papers (skipped {len(all_papers) - len(papers_to_process)} already done)."
    )
    print(f"Parallel execution with max_workers={max_workers}")

    paper_writing_log_path = osp.join(output_dir, "paper_writing_log.json")
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                process_paper_task,
                paper,
                output_dir,
                latex_template_dir,
                idea_filename,
                experimental_log_filename,
                writer_model_name,
                plotting_model_name,
                plotting_max_critic_rounds,
                research_cutoff,
            ): paper["paper_id"]
            for paper in papers_to_process
        }

        for future in tqdm.tqdm(
            as_completed(futures), total=len(futures), desc="Writing Papers"
        ):
            paper_id = futures[future]
            try:
                result = future.result()

                write_log[paper_id] = {
                    "status": result["status"],
                    "paper_path": result.get("paper_path", ""),
                }

                with open(paper_writing_log_path, "w") as f:
                    json.dump(write_log, f, indent=4)

            except Exception as e:
                print(f"Exception handling result for paper {paper_id}: {e}")

    success_count = sum(
        1 for entry in write_log.values() if entry.get("status") == "success"
    )
    error_count = sum(
        1 for entry in write_log.values() if entry.get("status") in ["failed", "error"]
    )

    print("\n" + "=" * 50)
    print("BATCH PROCESSING COMPLETE")
    print(f"Total Papers: {len(all_papers)}")
    print(f"Successfully written: {success_count}")
    print(f"Failed/Error: {error_count}")
    print(f"Logs saved to: {output_dir}")
    print("=" * 50 + "\n")

    return paper_writing_log_path
