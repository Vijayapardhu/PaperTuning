"""Pipeline-friendliness tests: every planned figure ends with an image.

generate_figure_visuals never returns None (executed code -> deterministic
fallback chart/diagram -> title placeholder), process_single_figure always
returns a base64 image + caption, and PlottingAgent.run backfills any plan
figure that still lacks an image before writing results.

Run:  python -m pytest tests/test_plotting_guarantee.py -q
"""

import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import methods.agents.plotting_agent as plotting_agent_module
import utils.paper_banana_utils as pb
from methods.pipeline_watcher import PipelineWatcher, set_default_watcher


def _is_jpeg(b64):
    return bool(b64) and base64.b64decode(b64)[:2] == b"\xff\xd8"


def test_plot_generation_never_none_on_exec_failure(monkeypatch, tmp_path):
    watcher = PipelineWatcher(base_dir=str(tmp_path))
    set_default_watcher(watcher)
    monkeypatch.setenv("PAPER_WATCHER_BASE_DIR", str(tmp_path))
    monkeypatch.setattr(
        pb, "_ask_llm_for_code", lambda *a, **k: "raise RuntimeError('boom')\n"
    )
    try:
        img = pb.generate_figure_visuals(
            task_name="plot",
            figure_description="Bar chart of values 1.25 and 2.5",
            data_context="values 1.25 and 2.5",
            model_name="test-model",
        )
    finally:
        set_default_watcher(None)
    assert _is_jpeg(img), "plot generation must always return an image"


def test_diagram_generation_never_none(monkeypatch):
    monkeypatch.setattr(
        pb, "_ask_llm_for_code", lambda *a, **k: "this is not python !!!\n"
    )
    img = pb.generate_figure_visuals(
        task_name="diagram",
        figure_description="Pipeline diagram with Input Process Output boxes",
        data_context="",
        model_name="test-model",
    )
    assert _is_jpeg(img), "diagram generation must always return an image"


def test_process_single_figure_fallbacks(monkeypatch, tmp_path):
    monkeypatch.setattr(
        plotting_agent_module, "retrieve_few_shot_examples", lambda *a, **k: []
    )
    monkeypatch.setattr(
        plotting_agent_module,
        "predict_figure_content",
        lambda *a, **k: "desc values 1.25",
    )
    monkeypatch.setattr(
        plotting_agent_module,
        "style_figure_content",
        lambda *a, **k: "desc values 1.25",
    )
    monkeypatch.setattr(
        plotting_agent_module, "generate_figure_visuals", lambda *a, **k: None
    )
    monkeypatch.setattr(
        plotting_agent_module,
        "critique_and_revise_figure",
        lambda *a, **k: ("desc values 1.25", "No changes needed."),
    )

    def boom_caption(*a, **k):
        raise RuntimeError("caption service down")

    monkeypatch.setattr(
        plotting_agent_module, "generate_figure_caption", boom_caption
    )
    res = plotting_agent_module.process_single_figure(
        {
            "figure_id": "fig_x",
            "title": "Fallback Title",
            "plot_type": "plot",
            "objective": "values 1.25",
            "data_source": "",
            "aspect_ratio": "16:9",
        },
        str(tmp_path),
        "test-model",
        1,
    )
    assert _is_jpeg(res["base64_img"])
    assert res["caption"] == "Fallback Title"


def test_run_guarantees_image_for_every_plan(monkeypatch, tmp_path):
    outline = {
        "plotting_plan": [
            {
                "figure_id": "fig_a",
                "title": "Chart A",
                "plot_type": "plot",
                "objective": "values 1.5",
            },
            {
                "figure_id": "fig_b",
                "title": "Diagram B",
                "plot_type": "diagram",
                "objective": "boxes",
            },
        ]
    }
    outline_path = tmp_path / "outline.json"
    outline_path.write_text(json.dumps(outline), encoding="utf-8")

    def fake_process(fig_plan, *a, **k):
        if fig_plan["figure_id"] == "fig_b":
            raise RuntimeError("worker exploded")
        return {"figure_id": fig_plan["figure_id"], "title": fig_plan["title"]}

    monkeypatch.setattr(plotting_agent_module, "process_single_figure", fake_process)
    out_path = str(tmp_path / "plotting_results.json")
    agent = plotting_agent_module.PlottingAgent(model_name="test-model")
    agent.run(str(outline_path), str(tmp_path), out_path)

    results = json.loads(open(out_path, encoding="utf-8").read())
    assert {r["figure_id"] for r in results} == {"fig_a", "fig_b"}
    for r in results:
        assert r.get("image_path"), f"{r['figure_id']} missing image_path"
        img_file = tmp_path / r["image_path"]
        assert _is_jpeg(base64.b64encode(img_file.read_bytes()).decode("utf-8"))
