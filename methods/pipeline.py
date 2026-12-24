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

"""Single entry point for producing a paper.

The two writer modules remain step implementations (with / without plotting),
but they no longer own the quality gates. Every run goes through
``generate_paper``, which writes the paper and then runs the gate stage for
all runs, so no writer option can bypass a gate.
"""

from __future__ import annotations

import glob
import json
import os
import os.path as osp

from methods.artifacts import compile_log_path, final_tex_path
from methods.gates import run_quality_gates


def _compile_log(base_dir: str) -> str | None:
    return compile_log_path(base_dir)


def _gate_inputs(base_dir: str, idea_filename: str, experimental_log_filename: str):
    """Literature abstracts + the user's idea/log, as the fact check expects."""
    sources: list[tuple[str, str]] = []
    citation_map_path = osp.join(base_dir, "literature_agent_output", "citation_map.json")
    if osp.exists(citation_map_path):
        with open(citation_map_path, encoding="utf-8") as f:
            citation_map = json.load(f)
        for key, entry in citation_map.items():
            abstract = (entry.get("abstract") or "").strip()
            if abstract:
                sources.append((key, f"Title: {entry.get('title', key)}\nAbstract: {abstract}"))

    materials = osp.join(base_dir, "raw_materials")
    idea_path = osp.join(materials, idea_filename)
    log_path = osp.join(materials, experimental_log_filename)
    idea = open(idea_path, encoding="utf-8").read() if osp.exists(idea_path) else ""
    log = open(log_path, encoding="utf-8").read() if osp.exists(log_path) else ""
    return sources, idea, log


def generate_paper(
    *,
    base_dir: str,
    latex_template_dir: str,
    idea_filename: str = "idea_sparse.md",
    experimental_log_filename: str = "experimental_log.md",
    writer_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    reflection_model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    research_cutoff: str = "2024-11",
    use_plotting: bool = False,
    plotting_model_name: str | None = None,
    plotting_max_critic_rounds: int = 3,
    plagiarism_threshold: float = 0.25,
    fact_check_threshold: float = 0.5,
    provider: str | None = None,
    paper_title: str | None = None,
    target_pages: int | None = None,
) -> dict:
    """Write the paper, then run the gates. `ok` is true only if both pass.

    ``target_pages`` is the requested total length INCLUDING references;
    None means the template guidelines alone govern length.
    """
    if use_plotting:
        from methods.paper_writer_with_plotting import write_single_paper as writer

        write_ok = writer(
            base_dir=base_dir,
            latex_template_dir=latex_template_dir,
            idea_filename=idea_filename,
            experimental_log_filename=experimental_log_filename,
            writer_model_name=writer_model_name,
            reflection_model_name=reflection_model_name,
            plotting_model_name=plotting_model_name or writer_model_name,
            research_cutoff=research_cutoff,
            plotting_max_critic_rounds=plotting_max_critic_rounds,
            plagiarism_threshold=plagiarism_threshold,
            fact_check_threshold=fact_check_threshold,
            provider=provider,
            target_pages=target_pages,
        )
    else:
        from methods.paper_writer import write_single_paper as writer

        write_ok = writer(
            base_dir=base_dir,
            latex_template_dir=latex_template_dir,
            idea_filename=idea_filename,
            experimental_log_filename=experimental_log_filename,
            writer_model_name=writer_model_name,
            reflection_model_name=reflection_model_name,
            research_cutoff=research_cutoff,
            provider=provider,
            target_pages=target_pages,
        )

    if not write_ok:
        return {"ok": False, "write_ok": False, "gates": None,
                "diagrams": [], "reason": "writer_failed"}

    tex = open(final_tex_path(base_dir), encoding="utf-8").read()
    sources, idea, log = _gate_inputs(base_dir, idea_filename, experimental_log_filename)
    summary = run_quality_gates(
        base_dir=base_dir,
        tex=tex,
        sources=sources,
        user_idea=idea,
        user_log=log,
        model_name=writer_model_name,
        job_id=os.environ.get("PAPER_JOB_ID"),
        attempt=int(os.environ["PAPER_ATTEMPT"]) if os.environ.get("PAPER_ATTEMPT") else None,
        plagiarism_threshold=plagiarism_threshold,
        fact_check_threshold=fact_check_threshold,
        compile_log_path=_compile_log(base_dir),
        paper_title=paper_title,
    )
    # Documentation diagrams (best-effort; never fail the run).
    diagrams = []
    try:
        from methods.diagram_generation import generate_pipeline_diagrams

        diagrams = generate_pipeline_diagrams(base_dir)
        print(f">> Generated {len(diagrams)} pipeline diagrams in "
              f"{osp.join(base_dir, 'diagrams')}")
    except Exception as e:
        print(f">> Diagram generation skipped: {e}")

    if summary["ok"]:
        from methods.agents.literature_review_agent import delete_exploration_cache

        delete_exploration_cache(osp.join(base_dir, "literature_agent_output"))

    return {"ok": bool(summary["ok"]), "write_ok": True, "gates": summary,
            "diagrams": diagrams}