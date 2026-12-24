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

from utils.common_utils import load_md_file
from utils.diagram_layout import (
    diagram_budget, estimate_words, figure_budget, trim_plotting_plan,
)
from utils.llm_backend_utils import call_llm_with_text_prompt
import json

from methods.prompts.outline_agent import outline_agent_system_prompt


class OutlineAgent:
    def __init__(
        self, model_name: str = "nvidia/nemotron-3-ultra-550b-a55b", cutoff_date: str = "2024-10"
    ):
        self.model_name = model_name
        self.cutoff_date = cutoff_date

    def run(
        self,
        idea_file: str,
        experimental_log_file: str,
        latex_template_file: str,
        conference_guidelines_file: str,
        output_filepath: str = None,
    ):
        idea_text = load_md_file(idea_file)
        exp_log_text = load_md_file(experimental_log_file)
        words = estimate_words(idea_text, exp_log_text)
        max_diagrams, max_figures = diagram_budget(words), figure_budget(words)
        system_prompt = outline_agent_system_prompt.format(
            cutoff_date=self.cutoff_date,
            diagram_budget=max_diagrams,
            figure_budget=max_figures,
        )
        user_prompt = "\n\n".join(
            [
                "'idea.md':\n" + idea_text,
                "'experimental_log.md':\n" + exp_log_text,
                "'template.tex':\n" + load_md_file(latex_template_file),
                load_md_file(conference_guidelines_file),
            ]
        )
        response_dict = call_llm_with_text_prompt(
            prompt=user_prompt,
            model_name=self.model_name,
            system_prompt=system_prompt,
        )
        json_result = response_dict["parsed_response"]
        if isinstance(json_result, dict) and isinstance(
            json_result.get("plotting_plan"), list
        ):
            before = json_result["plotting_plan"]
            kept = trim_plotting_plan(before, words)
            if len(kept) != len(before):
                print(
                    f"[OUTLINE] plotting_plan trimmed from {len(before)} to "
                    f"{len(kept)} figures for {words} words "
                    f"(diagram budget {max_diagrams}, total budget "
                    f"{max_figures})"
                )
            json_result["plotting_plan"] = kept
            json_result["figure_budget"] = {
                "words": words,
                "max_diagrams": max_diagrams,
                "max_figures": max_figures,
            }
        if output_filepath is not None:
            with open(output_filepath, "w") as f:
                json.dump(json_result, f, indent=4)
                print(f"outline.json output written to {output_filepath}")
        return json_result
