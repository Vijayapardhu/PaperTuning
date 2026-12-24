"""Final-year documentation diagrams for Paper Orchestra.

Every diagram is a declarative JSON spec rendered by the shared house-style
layout engine (utils/diagram_layout.py): canvas width from the IEEE
double-column geometry, height/rows/columns/font fitting from the measured
labels, vector SVG+PDF output plus a PNG preview in diagrams/. No Graphviz
or PlantUML/Java dependency is needed.

Outputs: <name>.svg + <name>.pdf in repo root + preview PNG in diagrams/
(or all in out_dir when called by the pipeline). Usage:
    python generate_final_year_diagrams.py
"""

import os
import os.path as osp

from utils.diagram_layout import save_spec
from utils.figure_style import DBL_W

ROOT = os.path.dirname(os.path.abspath(__file__))
PREVIEW_DIR = osp.join(ROOT, "diagrams")


def _emit(name: str, spec: dict, out_dir: str | None = None) -> str:
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        save_spec(spec, osp.join(out_dir, name), width=DBL_W,
                  formats=("svg", "pdf", "png"))
        print(f"Saved {osp.join(out_dir, name)}.svg (+ pdf, png)")
        return osp.join(out_dir, name + ".svg")
    save_spec(spec, osp.join(ROOT, name), width=DBL_W, formats=("svg", "pdf"),
              preview_dir=PREVIEW_DIR)
    print(f"Saved {osp.join(ROOT, name)}.svg (+ pdf, {PREVIEW_DIR})")
    return osp.join(ROOT, name + ".svg")


# ---------------------------------------------------------------------------
DFD_LEVEL0_SPEC = {
    "kind": "flow",
    "direction": "LR",
    "ranks": [["researcher", "semantic"], ["system"], ["llm", "latex"]],
    "nodes": [
        {"id": "researcher", "label": "Researcher", "shape": "ellipse",
         "role": "input"},
        {"id": "semantic", "label": "Semantic Scholar API", "shape": "ellipse",
         "role": "neutral"},
        {"id": "system", "label": "0.0\nPaper Orchestra\nSystem",
         "shape": "ellipse", "role": "process"},
        {"id": "llm", "label": "LLM Providers", "shape": "ellipse",
         "role": "neutral"},
        {"id": "latex", "label": "LaTeX Compiler", "shape": "ellipse",
         "role": "neutral"},
    ],
    "edges": [
        {"from": "researcher", "to": "system",
         "label": "idea + experimental log"},
        {"from": "system", "to": "researcher",
         "label": "final PDF + reports", "tone": "ok"},
        {"from": "system", "to": "semantic", "label": "citation queries"},
        {"from": "semantic", "to": "system", "label": "titles + abstracts",
         "tone": "ok"},
        {"from": "system", "to": "llm", "label": "prompts"},
        {"from": "llm", "to": "system", "label": "completions", "tone": "ok"},
        {"from": "system", "to": "latex", "label": "draft .tex"},
        {"from": "latex", "to": "system", "label": "compiled PDF + logs",
         "tone": "ok"},
    ],
}


def fig_dfd_level0(out_dir=None):
    return _emit("dfd_level0_diagram", DFD_LEVEL0_SPEC, out_dir)


# ---------------------------------------------------------------------------
DFD_LEVEL1_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "ACTORS & EXTERNAL",
            "items": [
                {"id": "researcher", "row": 0, "role": "input",
                 "label": "Researcher"},
                {"id": "external", "row": 1, "role": "neutral",
                 "label": "External systems\nLLM Providers: prompts / completions\nSemantic Scholar API: citations"},
            ],
        },
        {
            "heading": "PROCESSES",
            "items": [
                {"id": "p1", "row": 0, "role": "process",
                 "label": "1.0 Outline"},
                {"id": "p2", "row": 1, "role": "process",
                 "label": "2.0 Literature +\nPlotting"},
                {"id": "p3", "row": 2, "role": "process",
                 "label": "3.0 Section\nWriting"},
                {"id": "p4", "row": 3, "role": "process",
                 "label": "4.0 Content\nRefinement"},
                {"id": "p5", "row": 4, "role": "verify",
                 "label": "5.0 Quality\nGates"},
            ],
        },
        {
            "heading": "DATA STORES",
            "items": [
                {"id": "d1", "row": 0, "role": "neutral",
                 "label": "D1 Raw Materials"},
                {"id": "d2", "row": 1, "role": "neutral",
                 "label": "D2 Checkpoint"},
                {"id": "d3", "row": 2, "role": "neutral",
                 "label": "D3 Draft + Figures"},
                {"id": "d4", "row": 3, "role": "neutral",
                 "label": "D4 Gate Reports"},
            ],
        },
    ],
    "edges": [
        {"from": "researcher", "to": "p1", "label": "idea + log"},
        {"from": "p1", "to": "p2"},
        {"from": "p2", "to": "p3"},
        {"from": "p3", "to": "p4"},
        {"from": "p4", "to": "p5"},
        {"from": "p5", "to": "researcher", "tone": "ok",
         "label": "final PDF + reports"},
        {"from": "p1", "to": "d1"},
        {"from": "d1", "to": "p1"},
        {"from": "d1", "to": "p2"},
        {"from": "p2", "to": "d3"},
        {"from": "p1", "to": "d2", "tone": "accent"},
        {"from": "p3", "to": "d2", "tone": "accent"},
        {"from": "p3", "to": "d3"},
        {"from": "d3", "to": "p4"},
        {"from": "p5", "to": "d4", "tone": "ok"},
    ],
}


def fig_dfd_level1(out_dir=None):
    return _emit("dfd_level1_diagram", DFD_LEVEL1_SPEC, out_dir)


# ---------------------------------------------------------------------------
USE_CASE_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "ACTORS",
            "items": [
                {"id": "researcher", "row": 0, "role": "input",
                 "label": "Researcher"},
                {"id": "semantic", "row": 1, "role": "neutral",
                 "label": "Semantic Scholar API"},
                {"id": "llm", "row": 2, "role": "neutral",
                 "label": "LLM Provider"},
                {"id": "latex", "row": 3, "role": "neutral",
                 "label": "LaTeX Compiler"},
            ],
        },
        {
            "heading": "SYSTEM USE CASES",
            "items": [
                {"id": "uc_generate", "row": 0, "role": "process",
                 "label": "Generate Paper"},
                {"id": "uc_configure", "row": 1, "role": "neutral",
                 "label": "Configure Models &\nTemplates"},
                {"id": "uc_monitor", "row": 2, "role": "neutral",
                 "label": "Monitor Run Progress"},
                {"id": "uc_resume", "row": 3, "role": "neutral",
                 "label": "Resume from Checkpoint"},
            ],
        },
        {
            "heading": "SYSTEM USE CASES (CONT.)",
            "items": [
                {"id": "uc_view", "row": 0, "role": "neutral",
                 "label": "View Reports & Gates"},
                {"id": "uc_gates", "row": 1, "role": "verify",
                 "label": "Run Quality Gates"},
            ],
        },
    ],
    "edges": [
        {"from": "researcher", "to": "uc_generate"},
        {"from": "researcher", "to": "uc_configure"},
        {"from": "researcher", "to": "uc_monitor"},
        {"from": "researcher", "to": "uc_resume"},
        {"from": "researcher", "to": "uc_view"},
        {"from": "semantic", "to": "uc_generate"},
        {"from": "llm", "to": "uc_generate"},
        {"from": "latex", "to": "uc_generate"},
        {"from": "uc_generate", "to": "uc_gates", "label": "<<include>>",
         "style": "dashed", "tone": "accent"},
    ],
}


def fig_use_case(out_dir=None):
    return _emit("use_case_diagram", USE_CASE_SPEC, out_dir)


# ---------------------------------------------------------------------------
SEQUENCE_SPEC = {
    "kind": "sequence",
    "actors": [
        {"id": "researcher", "label": "Researcher", "role": "input"},
        {"id": "ui", "label": "Streamlit UI", "role": "neutral"},
        {"id": "orchestrator", "label": "Orchestrator", "role": "process"},
        {"id": "pipeline", "label": "Pipeline", "role": "process"},
        {"id": "plotting", "label": "PlottingAgent", "role": "process"},
        {"id": "llm", "label": "LLM Provider", "role": "neutral"},
        {"id": "gates", "label": "Quality Gates", "role": "verify"},
    ],
    "messages": [
        {"from": "researcher", "to": "ui", "label": "submit idea + log"},
        {"from": "ui", "to": "orchestrator", "label": "create job"},
        {"from": "orchestrator", "to": "pipeline", "label": "generate_paper()"},
        {"from": "pipeline", "to": "plotting",
         "label": "run(outline, materials)"},
        {"from": "plotting", "to": "llm", "label": "predict / style / code"},
        {"from": "llm", "to": "plotting", "label": "code + content",
         "style": "dashed"},
        {"from": "plotting", "to": "pipeline",
         "label": "figures + plotting_results.json", "style": "dashed"},
        {"from": "pipeline", "to": "gates", "label": "run_quality_gates()"},
        {"from": "gates", "to": "pipeline", "label": "gates_summary.json",
         "style": "dashed"},
        {"from": "pipeline", "to": "orchestrator",
         "label": "final_paper.pdf + reports", "style": "dashed"},
        {"from": "orchestrator", "to": "researcher", "label": "download paper",
         "style": "dashed"},
    ],
}


def fig_sequence(out_dir=None):
    return _emit("sequence_diagram", SEQUENCE_SPEC, out_dir)


# ---------------------------------------------------------------------------
CLASS_DIAGRAM_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "MODULES",
            "items": [
                {"id": "mod_pipeline", "row": 0, "role": "process",
                 "label": "<<module>> pipeline\n+ generate_paper(...)\nwriter -> gates -> diagrams"},
                {"id": "mod_gates", "row": 1, "role": "neutral",
                 "label": "<<module>> gates\n+ run_quality_gates(...)\n+ gate_plagiarism(...)\n+ gate_fact_check(...)"},
                {"id": "mod_checkpoint", "row": 2, "role": "neutral",
                 "label": "<<module>> checkpoint\n+ load_checkpoint(...)\n+ step_done(...)\n+ inputs_fingerprint(...)"},
            ],
        },
        {
            "heading": "AGENT & JOB CLASSES",
            "items": [
                {"id": "cls_plotting", "row": 0, "role": "input",
                 "label": "PlottingAgent\n- model_name: str\n- max_critic_rounds: int\n+ run(outline, materials): list"},
                {"id": "cls_worker_cfg", "row": 1, "role": "neutral",
                 "label": "WorkerConfig\n- worker_id: str\n- database_url: str\n- lease_seconds: float\n- heartbeat_seconds: float\n- poll_seconds: float"},
                {"id": "cls_prepared", "row": 2, "role": "neutral",
                 "label": "PreparedRun\n- run_id, user_id: str\n- provider, model: str\n- base_url, raw_dir: str\n- use_plotting: bool"},
            ],
        },
        {
            "heading": "STATE HELPERS",
            "items": [
                {"id": "cls_progress", "row": 0, "role": "neutral",
                 "label": "Progress\n- last: float (monotonic)\n+ touch()\n+ poll_files()"},
                {"id": "cls_lease", "row": 1, "role": "neutral",
                 "label": "LeaseKeeper\n- database_url, job_id: str\n- worker_id, interval\n+ start()  (daemon thread)"},
            ],
        },
    ],
    "edges": [
        {"from": "mod_pipeline", "to": "cls_plotting", "label": "calls"},
        {"from": "cls_lease", "to": "cls_progress",
         "label": "worker loop uses"},
    ],
}


def fig_class_diagram(out_dir=None):
    return _emit("class_diagram", CLASS_DIAGRAM_SPEC, out_dir)


# ---------------------------------------------------------------------------
ER_DIAGRAM_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "RUN",
            "items": [
                {"id": "run", "row": 0, "role": "process",
                 "label": "RUN\n- run_id [PK]\n- user_id\n- provider\n- model\n- status"},
            ],
        },
        {
            "heading": "RUN DATA",
            "items": [
                {"id": "checkpoint_step", "row": 0, "role": "neutral",
                 "label": "CHECKPOINT_STEP\n- run_id [PK, FK]\n- step [PK]\n- fingerprint\n- completed_at"},
                {"id": "citation", "row": 1, "role": "neutral",
                 "label": "CITATION\n- citation_key [PK]\n- run_id [FK]\n- title\n- abstract"},
                {"id": "gate_report", "row": 2, "role": "neutral",
                 "label": "GATE_REPORT\n- run_id [PK, FK]\n- gate [PK]\n- ok: bool\n- report_path"},
                {"id": "figure", "row": 3, "role": "neutral",
                 "label": "FIGURE\n- run_id [PK, FK]\n- figure_id [PK]\n- image_path\n- caption"},
            ],
        },
        {
            "heading": "OUTPUTS",
            "items": [
                {"id": "paper_output", "row": 0, "role": "input",
                 "label": "PAPER_OUTPUT\n- run_id [PK, FK]\n- tex_path\n- pdf_path\n- gates_ok: bool"},
            ],
        },
    ],
    "edges": [
        {"from": "run", "to": "checkpoint_step", "label": "1:N"},
        {"from": "run", "to": "citation", "label": "1:N"},
        {"from": "run", "to": "gate_report", "label": "1:N"},
        {"from": "run", "to": "figure", "label": "1:N"},
        {"from": "run", "to": "paper_output", "label": "1:1"},
    ],
}


def fig_er_diagram(out_dir=None):
    return _emit("er_diagram", ER_DIAGRAM_SPEC, out_dir)


def main():
    fig_dfd_level0()
    fig_dfd_level1()
    fig_use_case()
    fig_sequence()
    fig_class_diagram()
    fig_er_diagram()


if __name__ == "__main__":
    main()
