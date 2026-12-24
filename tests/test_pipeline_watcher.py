"""Tests for the AI pipeline watcher (methods/pipeline_watcher.py) and its
integration into plot generation (utils/paper_banana_utils.py)."""

import base64
import json
import os
import time

import pytest

from methods.pipeline_watcher import (
    LogTailWatcher,
    PipelineWatcher,
    expected_values_in_order,
    set_default_watcher,
)

USER_LINE = (
    "Plot code missing data values [0.02, 3.02061, 3.02119, 4.1, 4.2, 4.3, "
    "5.1, 5.2, 5.3, 6.1, 6.2, 6.3, 9.18, 16.32, 48.6, 65.28, 66.81, 100.98, "
    "130.56, 1080.1, 1081.5]; requesting repair..."
)


def test_observe_user_missing_data_line(tmp_path):
    watcher = PipelineWatcher(base_dir=str(tmp_path))
    incident = watcher.observe_log_line(USER_LINE)
    assert incident is not None
    assert incident.category == "plot_missing_data"
    assert len(incident.context["missing_values"]) == 21
    assert incident.action == "deterministic_fallback_written"
    repairs = list((tmp_path / "watcher_repairs").glob("*.png"))
    assert len(repairs) == 1 and repairs[0].stat().st_size > 0
    # Incident persisted as JSONL in the output folder.
    lines = (tmp_path / "watcher_incidents.jsonl").read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[-1])
    assert rec["category"] == "plot_missing_data"
    assert rec["result"] == incident.result


def test_observe_ignores_own_watcher_lines(tmp_path):
    watcher = PipelineWatcher(base_dir=str(tmp_path))
    assert watcher.observe_log_line("[WATCHER][warning] plot_missing_data action=x") is None


def test_observe_rate_limit_and_backend_lines(tmp_path):
    watcher = PipelineWatcher(base_dir=str(tmp_path))
    inc = watcher.observe_log_line("      ⚠️ arXiv HTTP 429; backing off 10s (attempt 2/4)")
    assert inc.category == "arxiv_rate_limited" and inc.action == "backoff_engaged"
    inc = watcher.observe_log_line("      ⚠️ arXiv disabled for 300s after 3 consecutive failures")
    assert inc.category == "arxiv_disabled"


def test_fallback_jpeg_base64_is_valid_jpeg():
    watcher = PipelineWatcher()
    b64 = watcher.fallback_image_base64("plot values 1.25, 2.5 and 3.75", figure_id="plot")
    assert b64
    raw = base64.b64decode(b64)
    assert raw[:2] == b"\xff\xd8"  # JPEG magic
    assert expected_values_in_order("a 1.25 b 2.5 a 1.25 c 3.75") == [1.25, 2.5, 3.75]


def test_generate_figure_visuals_uses_watcher_fallback(tmp_path, monkeypatch):
    import utils.paper_banana_utils as pb

    watcher = PipelineWatcher(base_dir=str(tmp_path))
    set_default_watcher(watcher)
    monkeypatch.setenv("PAPER_WATCHER_BASE_DIR", str(tmp_path))
    bad_code = "import matplotlib.pyplot as plt\nplt.bar([1], [undefined_value])\n"
    monkeypatch.setattr(pb, "_ask_llm_for_code", lambda *a, **k: bad_code)
    try:
        img = pb.generate_figure_visuals(
            task_name="plot",
            figure_description="Bar chart of measured values 1.25, 2.5, 3.75 and 4.125 units.",
            data_context="measured values: 1.25, 2.5, 3.75, 4.125 units",
        )
    finally:
        set_default_watcher(None)
    assert img, "watcher deterministic fallback should return an image"
    assert base64.b64decode(img)[:2] == b"\xff\xd8"
    categories = [i.category for i in watcher.incidents]
    assert "plot_fallback_rendered" in categories


def test_generate_figure_visuals_prefers_executed_image_over_fallback(tmp_path, monkeypatch):
    import utils.paper_banana_utils as pb

    watcher = PipelineWatcher(base_dir=str(tmp_path))
    set_default_watcher(watcher)
    monkeypatch.setenv("PAPER_WATCHER_BASE_DIR", str(tmp_path))
    wrong_code = "import matplotlib.pyplot as plt\nplt.bar([1], [999.999])\nplt.savefig('x.jpg')\n"
    monkeypatch.setattr(pb, "_ask_llm_for_code", lambda *a, **k: wrong_code)
    try:
        img = pb.generate_figure_visuals(
            task_name="plot",
            figure_description="Bar chart of measured values 1.25, 2.5, 3.75 and 4.125 units.",
            data_context="measured values: 1.25, 2.5, 3.75, 4.125 units",
        )
    finally:
        set_default_watcher(None)
    assert img, "executed code image should be returned"
    assert base64.b64decode(img)[:2] == b"\xff\xd8"
    categories = [i.category for i in watcher.incidents]
    assert "plot_fallback_rendered" not in categories


def test_log_tailer_picks_up_new_lines(tmp_path):
    log_path = tmp_path / "run.log"
    log_path.write_text("previous line\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    watcher = PipelineWatcher(base_dir=str(out_dir))
    tailer = LogTailWatcher(str(log_path), watcher, poll_interval=0.1)
    tailer.start()
    try:
        time.sleep(0.5)  # let the tailer open + seek to end
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(USER_LINE + "\n")
        deadline = time.time() + 10
        while time.time() < deadline and watcher.counters.get("plot_missing_data", 0) < 1:
            time.sleep(0.1)
        assert watcher.counters.get("plot_missing_data") == 1
        assert list((out_dir / "watcher_repairs").glob("*.png"))
    finally:
        tailer.stop()
