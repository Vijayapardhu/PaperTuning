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

import argparse
import sys
import os
import shutil
import json
from datetime import datetime

from methods import checkpoint as ckpt


# Ensure UTF-8 stdout/stderr on Windows (cp1252 default breaks emoji prints).
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


class _Tee:
    """Write to multiple streams at once (console + run.log), flushing each."""

    def __init__(self, *streams):
        self._streams = streams

    def write(self, data):
        for stream in self._streams:
            try:
                stream.write(data)
                stream.flush()
            except Exception:
                pass
        return len(data)

    def flush(self):
        for stream in self._streams:
            try:
                stream.flush()
            except Exception:
                pass

    def __getattr__(self, name):
        return getattr(self._streams[0], name)


def _write_start_checkpoint(base_dir: str) -> None:
    """Create checkpoint.json at run start so liveness is measurable immediately.

    Uses the same compact shape as methods.checkpoint. An existing checkpoint is
    left alone so resume keeps its start time and completed steps.
    """
    if os.path.exists(ckpt.checkpoint_path(base_dir)):
        return
    ckpt.save_checkpoint(base_dir, {
        "sid": os.path.basename(os.path.abspath(base_dir)),
        "s": datetime.now().timestamp(),
        "steps": {},
        "last": "started",
    })


def _completed_steps(base_dir: str):
    """Sorted names of steps already recorded ok in the run's checkpoint."""
    return sorted(ckpt.completed_steps(ckpt.load_checkpoint(base_dir)))


def main():
    parser = argparse.ArgumentParser(
        description="CLI for generating a single paper from the Paper Orchestra pipeline."
    )

    parser.add_argument(
        "--raw_materials_dir",
        required=True,
        help="Directory containing the raw materials (e.g. idea and experimental log).",
    )
    parser.add_argument(
        "--resume-session",
        default=None,
        help="Session ID (output directory name) to resume. Skips already-completed steps. "
             "Defaults to --output_dir if not set.",
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        help="Directory to output the generated paper. If not specified, an automatic folder is created.",
    )
    parser.add_argument(
        "--latex_template_dir",
        required=True,
        help="Directory containing the LaTeX template (e.g. cvpr2025/iclr2025).",
    )
    parser.add_argument(
        "--idea_filename",
        default="idea_sparse.md",
        help="Filename of the idea document within raw_materials. Default: idea_sparse.md",
    )
    parser.add_argument(
        "--experimental_log_filename",
        default="experimental_log.md",
        help="Filename of the experimental log within raw_materials. Default: experimental_log.md",
    )
    parser.add_argument(
        "--writer_model_name",
        default="nvidia/nemotron-3-ultra-550b-a55b",
        help="LLM for writer and literature agents.",
    )
    parser.add_argument(
        "--reflection_model_name",
        default="nvidia/nemotron-3-ultra-550b-a55b",
        help="LLM for reflection agents.",
    )
    parser.add_argument(
        "--research_cutoff",
        default=None,
        help="Year-Month cutoff date for literature review (e.g., 2024-11). If not provided, defaults to current Year-Month.",
    )
    parser.add_argument(
        "--use_plotting",
        type=lambda x: (str(x).lower() in ["true", "1", "yes"]),
        default=False,
        help="Enable plotting agent workflow to generate figures from code.",
    )
    parser.add_argument(
        "--plotting_model_name",
        default="nvidia/nemotron-3-ultra-550b-a55b",
        help="LLM for the plotting agent.",
    )
    parser.add_argument(
        "--image_model_name",
        default=None,
        help="Deprecated and ignored: plotting is code-based (the provider "
        "text model writes matplotlib code that is executed locally); no "
        "AI image model is used. Kept only for backward compatibility "
        "with older launch commands.",
    )
    parser.add_argument(
        "--plotting_max_critic_rounds",
        type=int,
        default=3,
        help="Maximum rounds of self-correction in the plotting agent.",
    )
    parser.add_argument(
        "--plagiarism_threshold",
        type=float,
        default=0.25,
        help="Plagiarism similarity threshold (0.05 to 0.6). Default 0.25.",
    )
    parser.add_argument(
        "--fact_check_threshold",
        type=float,
        default=0.5,
        help="Fact-check confidence threshold (0.05 to 0.95). Default 0.5.",
    )
    parser.add_argument(
        "--paper-title",
        type=str,
        default=None,
        help="Title of the paper, used when fact-checking citations.",
    )
    parser.add_argument(
        "--target_pages",
        type=int,
        default=None,
        help="Total paper length in pages INCLUDING references (1-30). "
        "Default: template guidelines govern.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        default=False,
        help="Tee all console output to <output_dir>/run.log as well, so run "
        "progress can be tracked live in the output folder (appended on resume).",
    )
    parser.add_argument(
        "--watchdog",
        action="store_true",
        default=False,
        help="Enable the AI pipeline watcher: supervises run.log (with "
        "--verbose), records incidents to <output_dir>/watcher_incidents.jsonl, "
        "writes deterministic fallback charts for plot-data failures to "
        "<output_dir>/watcher_repairs/, and repairs missing-data plot code "
        "in-process. Auto-enabled with --verbose unless --no-watchdog is given.",
    )
    parser.add_argument(
        "--no-watchdog",
        action="store_true",
        default=False,
        help="Disable the AI pipeline watcher even when --verbose is used.",
    )
    parser.add_argument(
        "--no-exploration-cache",
        action="store_true",
        default=False,
        help="Disable the literature exploration JSON cache (default on): "
        "Phase 1 discovery/enrichment progress is saved to "
        "<output_dir>/literature_agent_output/exploration_cache.json so a "
        "crashed run resumes instead of re-exploring; the cache is deleted "
        "automatically after a successful run. Equivalent to "
        "PAPER_EXPLORATION_CACHE=0.",
    )

    parser.add_argument(
        "--recheck-gates",
        action="store_true",
        default=False,
        help="Skip the writer and only re-run the quality gates on existing output.",
    )

    args = parser.parse_args()

    if args.research_cutoff is None:
        args.research_cutoff = datetime.now().strftime("%Y-%m")

    if not os.path.exists(args.raw_materials_dir):
        print(
            f"Error: Raw materials directory '{args.raw_materials_dir}' does not exist."
        )
        sys.exit(1)

    if args.output_dir:
        base_dir = args.output_dir
    elif args.resume_session:
        base_dir = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "demo_logs", args.resume_session
        )
    else:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_dir = f"./paper_output_{timestamp}"

    os.makedirs(base_dir, exist_ok=True)

    # Verbose mode: mirror all output into <output_dir>/run.log (live, line
    # flushed; appended across resume attempts) so the run can be tracked
    # from the output folder itself, not only from the launching terminal.
    if args.verbose:
        _log_path = os.path.join(base_dir, "run.log")
        _log_file = open(_log_path, "a", encoding="utf-8", buffering=1)
        sys.stdout = _Tee(sys.__stdout__, _log_file)
        sys.stderr = _Tee(sys.__stderr__, _log_file)
        print(f"[VERBOSE] Logging run output to {_log_path}")

    # AI pipeline watcher (auto-on with --verbose): tails run.log, records
    # incidents to watcher_incidents.jsonl, writes deterministic fallback
    # charts for plot-data failures, and gives the plotting code a watcher
    # that repairs missing-data figures in-process. Daemon thread: the
    # process exit ends it; incidents are flushed per record.
    if args.watchdog or (args.verbose and not args.no_watchdog):
        try:
            from methods.pipeline_watcher import (
                LogTailWatcher,
                PipelineWatcher,
                set_default_watcher,
            )

            _watcher = PipelineWatcher(base_dir=base_dir)
            set_default_watcher(_watcher)
            os.environ["PAPER_WATCHER_BASE_DIR"] = base_dir
            _tailer = LogTailWatcher(os.path.join(base_dir, "run.log"), _watcher)
            _tailer.start()
            print(
                "[WATCHER] AI pipeline watcher active "
                f"(incidents -> {base_dir}/watcher_incidents.jsonl, "
                f"repairs -> {base_dir}/watcher_repairs/)"
            )
        except Exception as _watcher_error:
            print(f"[WATCHER] failed to start ({_watcher_error}); continuing without watchdog")

    # A fresh checkpoint marks the run as alive and lets the worker's stall
    # detector measure "time since last progress" from the very first second.
    # On resume, the existing checkpoint is left alone (start time + steps kept).
    _write_start_checkpoint(base_dir)

    target_raw_materials = os.path.join(base_dir, "raw_materials")
    # Resume = --resume-session was passed, or the checkpoint already has
    # completed steps. On resume the previous attempt already copied the raw
    # materials into the output dir; keep them so the steps being continued find
    # their inputs. Copy whenever they are missing (a first attempt, or a resume
    # of a run whose input copy was cleared).
    is_resume = bool(args.resume_session) or bool(_completed_steps(base_dir))
    if os.path.abspath(target_raw_materials) != os.path.abspath(args.raw_materials_dir):
        if not is_resume or not os.path.exists(target_raw_materials):
            if os.path.exists(target_raw_materials):
                shutil.rmtree(target_raw_materials)
            shutil.copytree(args.raw_materials_dir, target_raw_materials)

    if not args.use_plotting:
        has_figures = False
        figures_dir = os.path.join(args.raw_materials_dir, "figures")
        if os.path.exists(figures_dir):
            for f in os.listdir(figures_dir):
                if f.lower().endswith((".pdf", ".png", ".jpg", ".jpeg")):
                    has_figures = True
                    break

        if not has_figures:
            print("\n" + "=" * 80)
            print(
                f"⚠️ WARNING: No figures (.pdf, .png, .jpg) detected in the {figures_dir} directory."
            )
            print(
                "Since you are running WITHOUT plotting, we are using the provided materials directly."
            )
            print(
                f"Please make sure you provide all necessary figures inside {figures_dir}."
            )
            print("If figures are missing, compilation may fail.")
            print(
                f"If you don't have figures, you can use the plotting agent to generate them by running with --use_plotting."
            )
            print("=" * 80 + "\n")

    mode = "WITH PLOTTING" if args.use_plotting else "WITHOUT PLOTTING"
    print(f"🚀 Starting Paper Generation ({mode}) in {base_dir}")

    if args.paper_title:
        os.environ["PAPER_PAPER_TITLE"] = args.paper_title

    # --- Gates-only re-check: skip the writer, re-run all quality gates on
    # the existing output (used for needs_review runs). -----------------------
    if args.recheck_gates:
        from methods.gates import run_quality_gates
        from methods.pipeline import _gate_inputs

        tex_path = os.path.join(base_dir, "final_paper.tex")
        if not os.path.isfile(tex_path):
            print("Re-check failed: no final_paper.tex found in output dir.", file=sys.stderr)
            sys.exit(1)
        tex = open(tex_path, encoding="utf-8").read()

        sources, idea, log = _gate_inputs(base_dir, args.idea_filename, args.experimental_log_filename)
        summary = run_quality_gates(
            base_dir=base_dir,
            tex=tex,
            sources=sources,
            user_idea=idea,
            user_log=log,
            model_name=args.writer_model_name,
            job_id=os.environ.get("PAPER_JOB_ID"),
            attempt=int(os.environ["PAPER_ATTEMPT"]) if os.environ.get("PAPER_ATTEMPT") else None,
            plagiarism_threshold=args.plagiarism_threshold,
            fact_check_threshold=args.fact_check_threshold,
            compile_log_path=os.path.join(base_dir, "logs", "pipeline.log")
            if os.path.isdir(os.path.join(base_dir, "logs"))
            else None,
        )
        print(f">> Re-check gate results: {json.dumps(summary.get('gates', {}))}")
        if summary["ok"]:
            print(">> Re-check passed: all quality gates pass.")
            sys.exit(0)
        else:
            failed = [n for n, p in summary["gates"].items() if not p]
            print(f">> Re-check failed: {', '.join(failed)}", file=sys.stderr)
            sys.exit(3)

    if args.no_exploration_cache:
        os.environ["PAPER_EXPLORATION_CACHE"] = "0"

    if getattr(args, "image_model_name", None):
        print(
            ">> --image_model_name is deprecated and ignored: plotting is "
            "code-based via the provider text model (no AI image model)."
        )

    from methods.pipeline import generate_paper

    result = generate_paper(
        base_dir=base_dir,
        latex_template_dir=args.latex_template_dir,
        idea_filename=args.idea_filename,
        experimental_log_filename=args.experimental_log_filename,
        writer_model_name=args.writer_model_name,
        reflection_model_name=args.reflection_model_name,
        research_cutoff=args.research_cutoff,
        use_plotting=args.use_plotting,
        plotting_model_name=args.plotting_model_name,
        plotting_max_critic_rounds=args.plotting_max_critic_rounds,
        plagiarism_threshold=args.plagiarism_threshold,
        fact_check_threshold=args.fact_check_threshold,
        provider=os.environ.get("PAPER_LLM_PROVIDER"),
        paper_title=os.environ.get("PAPER_PAPER_TITLE"),
        target_pages=args.target_pages,
    )

    gates = result.get("gates") or {}
    if not gates:
        print(
            "Pipeline failed: the writer did not complete; no quality gates ran.",
            file=sys.stderr,
        )
        sys.exit(2)

    print(f">> Gate results: {json.dumps(gates.get('gates', {}))}")
    if not result.get("ok"):
        failed = [name for name, passed in (gates.get("gates") or {}).items() if not passed]
        print(
            f"Pipeline failed quality gates: {', '.join(failed) or 'unknown'}",
            file=sys.stderr,
        )
        sys.exit(3)

    # Pipeline completed successfully: the literature exploration cache has
    # served its purpose and is removed (it is only kept across crashes).
    # pipeline.generate_paper already deletes it on success; this is a
    # safety net for other exit paths.
    from methods.agents.literature_review_agent import delete_exploration_cache

    delete_exploration_cache(
        os.path.join(base_dir, "literature_agent_output")
    )


if __name__ == "__main__":
    main()
