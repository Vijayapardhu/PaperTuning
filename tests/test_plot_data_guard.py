"""Image-generation guard tests: data-checker false positives + critic parsing.

Covers the failure modes seen in paper_output_ai_virtual_specs/run.log:
- comma-formatted decimals ('1,048.6') tokenizing to a phantom 48.6,
- absolute tolerance rejecting 65.536 when 65.5 is required,
- version numbers living in string labels counting as missing data,
- critic 'No changes needed' variants (missing period) looping forever.

Run:  python -m pytest tests/test_plot_data_guard.py -q
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.paper_banana_utils as pb
from methods.pipeline_watcher import expected_values_in_order


def test_comma_decimal_is_not_a_phantom_value():
    desc = "Gemini value 1048.6, label '1,048.6'; ChatGPT 1.05M"
    ctx = "context 1048.6 thousand tokens; ChatGPT 1.05"
    expected = pb._expected_decimal_values(desc, ctx)
    assert 1048.6 in expected, expected
    assert 48.6 not in expected, expected


def test_relative_tolerance_accepts_precise_literals():
    desc = ctx = "values 1048.6 and 65.5"
    code = "vals = [1048.576, 65.536]\n"
    assert pb._missing_data_values(desc, code, ctx) == []


def test_relative_tolerance_still_flags_wrong_values():
    desc = ctx = "output 65.5"
    code = "vals = [63.0]\n"
    assert pb._missing_data_values(desc, code, ctx) == [65.5]


def test_string_label_values_count_as_present():
    desc = ctx = "Gemini 3.1 Pro and GPT-5.6 Sol"
    code = "ax.set_title('Gemini 3.1 Pro vs GPT-5.6 Sol')\n"
    assert pb._missing_data_values(desc, code, ctx) == []


def test_watcher_values_are_comma_aware():
    assert expected_values_in_order("a 1,048.6 b 65.5 c 1,048.6") == [1048.6, 65.5]


def test_critic_no_changes_variants_normalize(monkeypatch):
    def fake_call(**kwargs):
        return {
            "parsed_response": (
                '{"critic_suggestions": "No changes needed", '
                '"revised_description": "No changes needed"}'
            )
        }

    monkeypatch.setattr(pb, "call_llm_with_contents", fake_call)
    revised, suggestions = pb.critique_and_revise_figure(
        task_name="plot",
        raw_content="",
        description="",
        figure_desc="ORIGINAL DESC",
        base64_image="",
        round_idx=0,
        model_name="test-model",
    )
    assert suggestions == "No changes needed."
    assert revised == "ORIGINAL DESC"
