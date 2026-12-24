"""Plotting must not route through a Gemini image model (nano-banana).

Plotting is code-based: the provider text model writes matplotlib code that
is executed locally (utils.paper_banana_utils.generate_figure_visuals).
These tests pin the removal of the old ``image_model_name`` plumbing.
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from methods.agents.plotting_agent import PlottingAgent, process_single_figure
from methods.paper_writer_with_plotting import run_fingerprint, write_single_paper
from methods.pipeline import generate_paper
import utils.paper_banana_utils as pb


def _assert_no_image_model(fn, name):
    params = inspect.signature(fn).parameters
    assert "image_model_name" not in params, f"{name} still takes image_model_name"
    for p in params.values():
        assert p.default != "gemini-3-pro-image-preview", f"{name} defaults to nano-banana"


def test_generate_figure_visuals_has_no_image_model():
    _assert_no_image_model(pb.generate_figure_visuals, "generate_figure_visuals")


def test_plotting_agent_has_no_image_model():
    _assert_no_image_model(process_single_figure, "process_single_figure")
    _assert_no_image_model(PlottingAgent.__init__, "PlottingAgent.__init__")
    agent = PlottingAgent()
    assert not hasattr(agent, "image_model_name")


def test_writer_and_pipeline_have_no_image_model():
    _assert_no_image_model(write_single_paper, "write_single_paper")
    _assert_no_image_model(run_fingerprint, "run_fingerprint")
    _assert_no_image_model(generate_paper, "generate_paper")


if __name__ == "__main__":
    test_generate_figure_visuals_has_no_image_model()
    test_plotting_agent_has_no_image_model()
    test_writer_and_pipeline_have_no_image_model()
    print("PLOTTING ROUTING TESTS PASSED")
