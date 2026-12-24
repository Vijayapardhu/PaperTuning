"""Project documentation diagrams rendered by utils/diagram_layout.py.

Every diagram is a declarative JSON spec (columns / flow) in the house style;
the shared layout engine owns geometry so canvas height, wrapped labels,
corridors and font fitting follow from the content. Outputs: vector SVG+PDF
(preview PNG in diagrams/) when run standalone, or all three in ``out_dir``
when called by the pipeline.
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
        primary = save_spec(spec, osp.join(out_dir, name), width=DBL_W,
                            formats=("svg", "pdf", "png"))
        print(f"Saved {osp.join(out_dir, name)}.svg (+ pdf, png)")
        return osp.join(out_dir, name + ".svg")
    primary = save_spec(spec, osp.join(ROOT, name), width=DBL_W,
                        formats=("svg", "pdf"), preview_dir=PREVIEW_DIR)
    print(f"Saved {osp.join(ROOT, name)}.svg (+ pdf, {PREVIEW_DIR})")
    return osp.join(ROOT, name + ".svg")


# ---------------------------------------------------------------------------
PIPELINE_FLOW_SPEC = {
    "kind": "flow",
    "direction": "TB",
    "nodes": [
        {"id": "entry", "label": "generate_paper()\nmethods/pipeline.py",
         "role": "input"},
        {"id": "use_plotting", "label": "use_plotting?", "shape": "diamond",
         "role": "verify"},
        {"id": "with_plotting",
         "label": "paper_writer_with_plotting\n+ PlottingAgent",
         "role": "process"},
        {"id": "plain_writer", "label": "paper_writer\n(otherwise)",
         "role": "neutral"},
        {"id": "s1", "label": "1. Outline Generation", "role": "process"},
        {"id": "s2", "label": "2. Literature Review\n(citations)",
         "role": "process"},
        {"id": "s3", "label": "3. Plotting Agent\n(if plotting)",
         "role": "process"},
        {"id": "s4", "label": "4. Section Writing", "role": "process"},
        {"id": "s5", "label": "5. Plagiarism check\n+ auto-fix",
         "role": "verify"},
        {"id": "s6", "label": "6. Content Refinement", "role": "process"},
        {"id": "write_ok", "label": "write_ok?", "shape": "diamond",
         "role": "verify"},
        {"id": "fail", "label": "Return {ok: False}\nreason: writer_failed",
         "role": "external"},
        {"id": "gates", "label": "Quality Gates\n7 gates", "role": "verify"},
        {"id": "final", "label": "Final: final_paper.pdf\n+ gates_summary.json",
         "role": "process"},
    ],
    "edges": [
        {"from": "entry", "to": "use_plotting"},
        {"from": "use_plotting", "to": "with_plotting", "label": "yes"},
        {"from": "use_plotting", "to": "plain_writer", "label": "no"},
        {"from": "with_plotting", "to": "s1"},
        {"from": "plain_writer", "to": "s1"},
        {"from": "s1", "to": "s2"},
        {"from": "s1", "to": "s3", "label": "parallel"},
        {"from": "s2", "to": "s4"},
        {"from": "s3", "to": "s4"},
        {"from": "s4", "to": "s5"},
        {"from": "s5", "to": "s6"},
        {"from": "s6", "to": "write_ok"},
        {"from": "write_ok", "to": "fail", "label": "no", "tone": "warn"},
        {"from": "write_ok", "to": "gates", "label": "yes", "tone": "accent"},
        {"from": "gates", "to": "final", "tone": "ok"},
    ],
}


def fig_pipeline_flow(out_dir=None):
    return _emit("pipeline_flow_diagram", PIPELINE_FLOW_SPEC, out_dir)


# ---------------------------------------------------------------------------
PROVIDER_ROUTING_SPEC = {
    "kind": "flow",
    "direction": "TB",
    "ranks": [
        ["agent"], ["d1"], ["openai", "d2"], ["nvidia", "gemini", "note"],
    ],
    "nodes": [
        {"id": "agent", "label": "Agent call\n(model_name, contents)",
         "role": "input"},
        {"id": "d1", "label": "llm_base_url()\nset?", "shape": "diamond",
         "role": "verify"},
        {"id": "d2", "label": "nvidia/nemotron\nin name?", "shape": "diamond",
         "role": "verify"},
        {"id": "openai", "label": "OpenAI-compatible\nget_llm_client()\nprovider endpoint",
         "role": "process"},
        {"id": "nvidia", "label": "NVIDIA NIM\nget_nvidia_client()\ndrop_images=True",
         "role": "process"},
        {"id": "gemini", "label": "Gemini genai client\nVertex AI or GEMINI_API_KEY",
         "role": "process"},
        {"id": "note",
         "label": "Content handling per branch\nCompatible/NVIDIA: text as text, image_url for images\nPDF parts extracted (pypdf); NVIDIA path drops images",
         "role": "neutral"},
    ],
    "edges": [
        {"from": "agent", "to": "d1"},
        {"from": "d1", "to": "openai", "label": "yes"},
        {"from": "d1", "to": "d2", "label": "no"},
        {"from": "d2", "to": "nvidia", "label": "yes"},
        {"from": "d2", "to": "gemini", "label": "no"},
    ],
}


def fig_provider_routing(out_dir=None):
    return _emit("provider_routing_diagram", PROVIDER_ROUTING_SPEC, out_dir)


# ---------------------------------------------------------------------------
PLOTTING_AGENT_FLOW_SPEC = {
    "kind": "flow",
    "direction": "TB",
    "nodes": [
        {"id": "plan", "label": "plotting_plan +\nraw_materials/*.md",
         "role": "input"},
        {"id": "s1", "label": "1. Retrieve\nfew-shot examples",
         "role": "process"},
        {"id": "s2", "label": "2. Predict\nfigure content", "role": "process"},
        {"id": "s3", "label": "3. Style\nfigure description",
         "role": "process"},
        {"id": "s4", "label": "4. Generate visuals\nplot: code exec\ndiagram: spec engine",
         "role": "process"},
        {"id": "s5", "label": "5. Critique &\nrevise figure", "role": "verify"},
        {"id": "s6", "label": "6. Generate\ncaption", "role": "process"},
        {"id": "s7", "label": "7. Save figure\nfigures/<id>.jpg",
         "role": "process"},
        {"id": "s8", "label": "8. plotting_results.json\n+ figures/info.json",
         "role": "process"},
    ],
    "edges": [
        {"from": "plan", "to": "s1"},
        {"from": "s1", "to": "s2"},
        {"from": "s2", "to": "s3"},
        {"from": "s3", "to": "s4"},
        {"from": "s4", "to": "s5"},
        {"from": "s5", "to": "s4", "style": "dashed", "tone": "accent",
         "label": "revise + regenerate\n(max 3 rounds)"},
        {"from": "s5", "to": "s6", "label": "no changes\nneeded"},
        {"from": "s6", "to": "s7"},
        {"from": "s7", "to": "s8"},
    ],
}


def fig_plotting_agent_flow(out_dir=None):
    return _emit("plotting_agent_flow_diagram", PLOTTING_AGENT_FLOW_SPEC,
                 out_dir)


# ---------------------------------------------------------------------------
QUALITY_GATES_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "DETERMINISTIC GATES",
            "items": [
                {"id": "g_boilerplate", "row": 0, "role": "verify",
                 "label": "1. Boilerplate"},
                {"id": "g_references", "row": 1, "role": "verify",
                 "label": "2. References"},
                {"id": "g_pdf_audit", "row": 2, "role": "verify",
                 "label": "3. PDF Audit"},
            ],
        },
        {
            "heading": "SOURCE-VERIFICATION GATES",
            "items": [
                {"id": "g_plagiarism", "row": 0, "role": "verify",
                 "label": "4. Plagiarism\n(threshold 0.25)"},
                {"id": "g_num_cons", "row": 1, "role": "verify",
                 "label": "5. Number Consistency"},
                {"id": "g_num_prov", "row": 2, "role": "verify",
                 "label": "6. Number Provenance"},
                {"id": "g_fact_check", "row": 3, "role": "verify",
                 "label": "7. Fact Check\n(threshold 0.5)"},
            ],
        },
        {
            "heading": "VERDICT",
            "items": [
                {"id": "pass", "row": 0, "role": "process",
                 "label": "gates_summary.json\n{ok: true}\n+ hashed per-gate reports"},
                {"id": "fail", "row": 1, "role": "external",
                 "label": "ok: false\norchestrator re-runs\ndeterministic gates"},
            ],
        },
    ],
    "edges": [
        {"from": "g_pdf_audit", "to": "g_plagiarism", "label": "all pass"},
        {"from": "g_fact_check", "to": "pass", "label": "PASS", "tone": "ok"},
        {"from": "g_fact_check", "to": "fail", "label": "FAIL",
         "style": "dashed", "tone": "warn"},
    ],
}


def fig_quality_gates(out_dir=None):
    return _emit("quality_gates_diagram", QUALITY_GATES_SPEC, out_dir)


# ---------------------------------------------------------------------------
CHECKPOINT_RESUME_SPEC = {
    "kind": "flow",
    "direction": "TB",
    "ranks": [
        ["start"], ["load"], ["fp"], ["decide"], ["run"],
        ["record", "skip"], ["next"], ["final"],
    ],
    "nodes": [
        {"id": "start", "label": "Start run\n(base_dir)", "role": "input"},
        {"id": "load", "label": "Load\ncheckpoint.json", "role": "neutral"},
        {"id": "fp", "label": "Fingerprint inputs\n(content + models + provider)",
         "role": "process"},
        {"id": "decide", "label": "step done AND\nfingerprint match?",
         "shape": "diamond", "role": "verify"},
        {"id": "run", "label": "Run step\n(agent executes)", "role": "process"},
        {"id": "skip", "label": "Skip step\n(reuse saved outputs)",
         "role": "process"},
        {"id": "record", "label": "Record step\noutputs + time\n+ fingerprint",
         "role": "neutral"},
        {"id": "next", "label": "Next step\n(all steps done?)", "role": "process"},
        {"id": "final", "label": "Final paper\nfinal_paper.pdf",
         "role": "process"},
    ],
    "edges": [
        {"from": "start", "to": "load"},
        {"from": "load", "to": "fp"},
        {"from": "fp", "to": "decide"},
        {"from": "decide", "to": "run", "label": "no / changed",
         "tone": "warn"},
        {"from": "decide", "to": "skip", "label": "yes", "tone": "ok"},
        {"from": "run", "to": "record"},
        {"from": "record", "to": "next"},
        {"from": "skip", "to": "next", "tone": "ok"},
        {"from": "next", "to": "final", "label": "done", "tone": "ok"},
        {"from": "next", "to": "decide", "label": "next step",
         "style": "dashed", "tone": "accent"},
    ],
}


def fig_checkpoint_resume(out_dir=None):
    return _emit("checkpoint_resume_diagram", CHECKPOINT_RESUME_SPEC,
                 out_dir)


# ---------------------------------------------------------------------------
WEB_UI_ARCHITECTURE_SPEC = {
    "kind": "columns",
    "columns": [
        {
            "heading": "CLIENTS",
            "items": [
                {"id": "streamlit", "row": 0, "role": "input",
                 "label": "Streamlit UI\nfrontend/app.py"},
                {"id": "web", "row": 1, "role": "input",
                 "label": "Web app (Next.js)\nweb/ - jobs, runs"},
                {"id": "cli", "row": 2, "role": "neutral",
                 "label": "CLI\npaper_writing_cli.py"},
            ],
        },
        {
            "heading": "ORCHESTRATOR SERVICE",
            "items": [
                {"id": "api", "row": 0, "role": "process",
                 "label": "API\nmain.py"},
                {"id": "supervisor", "row": 1, "role": "process",
                 "label": "Supervisor\nphase1_supervisor.py"},
                {"id": "worker", "row": 2, "role": "process",
                 "label": "Worker\nworker.py - claim_job()"},
            ],
        },
        {
            "heading": "PIPELINE",
            "items": [
                {"id": "pipeline", "row": 0, "role": "process",
                 "label": "methods/pipeline.py\ngenerate_paper()"},
                {"id": "providers", "row": 1, "role": "neutral",
                 "label": "Agents and LLM providers\nNVIDIA / Tokenharbour / Gemini"},
            ],
        },
        {
            "heading": "RUN OUTPUTS",
            "items": [
                {"id": "runs", "row": 0, "role": "process",
                 "label": "runs/<job_id>/\noutputs + reports"},
                {"id": "ckpt", "row": 1, "role": "process",
                 "label": "checkpoint.json\nper-step fingerprints"},
                {"id": "finalout", "row": 2, "role": "process",
                 "label": "final_paper.pdf\n+ gates_summary.json"},
            ],
        },
    ],
    "edges": [
        {"from": "streamlit", "to": "api"},
        {"from": "web", "to": "api"},
        {"from": "api", "to": "supervisor"},
        {"from": "supervisor", "to": "worker"},
        {"from": "cli", "to": "pipeline"},
        {"from": "worker", "to": "pipeline"},
        {"from": "pipeline", "to": "runs", "tone": "ok"},
        {"from": "pipeline", "to": "ckpt", "tone": "ok"},
        {"from": "pipeline", "to": "finalout", "tone": "ok"},
    ],
}


def fig_web_ui_architecture(out_dir=None):
    return _emit("web_ui_architecture_diagram", WEB_UI_ARCHITECTURE_SPEC,
                 out_dir)


def main():
    fig_pipeline_flow()
    fig_provider_routing()
    fig_plotting_agent_flow()
    fig_quality_gates()
    fig_checkpoint_resume()
    fig_web_ui_architecture()


if __name__ == "__main__":
    main()
