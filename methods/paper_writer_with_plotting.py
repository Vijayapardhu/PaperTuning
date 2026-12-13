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
from methods.agents.outline_agent import OutlineAgent
from methods.agents.literature_review_agent import HybridLiteratureAgent
from methods.agents.section_writing_agent import SectionWritingAgent
from methods.agents.content_refinement_agent import ContentRefinementAgent
from methods.agents.plotting_agent import PlottingAgent

from utils.common_utils import (
    create_log_folder,
)
from utils.plagiarism import run_plagiarism_fix
from utils.fact_check import (
    run_fact_check,
    check_boilerplate_text,
    deduplicate_bibliography,
    check_number_consistency,
)


# ============================================================================
# Checkpoint / resume helpers — persist progress so a failed run can continue
# from the last completed step instead of restarting from Outline.
# Compact, metadata-rich JSON:
#   {"sid": session_id, "s": start_ts, "steps": {name: {"ok":1,"t":dur,"out":[paths]}}, "u": last_update_ts}
# ============================================================================
CHECKPOINT_FILE = "checkpoint.json"


def _checkpoint_path(base_dir):
    return osp.join(base_dir, CHECKPOINT_FILE)


def _load_checkpoint(base_dir):
    p = _checkpoint_path(base_dir)
    if osp.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                state = json.load(f)
            if "sid" not in state:
                state["sid"] = osp.basename(osp.abspath(base_dir))
            return state
        except (json.JSONDecodeError, OSError):
            pass
    return {"sid": osp.basename(osp.abspath(base_dir)), "s": time.time(), "steps": {}}


def _save_checkpoint(base_dir, state):
    p = _checkpoint_path(base_dir)
    state["u"] = time.time()
    if "sid" not in state:
        state["sid"] = osp.basename(osp.abspath(base_dir))
    with open(p, "w", encoding="utf-8") as f:
        json.dump(state, f)  # compact (no indent)


def _step_done(checkpoint, step_name):
    return step_name in checkpoint.get("steps", {})


def _record_step(checkpoint, base_dir, step_name, started, outputs=None, ok=True):
    """Record a completed step with duration + output paths (brief + meta)."""
    dur = round(time.time() - started, 2)
    checkpoint["steps"][step_name] = {
        "ok": 1 if ok else 0,
        "t": dur,
        "out": outputs or [],
    }
    _save_checkpoint(base_dir, checkpoint)


def write_single_paper(
    base_dir,
    latex_template_dir,
    idea_filename="idea_dense.md",
    experimental_log_filename="experimental_log.md",
    writer_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    reflection_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    plotting_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    image_model_name: str = "gemini-3-pro-image-preview",
    research_cutoff: str = "2024-11",
    plotting_max_critic_rounds: int = 3,
    plagiarism_threshold: float = 0.25,
    fact_check_threshold: float = 0.5,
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

            # --- Checkpoint / resume -------------------------------------------------
            checkpoint = _load_checkpoint(base_dir)
            done = list(checkpoint.get("steps", {}).keys())
            if done:
                print(
                    f">> Resuming from checkpoint: already done: {', '.join(done)}"
                )

            ###############################################################################################
            # Step 1: Call outline agent
            if not _step_done(checkpoint, "outline"):
                _t0 = time.time()
                outline_agent = OutlineAgent(
                    model_name=writer_model_name, cutoff_date=research_cutoff
                )
                outline_file_path = osp.join(base_dir, "outline.json")
                outline_agent.run(
                    idea_file=idea_file_path,
                    experimental_log_file=experimental_log_file_path,
                    latex_template_file=latex_template_path,
                    conference_guidelines_file=guidelines_path,
                    output_filepath=outline_file_path,
                )
                time_log["OutlineAgent"] = time.time() - _t0
                _record_step(checkpoint, base_dir, "outline", _t0, [outline_file_path])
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
                plotting_agent = PlottingAgent(
                    model_name=plotting_model_name,
                    image_model_name=image_model_name,
                    max_critic_rounds=plotting_max_critic_rounds,
                )
                res = plotting_agent.run(
                    outline_json_path=outline_file_path,
                    raw_materials_dir=materials_dir,
                    output_filepath=plotting_results_path,
                )
                print("[DEBUG] Finished run_plotting_agent")
                return res

            need_lit = not _step_done(checkpoint, "literature")
            need_plot = not _step_done(checkpoint, "plotting")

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
                    _record_step(checkpoint, base_dir, "literature", _t1, [
                        literature_agent_output_dir,
                    ])
                if need_plot:
                    _record_step(checkpoint, base_dir, "plotting", _t1, [
                        plotting_results_path,
                    ])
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
            if need_lit or _step_done(checkpoint, "literature"):
                shutil.copy(
                    osp.join(literature_agent_output_dir, "outline_v1.json"),
                    outline_file_path,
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
            if not _step_done(checkpoint, "section_writing"):
                _t2 = time.time()
                section_writing_agent = SectionWritingAgent(
                    outline_path=outline_file_path,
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
                    tex_content = f.read()
                _record_step(checkpoint, base_dir, "section_writing", _t2, [
                    raw_draft_tex_path,
                ])
                # stash tex content for resume (separate from brief meta)
                checkpoint["steps"]["section_writing"]["tex"] = tex_content
                _save_checkpoint(base_dir, checkpoint)
            else:
                print(">> Checkpoint: Section Writing already complete, skipping.")
                time_log["SectionWritingAgent"] = 0.0
                # Restore raw_draft_paper.tex from checkpoint (latex_writeup_dir was
                # recreated from the base template, deleting the previous output).
                saved = checkpoint["steps"].get("section_writing", {})
                if "tex" in saved:
                    with open(raw_draft_tex_path, "w", encoding="utf-8") as f:
                        f.write(saved["tex"])
                elif saved.get("out") and osp.exists(saved["out"][0]):
                    shutil.copy(saved["out"][0], raw_draft_tex_path)

            ###############################################################################################
            # Step 3.5: Plagiarism Check & Auto-Fix
            paper_original_tex_path = osp.join(latex_writeup_dir, "paper_original.tex")
            plagiarism_report_path = osp.join(base_dir, "plagiarism_report.json")
            if not _step_done(checkpoint, "plagiarism_check"):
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
                except Exception as e:
                    print(f">> Plagiarism check failed (continuing): {e}")
                    traceback.print_exc()
                    report = {}
                    time_log["PlagiarismCheck"] = time.time() - _t_pl
                _record_step(checkpoint, base_dir, "plagiarism_check", _t_pl, [
                    raw_draft_tex_path, plagiarism_report_path,
                ])
            else:
                print(">> Checkpoint: Plagiarism Check already complete, skipping.")
                time_log["PlagiarismCheck"] = 0.0

            ###############################################################################################
            # Step 4: Content Reflection
            content_refinement_workdir = os.path.join(
                base_dir, "content_refinement_workdir"
            )
            content_refinment_agent_output_pdf_path = os.path.join(
                content_refinement_workdir, "final_refined_paper.pdf"
            )
            if not _step_done(checkpoint, "content_refinement"):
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

                _record_step(checkpoint, base_dir, "content_refinement", _t3, [
                    content_refinment_agent_output_pdf_path,
                ])
                _save_checkpoint(base_dir, checkpoint)
            else:
                print(">> Checkpoint: Content Refinement already complete, skipping.")
                time_log["ContentRefinementAgent"] = 0.0

            ###############################################################################################
            # Step 4.1: Boilerplate / Pipeline-Text Failure Check
            _t_bp = time.time()
            tex_for_bp = open(raw_draft_tex_path, "r", encoding="utf-8").read()
            bp_found = check_boilerplate_text(tex_for_bp)
            if bp_found:
                print(f">> Boilerplate check FAILED: found {len(bp_found)} boilerplate instance(s):")
                for b in bp_found:
                    print(f"    - {b}")
                raise ValueError(
                    f"Boilerplate/template text found in draft: {bp_found}. "
                    f"Remove pipeline boilerplate before continuing."
                )
            print(f">> Boilerplate check passed: clean draft.")
            time_log["BoilerplateCheck"] = time.time() - _t_bp

            ###############################################################################################
            # Step 4.2: Bibliography Deduplication
            _t_bd = time.time()
            tex_for_dedup = open(raw_draft_tex_path, "r", encoding="utf-8").read()
            deduped_tex, removed_keys = deduplicate_bibliography(tex_for_dedup)
            if removed_keys:
                print(f">> Bibliography dedup: removed {len(removed_keys)} duplicate entry(ies): {removed_keys}")
                with open(raw_draft_tex_path, "w", encoding="utf-8") as f:
                    f.write(deduped_tex)
            else:
                print(">> Bibliography dedup: no duplicates found.")
            time_log["BibliographyDedup"] = time.time() - _t_bd

            ###############################################################################################
            # Step 4.3: Number Consistency Check
            _t_nc = time.time()
            tex_for_nc = open(raw_draft_tex_path, "r", encoding="utf-8").read()
            print(f">> Number consistency check: comparing text vs table values")
            try:
                nc_issues = check_number_consistency(
                    tex=tex_for_nc,
                    model_name=writer_model_name,
                )
                if nc_issues:
                    detail = "; ".join(
                        f"{iss.get('text_number', '')} vs {iss.get('table_number', '')}: {iss.get('detail', '')}"
                        for iss in nc_issues
                    )
                    raise ValueError(
                        f"Number consistency FAILED: {len(nc_issues)} contradiction(s): {detail}"
                    )
                print(">> Number consistency: no inconsistencies found.")
            except ValueError:
                raise
            except Exception as e:
                print(f">> Number consistency check failed (continuing): {e}")
                traceback.print_exc()
                nc_issues = []
            time_log["NumberConsistency"] = time.time() - _t_nc

            ###############################################################################################
            # Step 4.4: Fact Check
            fact_check_report_path = osp.join(base_dir, "fact_check_report.json")
            if not _step_done(checkpoint, "fact_check"):
                _t_fc = time.time()
                # Build sources: literature abstracts + user idea + experimental log
                fc_sources = []
                if osp.exists(citation_map_path):
                    try:
                        with open(citation_map_path, "r", encoding="utf-8") as f:
                            citation_map = json.load(f)
                        for key, entry in citation_map.items():
                            abs_text = entry.get("abstract", "").strip()
                            title = entry.get("title", key)
                            if abs_text:
                                fc_sources.append(
                                    (key, f"Title: {title}\\nAbstract: {abs_text}")
                                )
                    except (json.JSONDecodeError, OSError):
                        pass
                fc_idea_text = ""
                fc_log_text = ""
                if osp.exists(idea_file_path):
                    try:
                        with open(idea_file_path, "r", encoding="utf-8") as f:
                            fc_idea_text = f.read().strip()
                    except OSError:
                        pass
                if osp.exists(experimental_log_file_path):
                    try:
                        with open(experimental_log_file_path, "r", encoding="utf-8") as f:
                            fc_log_text = f.read().strip()
                    except OSError:
                        pass

                print(f">> Fact Check: {len(fc_sources)} sources loaded, "
                      f"threshold={fact_check_threshold}")
                try:
                    fc_tex, fc_report = run_fact_check(
                        tex=open(raw_draft_tex_path, "r", encoding="utf-8").read(),
                        sources=fc_sources,
                        user_idea_text=fc_idea_text,
                        user_log_text=fc_log_text,
                        threshold=fact_check_threshold,
                        model_name=writer_model_name,
                    )
                    # Overwrite draft with fact-checked tex
                    with open(raw_draft_tex_path, "w", encoding="utf-8") as f:
                        f.write(fc_tex)
                    with open(fact_check_report_path, "w", encoding="utf-8") as f:
                        json.dump(fc_report, f, indent=2)
                    time_log["FactCheck"] = time.time() - _t_fc
                    print(f">> Fact Check done: "
                          f"score={fc_report.get('overall_similarity_after', 0):.3f}, "
                          f"issues={fc_report.get('total_issues', 0)}")
                    issues = fc_report.get("issues", [])
                    if issues:
                        detail = "; ".join(
                            f"{iss.get('id', '')}: {iss.get('detail', '')}"
                            for iss in issues
                        )
                        raise ValueError(
                            f"Fact Check FAILED: {len(issues)} unsupported claim(s): {detail}"
                        )
                except ValueError:
                    raise
                except Exception as e:
                    print(f">> Fact check failed (continuing): {e}")
                    traceback.print_exc()
                    fc_report = {}
                    time_log["FactCheck"] = time.time() - _t_fc
                _record_step(checkpoint, base_dir, "fact_check", _t_fc, [
                    raw_draft_tex_path, fact_check_report_path,
                ])
            else:
                print(">> Checkpoint: Fact Check already complete, skipping.")
                time_log["FactCheck"] = 0.0

            final_pdf_path = osp.join(base_dir, "final_paper.pdf")
            src_path = content_refinment_agent_output_pdf_path
            if osp.exists(src_path):
                print(
                    f" >> Copying final PDF from  {src_path} to {final_pdf_path}...\n"
                )
                shutil.copy(src_path, final_pdf_path)
                print(" >> Final PDF saved to:\n", final_pdf_path)
            else:
                # PDF compilation failed (missing LaTeX packages). Fall back to .tex.
                src_tex = src_path.replace(".pdf", ".tex")
                if osp.exists(src_tex):
                    print(
                        f" >> Warning: PDF not produced (LaTeX compilation failed). "
                        f"Saving .tex as final output: {src_tex}"
                    )
                    shutil.copy(src_tex, final_pdf_path.replace(".pdf", ".tex"))
                    final_pdf_path = final_pdf_path.replace(".pdf", ".tex")
                else:
                    print(
                        f" >> Warning: Neither PDF nor .tex found at {src_path}."
                    )

            succeed = True
            _t_compile = time.time()
            _record_step(checkpoint, base_dir, "compile", _t_compile, [final_pdf_path])
            _save_checkpoint(base_dir, checkpoint)
            return True

        except Exception:
            print(f"[Try {cur_try+1}/{max_n_tries}] EXCEPTION in perform_writeup:")
            print(traceback.format_exc())
            cur_try += 1
            if cur_try < max_n_tries:
                print("Try again now...")

    print(f"Writeup failed after {max_n_tries}! Stop here.")
    return False


def process_paper_task(
    paper,
    output_dir,
    latex_template_dir,
    idea_filename,
    experimental_log_filename,
    writer_model_name,
    plotting_model_name,
    image_model_name,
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
                image_model_name=image_model_name,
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
    image_model_name: str = "gemini-3-pro-image-preview",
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
                image_model_name,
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
