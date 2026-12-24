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

"""Generate the system documentation diagrams into a run's output directory.

Called by methods/pipeline.py after the quality gates. Diagrams are
documentation artifacts (pipeline flow, provider routing, plotting agent,
quality gates, checkpoint/resume, web/orchestrator architecture, final-year
DFD/use-case/sequence/class/ER set, plus the Paper Orchestra architecture
diagram). Structural diagrams render via Graphviz (`dot` binary on PATH)
and PlantUML (tools/plantuml.jar + Java, sequence diagram only) — real
layout engines, not hand-placed Matplotlib coordinates; the architecture
diagram script remains Matplotlib. Generation is best-effort: a failure in
one diagram (e.g. missing `dot`/jar on a machine) is logged and skipped,
and never fails the paper run.
"""

import os
import os.path as osp
import subprocess
import sys


def _architecture_diagram(out_dir: str) -> str:
    """Run the standalone architecture-diagram script with cwd=out_dir
    (it writes architecture_diagram.png relative to the cwd)."""
    repo_root = osp.dirname(osp.dirname(osp.abspath(__file__)))
    script = osp.join(repo_root, "generate_architecture_diagram.py")
    result = subprocess.run(
        [sys.executable, script],
        cwd=out_dir,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "")[-500:]
        raise RuntimeError(f"architecture diagram script failed: {tail}")
    return osp.join(out_dir, "architecture_diagram.png")


def generate_pipeline_diagrams(base_dir: str) -> list:
    """Render all system diagrams into <base_dir>/diagrams/.

    Returns the list of generated SVG/PNG paths. Per-diagram failures are
    printed and skipped so documentation never blocks a paper run.
    """
    out_dir = osp.join(base_dir, "diagrams")
    os.makedirs(out_dir, exist_ok=True)

    paths = []
    for module_name, fn_names in (
        ("generate_more_diagrams", (
            "fig_pipeline_flow",
            "fig_provider_routing",
            "fig_plotting_agent_flow",
            "fig_quality_gates",
            "fig_checkpoint_resume",
            "fig_web_ui_architecture",
        )),
        ("generate_final_year_diagrams", (
            "fig_dfd_level0",
            "fig_dfd_level1",
            "fig_use_case",
            "fig_sequence",
            "fig_class_diagram",
            "fig_er_diagram",
        )),
    ):
        try:
            import importlib

            mod = importlib.import_module(module_name)
        except Exception as e:
            print(f">> Diagram module {module_name} unavailable (continuing): {e}")
            continue
        for fn_name in fn_names:
            fn = getattr(mod, fn_name, None)
            if fn is None:
                print(f">> Diagram {module_name}.{fn_name} missing (continuing)")
                continue
            try:
                paths.append(fn(out_dir=out_dir))
            except Exception as e:
                print(f">> Diagram {fn_name} failed (continuing): {e}")

    try:
        paths.append(_architecture_diagram(out_dir))
    except Exception as e:
        print(f">> Architecture diagram failed (continuing): {e}")

    return paths


# Hardcoded (code-rendered, exact text) diagrams by slug. Anything not
# listed here is generated directly by the LLM image model instead.
CODE_DIAGRAMS = {
    "pipeline_flow": ("generate_more_diagrams", "fig_pipeline_flow"),
    "provider_routing": ("generate_more_diagrams", "fig_provider_routing"),
    "plotting_agent_flow": ("generate_more_diagrams", "fig_plotting_agent_flow"),
    "quality_gates": ("generate_more_diagrams", "fig_quality_gates"),
    "checkpoint_resume": ("generate_more_diagrams", "fig_checkpoint_resume"),
    "web_ui_architecture": ("generate_more_diagrams", "fig_web_ui_architecture"),
    "dfd_level0": ("generate_final_year_diagrams", "fig_dfd_level0"),
    "dfd_level1": ("generate_final_year_diagrams", "fig_dfd_level1"),
    "use_case": ("generate_final_year_diagrams", "fig_use_case"),
    "sequence": ("generate_final_year_diagrams", "fig_sequence"),
    "class": ("generate_final_year_diagrams", "fig_class_diagram"),
    "er": ("generate_final_year_diagrams", "fig_er_diagram"),
}


def generate_diagram(name: str, out_dir: str, description: str = None) -> str:
    """Generate one diagram by slug.

    Listed slugs render via deterministic matplotlib code (exact labels);
    unlisted names fall back to direct LLM image generation with the given
    description (or a prompt derived from the name).
    """
    import importlib

    os.makedirs(out_dir, exist_ok=True)
    key = name.strip().lower().replace(" ", "_").replace("-", "_")
    if key in CODE_DIAGRAMS:
        module_name, fn_name = CODE_DIAGRAMS[key]
        mod = importlib.import_module(module_name)
        return getattr(mod, fn_name)(out_dir=out_dir)

    from methods.llm_image import generate_image_via_llm

    prompt = description or (
        f"Generate a clean, professional, high-quality technical illustration "
        f"about: {key.replace('_', ' ')}. Modern flat vector style, blue and "
        f"teal palette, white background, no text, no labels, no numbers."
    )
    return generate_image_via_llm(prompt, osp.join(out_dir, f"{key}.jpg"))
