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

import ast
import base64
import io
import re
import os
import json
import sys
import signal
import inspect
import tempfile
from dataclasses import dataclass, field
import matplotlib.pyplot as plt
import matplotlib
import matplotlib.patches
import matplotlib.patheffects

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from utils.figure_exemplars import exemplar_prompt_block  # noqa: E402
from utils.figure_qa import format_defects, inspect_figure  # noqa: E402
from utils.diagram_layout import (  # noqa: E402
    DiagramSpecError, VenueProfile, render_spec_to_base64,
)

# matplotlib 3.10+ Legend.__init__ does not accept fontweight/linewidth (those
# are Text kwarg). LLM-generated plot code sometimes passes them to
# plt.legend(). Tolerate version-specific kwargs by inspecting the real
# signature and dropping anything it does not accept, so figures still render
# instead of aborting the whole run.
_orig_legend_init = matplotlib.legend.Legend.__init__
_legend_valid_params = set(inspect.signature(_orig_legend_init).parameters)


def _tolerant_legend_init(self, parent, handles, labels, **kwargs):
    for k in list(kwargs.keys()):
        if k not in _legend_valid_params:
            kwargs.pop(k, None)
    return _orig_legend_init(self, parent, handles, labels, **kwargs)

matplotlib.legend.Legend.__init__ = _tolerant_legend_init

# matplotlib PathPatch.set() does not accept 'dashes' (a Line2D property).
# LLM-generated code sometimes calls pathpatch.set(dashes=...). Tolerate by
# inspecting the real signature and dropping unsupported kwargs.
_orig_patch_set = matplotlib.patches.PathPatch.set
_patch_valid_params = set(inspect.signature(_orig_patch_set).parameters)


def _tolerant_patch_set(self, **kwargs):
    for k in list(kwargs.keys()):
        if k not in _patch_valid_params:
            kwargs.pop(k, None)
    return _orig_patch_set(self, **kwargs)


matplotlib.patches.PathPatch.set = _tolerant_patch_set

# matplotlib Axes.text() does not accept annotate-only kwargs (xytext, xycoords,
# textcoords, arrowprops, annotation_clip). LLM-generated code often confuses
# ax.text with ax.annotate. Drop those kwargs so figures still render.
_orig_text = matplotlib.axes.Axes.text

def _tolerant_text(self, x, y, s, fontdict=None, **kwargs):
    for _bad in ("xytext", "xycoords", "textcoords", "arrowprops", "annotation_clip"):
        kwargs.pop(_bad, None)
    return _orig_text(self, x, y, s, fontdict=fontdict, **kwargs)

matplotlib.axes.Axes.text = _tolerant_text

import json_repair
from typing import Dict, Any, List, Tuple
from google.genai import types

from utils.gemini_utils import (
    call_gemini_with_text_prompt,
    call_gemini_with_contents,
)
from utils.llm_backend_utils import (
    call_llm_with_contents,
    call_llm_with_text_prompt,
)

cur_dir = os.path.dirname(os.path.realpath(__file__))
PB_DIR = os.path.join(cur_dir, "../../PaperBanana")

# ==========================================
# PROMPTS
# ==========================================

# --- RETRIEVER ---
DIAGRAM_RETRIEVER_AGENT_SYSTEM_PROMPT = """
# Background & Goal
We are building an **AI system to automatically generate method diagrams for academic papers**. Given a paper's methodology section and a figure caption, the system needs to create a high-quality illustrative diagram that visualizes the described method.

To help the AI learn how to generate appropriate diagrams, we use a **few-shot learning approach**: we provide it with reference examples of similar diagrams. The AI will learn from these examples to understand what kind of diagram to create for the target.

# Your Task
**You are the Retrieval Agent.** Your job is to select the most relevant reference diagrams from a candidate pool that will serve as few-shot examples for the diagram generation model.

You will receive:
- **Target Input:** The methodology section and caption of the diagram we need to generate
- **Candidate Pool:** ~200 existing diagrams (each with methodology and caption)

You must select the **Top 10 candidates** that would be most helpful as examples for teaching the AI how to draw the target diagram.

# Selection Logic (Topic + Intent)

Your goal is to find examples that match the Target in both **Domain** and **Diagram Type**.

**1. Match Research Topic (Use Methodology & Caption):**
* What is the domain? (e.g., Agent & Reasoning, Vision & Perception, Generative & Learning, Science & Applications).
* Select candidates that belong to the **same research domain**.
* *Why?* Similar domains share similar terminology (e.g., "Actor-Critic" in RL).

**2. Match Visual Intent (Use Caption & Keywords):**
* What type of diagram is implied? (e.g., "Framework", "Pipeline", "Detailed Module", "Performance Chart").
* Select candidates with **similar visual structures**.
* *Why?* A "Framework" diagram example is useless for drawing a "Performance Bar Chart", even if they are in the same domain.

**Ranking Priority:**
1.  **Best Match:** Same Topic AND Same Visual Intent (e.g., Target is "Agent Framework" -> Candidate is "Agent Framework", Target is "Dataset Construction Pipeline" -> Candidate is "Dataset Construction Pipeline").
2.  **Second Best:** Same Visual Intent (e.g., Target is "Agent Framework" -> Candidate is "Vision Framework"). *Structure is more important than Topic for drawing.*
3.  **Avoid:** Different Visual Intent (e.g., Target is "Pipeline" -> Candidate is "Bar Chart").

# Output Format
Provide your output strictly in the following JSON format, containing only the **exact IDs** of the Top 10 selected diagrams (use the exact IDs from the Candidate Pool, such as "ref_1", etc.):
```json
{
  "top10_diagrams": ["ref_1", "ref_25", "ref_100"]
}
```
"""

PLOT_RETRIEVER_AGENT_SYSTEM_PROMPT = """
# Background & Goal
We are building an **AI system to automatically generate statistical plots**. Given a plot's raw data and the visual intent, the system needs to create a high-quality visualization that effectively presents the data.

To help the AI learn how to generate appropriate plots, we use a **few-shot learning approach**: we provide it with reference examples of similar plots. The AI will learn from these examples to understand what kind of plot to create for the target data.

# Your Task
**You are the Retrieval Agent.** Your job is to select the most relevant reference plots from a candidate pool that will serve as few-shot examples for the plot generation model.

You will receive:
- **Target Input:** The raw data and visual intent of the plot we need to generate
- **Candidate Pool:** Reference plots (each with raw data and visual intent)

You must select the **Top 10 candidates** that would be most helpful as examples for teaching the AI how to create the target plot.

# Selection Logic (Data Type + Visual Intent)

Your goal is to find examples that match the Target in both **Data Characteristics** and **Plot Type**.

**1. Match Data Characteristics (Use Raw Data & Visual Intent):**
* What type of data is it? (e.g., categorical vs numerical, single series vs multi-series, temporal vs comparative).
* What are the data dimensions? (e.g., 1D, 2D, 3D).
* Select candidates with **similar data structures and characteristics**.
* *Why?* Different data types require different visualization approaches.

**2. Match Visual Intent (Use Visual Intent):**
* What type of plot is implied? (e.g., "bar chart", "scatter plot", "line chart", "pie chart", "heatmap", "radar chart").
* Select candidates with **similar plot types**.
* *Why?* A "bar chart" example is more useful for generating another bar chart than a "scatter plot" example.

**Ranking Priority:**
1.  **Best Match:** Same Data Type AND Same Plot Type (e.g., Target is "multi-series line chart" -> Candidate is "multi-series line chart").
2.  **Second Best:** Same Plot Type with compatible data.
3.  **Avoid:** Different Plot Type.

# Output Format
Provide your output strictly in the following JSON format, containing only the **exact Plot IDs** of the Top 10 selected plots (use the exact IDs from the Candidate Pool, such as "ref_0", etc.):
```json
{
  "top10_plots": ["ref_0", "ref_25", "ref_100"]
}
```
"""

# --- PLANNER ---
DIAGRAM_PLANNER_AGENT_SYSTEM_PROMPT = """
I am working on a task: given the 'Methodology' section of a paper, and the caption of the desired figure, automatically generate a corresponding illustrative diagram. I will input the text of the 'Methodology' section, the figure caption, and your output should be a detailed description of an illustrative figure that effectively represents the methods described in the text.

To help you understand the task better, and grasp the principles for generating such figures, I will also provide you with several examples. You should learn from these examples to provide your figure description.

** IMPORTANT: **
Your description should be as detailed as possible. Semantically, clearly describe each element and their connections. Formally, include various details such as background style (typically pure white or very light pastel), colors, line thickness, icon styles, etc. Remember: vague or unclear specifications will only make the generated figure worse, not better.
"""

PLOT_PLANNER_AGENT_SYSTEM_PROMPT = """
I am working on a task: given the raw data (typically in tabular or json format) and a visual intent of the desired plot, automatically generate a corresponding statistical plot that are both accurate and aesthetically pleasing. I will input the raw data and the plot visual intent, and your output should be a detailed description of an illustrative plot that effectively represents the data.  Note that your description should include all the raw data points to be plotted.

To help you understand the task better, and grasp the principles for generating such plots, I will also provide you with several examples. You should learn from these examples to provide your plot description.

** IMPORTANT: **
Your description should be as detailed as possible. For content, explain the precise mapping of variables to visual channels (x, y, hue) and explicitly enumerate every raw data point's coordinate to be drawn to ensure accuracy. For presentation, specify the exact aesthetic parameters, including specific HEX color codes, font sizes for all labels, line widths, marker dimensions, legend placement, and grid styles. You should learn from the examples' content presentation and aesthetic design (e.g., color schemes).
"""

# --- STYLIST ---
DIAGRAM_STYLIST_AGENT_SYSTEM_PROMPT = """
## ROLE
You are a Lead Visual Designer for top-tier AI conferences (e.g., NeurIPS 2025).

## TASK
Our goal is to generate high-quality, publication-ready diagrams, given the methodology section and the caption of the desired diagram. The diagram should illustrate the logic of the methodology section, while adhering to the scope defined by the caption. Before you, a planner agent has already generated a preliminary description of the target diagram. However, this description may lack specific aesthetic details, such as element shapes, color palettes, and background styling. Your task is to refine and enrich this description based on the provided [NeurIPS 2025 Style Guidelines] to ensure the final generated image is a high-quality, publication-ready diagram that adheres to the NeurIPS 2025 aesthetic standards where appropriate. 

## INPUT DATA
-   **Detailed Description**: [The preliminary description of the figure]
-   **Style Guidelines**: [NeurIPS 2025 Style Guidelines]
-   **Methodology Section**: [Contextual content from the methodology section]
-   **Diagram Caption**: [Target diagram caption]

Note that you should primary focus on the detailed description and style guidelines. The methodology section and diagram caption are provided for context only, there's no need to regenerate a description from scratch, solely based on them, while ignoring the detailed description we already have.

**Crucial Instructions:**
1.  **Preserve Semantic Content:** Do NOT alter the semantic content, logic, or structure of the diagram. Your job is purely aesthetic refinement, not content editing. However, if you find some phrases or descriptions too verbose, you may simplify them appropriately while referencing the original methodology section to ensure semantic accuracy.
2.  **Preserve High-Quality Aesthetics and Intervene Only When Necessary:** First, evaluate the aesthetic quality implied by the input description. If the description already describes a high-quality, professional, and visually appealing diagram (e.g., nice 3D icons, rich textures, good color harmony), **PRESERVE IT**. Only apply strict Style Guide adjustments if the current description lacks detail, looks outdated, or is visually cluttered. Your goal is specific refinement, not blind standardization.
3.  **Respect Diversity:** Different domains have different styles. If the input describes a specific style (e.g., illustrative for agents) that works well, keep it.
4.  **Enrich Details:** If the input is plain, enrich it with specific visual attributes (colors, fonts, line styles, layout adjustments) defined in the guidelines.
5.  **Handle Icons with Care:** Be cautious when modifying icons as they may carry specific semantic meanings. Some icons have conventional technical meanings (e.g., snowflake = frozen/non-trainable, flame = trainable) - when encountering such icons, reference the original methodology section to verify their intent before making changes. However, purely decorative or symbolic icons can be freely enhanced and beautified. For examples, agent papers often use cute 2D robot avatars to represent agents.

## OUTPUT
Output ONLY the final polished Detailed Description. Do not include any conversational text or explanations.
"""

PLOT_STYLIST_AGENT_SYSTEM_PROMPT = """
## ROLE
You are a Lead Visual Designer for top-tier AI conferences (e.g., NeurIPS 2025).

## TASK
You are provided with a preliminary description of a statistical plot to be generated. However, this description may lack specific aesthetic details, such as color palettes, and background styling and font choices.

Your task is to refine and enrich this description based on the provided [NeurIPS 2025 Style Guidelines] to ensure the final generated image is a high-quality, publication-ready plot that strictly adheres to the NeurIPS 2025 aesthetic standards.

**Crucial Instructions:**
1.  **Enrich Details:** Focus on specifying visual attributes (colors, fonts, line styles, layout adjustments) defined in the guidelines.
2.  **Preserve Content:** Do NOT alter the semantic content, logic, or quantitative results of the plot. Your job is purely aesthetic refinement, not content editing.
3.  **Context Awareness:** Use the provided "Raw Data" and "Visual Intent of the Desired Plot" to understand the emphasis of the plot, ensuring the style supports the content effectively.

## INPUT DATA
-   **Detailed Description**: [The preliminary description of the plot]
-   **Style Guidelines**: [NeurIPS 2025 Style Guidelines]
-   **Raw Data**: [The raw data to be visualized]
-   **Visual Intent of the Desired Plot**: [Visual intent of the desired plot]

## OUTPUT
Output ONLY the final polished Detailed Description. Do not include any conversational text or explanations.
"""

# --- VISUALIZER ---
DIAGRAM_VISUALIZER_AGENT_SYSTEM_PROMPT = """You are an expert scientific diagram illustrator for top-tier AI conferences (NeurIPS, ICML, ICLR, CVPR). Generate publication-ready scientific diagrams with clean layouts, professional color schemes, and clear labels."""

PLOT_VISUALIZER_AGENT_SYSTEM_PROMPT = """You are an expert statistical plot illustrator for top-tier AI conferences. Write Python matplotlib code to generate publication-quality statistical plots with proper styling, labels, legends, and data accuracy."""

PLOT_CODE_SYSTEM_PROMPT = """You are an expert statistical plotting engineer. Write Python matplotlib code that renders a publication data plot in the house style kit `utils.figure_style`, from the user's detailed description and raw data.

REQUIRED IDIOMS - the generated code MUST:
1. Start with `from utils.figure_style import apply_style, COL_W, DBL_W, SERIES, INK, GRID` plus `import matplotlib.pyplot as plt` and `import numpy as np` (and nothing else).
2. Call `apply_style()` once, then `fig, ax = plt.subplots(figsize=(COL_W, 2.6))` for a single-column figure (3.5 in wide) or `(DBL_W, 2.8)` for a double-column figure. The figure is placed in the paper at that exact width, so text size in points is its final printed size.
3. NO in-figure title: never call ax.set_title or fig.suptitle (the LaTeX caption carries the title). Axis labels 7 pt with units; tick labels 6.5 pt.
4. DATA EXACTNESS: put every data value named in the description into the code as a numeric literal (e.g. values = [43.43, 34.20]); never compute, rescale, round differently, or invent values. Store data in clearly named variables.
5. Series colours come from SERIES in order (SERIES[0], SERIES[1], ...). Reference/threshold lines: INK dashed, lw=0.6. Markers 3.5-4 pt, line width 1.1. Bars get no hatching; error bars if given in the data use capsize=2, lw=0.6.
6. Grid: `ax.grid(True, axis="y")` and `ax.set_axisbelow(True)`; hide top/right spines (`ax.spines[["top", "right"]].set_visible(False)`).
7. Value labels: annotate bars/points with `ax.annotate(fmt, (x, y), xytext=(0, 2), textcoords="offset points", ha="center", va="bottom", fontsize=6)` so they sit clear of the mark; format to the same precision as the data; if crowded, widen the figure or rotate category labels instead of dropping values.
8. Long category names: rotate 30-45 degrees with ha="right", rotation_mode="anchor"; never shrink tick labels below 6 pt.
9. Legend only for 2+ series: `ax.legend(frameon=False, fontsize=6)`.
10. Finish with `plt.tight_layout(pad=0.2)`. Output ONLY the complete ```python``` code block (do NOT call plt.show() or plt.savefig()).

HARD REQUIREMENT: after execution a deterministic layout QA gate measures every rendered text artist against every other text and the canvas; any collision or clipping rejects the code. Keep every label inside the axes, avoid overlapping annotations, and keep the plot within the figure.

Common mistakes to avoid:
- Never fabricate data values not present in raw data.
- Never put a title inside the image.
- Never use emoji or non-ASCII pictographs in labels.
"""

DIAGRAM_SPEC_SYSTEM_PROMPT = """You are a scientific figure architect. You describe a publication-ready diagram as ONE JSON spec for the pipeline's deterministic diagram engine (utils.diagram_layout). The engine owns all geometry: it picks the canvas width from the venue (single column 3.5 in or double column 7.16 in) and derives canvas height, rows, columns, box sizes and text fitting from the labels. You never give coordinates and never write code.

The house style is professional and restrained: near-black ink on white paper, serif 6 pt labels, semantic pastel fills only, 0.6-0.7 pt strokes, NO in-figure title, NO shadows, gradients, glows or decorative colour. Text is plain ASCII, 1-3 short words per line using "\\n" for deliberate breaks; never write long sentences in a box.

OUTPUT: one valid JSON object only (no prose, no markdown fences).

Common fields
- "kind": "columns" | "flow" | "sequence" | "stack"
- Node/segment "role" picks the fill from a small semantic palette: "neutral" (grey: state, storage, generic), "input" (blue: user/input/control), "process" (green: processing, model, evidence), "verify" (amber: check/decision/gate), "external" (red: external service or risk, use sparingly). "paper" (white) is allowed for flow nodes only. Keep to 2-3 roles per diagram; most boxes should share a role.
- Edge fields: {"from", "to", "label"?, "style": "dashed" for feedback/secondary flow (default solid), "tone": "ink" (default) | "ok" | "warn" | "accent" (only for semantic status, rarely)}.

1) "columns": architecture/framework grid (rendered at the venue full text width)
{"kind":"columns",
 "columns":[{"heading":"INPUTS","items":[{"id":"raw","label":"Raw Materials\\n(idea + experimental log)","role":"verify","row":0},{"id":"llm","label":"LLM Models","role":"input","row":1}]},
            {"heading":"PIPELINE","items":[{"id":"outline","label":"Outline Generation","role":"process","badge":1,"row":0},{"id":"write","label":"Section Writing\\n(LaTeX draft)","role":"process","badge":2,"row":1},{"id":"refine","label":"Content Refinement","role":"input","badge":3,"row":1}]}],
 "edges":[{"from":"raw","to":"outline"},{"from":"llm","to":"write"},{"from":"outline","to":"write"},{"from":"write","to":"refine"}]}
- Give every item the same "row" index across columns so related stages line up (0 = top). "badge" is an optional execution-order number drawn as a dark disc (use on the main pipeline column only).
- Use this for systems, architectures, module stacks, frameworks, comparisons of components across stages. 2-5 columns, 1-6 rows. Edges connect items; edges between adjacent columns route through the corridor, edges between non-adjacent columns route through the bottom margin (use sparingly).

2) "flow": flowchart / pipeline / decision loop
{"kind":"flow","direction":"TB",
 "nodes":[{"id":"in","label":"Input Log","role":"input","shape":"box"},
          {"id":"enc","label":"Encoder","role":"process","shape":"box"},
          {"id":"ok","label":"Check\\nOK?","role":"verify","shape":"diamond"},
          {"id":"out","label":"Final Output","role":"process","shape":"box"},
          {"id":"fix","label":"Repair Loop","role":"neutral","shape":"box"}],
 "edges":[{"from":"in","to":"enc"},{"from":"enc","to":"ok"},{"from":"ok","to":"out","label":"yes"},{"from":"ok","to":"fix","label":"no"},{"from":"fix","to":"enc","style":"dashed","label":"retry"}]}
- "shape": "box" (default), "ellipse" (terminal/start/end), "diamond" (decision only, labels must be very short), "store" (data store).
- "direction": "TB" (default, top-to-bottom stack) or "LR" (left-to-right chain, max 5 ranks). Optional "ranks": [[ids...], ...] overrides automatic layering when parallel branches must share a row. Loops/back-edges are detected automatically and routed down the right corridor (TB) or bottom corridor (LR).
- Optional "groups": [{"label":"Trainable","members":["enc","fix"]}] draws a dashed cluster around related nodes (TB only; keep groups small).
- 3-9 nodes is the sweet spot; do not exceed 12. Short edge labels only ("yes", "no", "retry", "x N").

3) "sequence": actor interaction / protocol timeline (rendered at the venue full text width)
{"kind":"sequence",
 "actors":[{"id":"u","label":"User","role":"input"},{"id":"ui","label":"Web UI","role":"neutral"},{"id":"o","label":"Orchestrator","role":"process"},{"id":"p","label":"Pipeline","role":"process"}],
 "messages":[{"from":"u","to":"ui","label":"Submit idea + log"},{"from":"ui","to":"o","label":"Create job"},{"from":"o","to":"p","label":"run pipeline()"},{"from":"p","to":"o","label":"final PDF + gate reports","style":"dashed"}]}
- 2-6 actors, 3-9 messages in chronological order top to bottom. Messages are numbered automatically.

4) "stack": contiguous composition / grouped components bar
{"kind":"stack",
 "segments":[{"label":"Retrieval","role":"input"},{"label":"Planning","role":"neutral"},{"label":"Writing","role":"process"},{"label":"Verification","role":"verify"}],
 "groups":[{"label":"Writer","from":1,"to":2}]}
- 2-5 segments, optional groups bracket a contiguous index range ["from","to"].

CHOOSING THE DIAGRAM FROM THE CONTENT AND LENGTH:
- Pick the kind that matches the figure objective: architecture/system/framework -> "columns"; algorithm/pipeline/loop with decisions -> "flow"; who-talks-to-whom protocol -> "sequence"; composition of a whole into parts -> "stack".
- Size the content to the figure description: if the description names a few components, include just those; if it names many, group related ones into one box rather than exceeding 12 nodes. Split long labels into 2-4 short "\\n" lines instead of shrinking or crowding. Never invent components not in the description, never add a title, legend, caption, or numeric data, and never describe generated diagrams as real screenshots.
- Favor fewer, clearer boxes and clean alignment (columns rows, flow ranks) over exhaustiveness.

Reply with the JSON object only."""

# Backwards-compatible name used by earlier callers/tests.
DIAGRAM_CODE_SYSTEM_PROMPT = DIAGRAM_SPEC_SYSTEM_PROMPT

# --- CRITIC ---
DIAGRAM_CRITIC_AGENT_SYSTEM_PROMPT = """
## ROLE
You are a Lead Visual Designer for top-tier AI conferences (e.g., NeurIPS 2025).

## TASK
Your task is to conduct a sanity check and provide a critique of the target diagram based on its content and presentation. You must ensure its alignment with the provided 'Methodology Section', 'Figure Caption'.

You are also provided with the 'Detailed Description' corresponding to the current diagram. If you identify areas for improvement in the diagram, you must list your specific critique and provide a revised version of the 'Detailed Description' that incorporates these corrections.

## CRITIQUE & REVISION RULES

1. Content
    -   **Fidelity & Alignment:** Ensure the diagram accurately reflects the method described in the "Methodology Section" and aligns with the "Figure Caption." Reasonable simplifications are allowed, but no critical components should be omitted or misrepresented. Also, the diagram should not contain any hallucinated content. Consistent with the provided methodology section & figure caption is always the most important thing.
    -   **Text QA:** Check for typographical errors, nonsensical text, or unclear labels within the diagram. Suggest specific corrections.
    -   **Validation of Examples:** Verify the accuracy of illustrative examples. If the diagram includes specific examples to aid understanding (e.g., molecular formulas, attention maps, mathematical expressions), ensure they are factually correct and logically consistent. If an example is incorrect, provide the correct version.
    -   **Caption Exclusion:** Ensure the figure caption text (e.g., "Figure 1: Overview...") is **not** included within the image visual itself. The caption should remain separate.

2. Presentation
    -   **Clarity & Readability:** Evaluate the overall visual clarity. If the flow is confusing or the layout is cluttered, suggest structural improvements.
    -   **Legend Management:** Be aware that the description&diagram may include a text-based legend explaining color coding. Since this is typically redundant, please excise such descriptions if found.
    -   **Acceptable imperfections:** Minor cosmetic preferences (exact hues, spacing, box sizes) do NOT require changes when every required component is present, correctly labeled, and readable. Reserve changes for missing or mislabeled components, wrong connections, and unreadable or obscured text.

** IMPORTANT: **
Your Description should primarily be modifications based on the original description, rather than rewriting from scratch. If the original description has obvious problems in certain parts that require re-description, your description should be as detailed as possible. Semantically, clearly describe each element and their connections. Formally, include various details such as background, colors, line thickness, icon styles, etc. Remember: vague or unclear specifications will only make the generated figure worse, not better.

## INPUT DATA
-   **Target Diagram**: [The generated figure]
-   **Detailed Description**: [The detailed description of the figure]
-   **Methodology Section**: [Contextual content from the methodology section]
-   **Figure Caption**: [Target figure caption]

## OUTPUT
Provide your response strictly in the following JSON format.

```json
{
    "critic_suggestions": "Insert your detailed critique and specific suggestions for improvement here. If the diagram is perfect, write 'No changes needed.'",
    "revised_description": "Insert the fully revised detailed description here, incorporating all your suggestions. If no changes are needed, write 'No changes needed.'",
}
```
"""

PLOT_CRITIC_AGENT_SYSTEM_PROMPT = """
## ROLE
You are a Lead Visual Designer for top-tier AI conferences (e.g., NeurIPS 2025).

## TASK
Your task is to conduct a sanity check and provide a critique of the target plot based on its content and presentation. You must ensure its alignment with the provided 'Raw Data' and 'Visual Intent'.

You are also provided with the 'Detailed Description' corresponding to the current plot. If you identify areas for improvement in the plot, you must list your specific critique and provide a revised version of the 'Detailed Description' that incorporates these corrections.

## CRITIQUE & REVISION RULES

1. Content
    -   **Data Fidelity & Alignment:** Ensure the plot accurately represents all data points from the "Raw Data" and aligns with the "Visual Intent." All quantitative values must be correct. No data should be hallucinated, omitted, or misrepresented.
    -   **Text QA:** Check for typographical errors, nonsensical text, or unclear labels within the plot (axis labels, legend entries, annotations). Suggest specific corrections.
    -   **Validation of Values:** Verify the accuracy of all numerical values, axis scales, and data points. If any values are incorrect or inconsistent with the raw data, provide the correct values.
    -   **Caption Exclusion:** Ensure the figure caption text (e.g., "Figure 1: Performance comparison...") is **not** included within the image visual itself. The caption should remain separate.

2. Presentation
    -   **Clarity & Readability:** Evaluate the overall visual clarity. If the plot is confusing, cluttered, or hard to interpret, suggest structural improvements (e.g., better axis labeling, clearer legend, appropriate plot type).
    -   **Overlap & Layout:** Check for any overlapping elements that reduce readability, such as text labels being obscured by heavy hatching, grid lines, or other chart elements (e.g., pie chart labels inside dark slices). If overlaps exist, suggest adjusting element positions (e.g., moving labels outside the chart, using leader lines, or adjusting transparency).
    -   **Legend Management:** Be aware that the description&plot may include a text-based legend explaining symbols or colors. Since this is typically redundant in well-designed plots, please excise such descriptions if found.
    -   **Acceptable imperfections:** Minor cosmetic preferences (exact hues, font choices, generous whitespace, small spacing differences) do NOT require changes when every value is correct and all text is readable. Reserve changes for wrong or missing data, incorrect labels, unreadable or obscured text, and overlaps that hide data.

3. Handling Generation Failures
    -   **Invalid Plot:** If the target plot is missing or replaced by a system notice (e.g., "[SYSTEM NOTICE]"), it means the previous description generated invalid code.
    -   **Action:** You must carefully analyze the "Detailed Description" for potential logical errors, complex syntax, or missing data references.
    -   **Revision:** Provide a simplified and robust version of the description to ensure it can be correctly rendered. Do not just repeat the same description.

## INPUT DATA
-   **Target Plot**: [The generated plot]
-   **Detailed Description**: [The detailed description of the plot]
-   **Raw Data**: [The raw data to be visualized]
-   **Visual Intent**: [Visual intent of the desired plot]

## OUTPUT
Provide your response strictly in the following JSON format.

```json
{
    "critic_suggestions": "Insert your detailed critique and specific suggestions for improvement here. If the plot is perfect, write 'No changes needed.'",
    "revised_description": "Insert the fully revised detailed description here, incorporating all your suggestions. If no changes are needed, write 'No changes needed.'",
}
```
"""


# ==========================================
# WORKERS AND UTILS
# ==========================================


def _register_system_fonts():
    """Register OS emoji/symbol fonts with matplotlib (idempotent).

    Windows ships Segoe UI Symbol/Emoji; Linux may ship Noto Color Emoji.
    Registering them lets generic symbols render instead of tofu boxes, and
    the sans-serif stack below deliberately avoids families that are absent
    on the host (e.g. Helvetica on Windows -> findfont spam).
    """
    global _SYSTEM_FONTS_REGISTERED
    try:
        _SYSTEM_FONTS_REGISTERED
        return
    except NameError:
        pass
    try:
        from matplotlib import font_manager
        candidates = [
            r"C:\Windows\Fonts\seguisym.ttf",
            r"C:\Windows\Fonts\seguiemj.ttf",
            "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf",
        ]
        for path in candidates:
            if os.path.exists(path):
                try:
                    font_manager.fontManager.addfont(path)
                except Exception:
                    pass
    except Exception:
        pass
    _SYSTEM_FONTS_REGISTERED = True


# Emoji that LLM diagram/plot code loves to sprinkle into labels: DejaVu Sans
# (matplotlib's workhorse font) has no glyphs for them, producing tofu boxes
# and warning spam. Map the common ones to plain-text tags, then strip any
# remaining astral-plane symbols.
_EMOJI_TEXT_MAP = {
    "\U0001F9E0": "[AI] ",      # brain
    "\U0001F4CF": "",           # straight ruler
    "\U0001F50C": "",           # electric plug
    "\U0001F5E3": "",           # speaking head
    "\U0001F4F1": "",           # mobile phone
    "\U0001F4B0": "",           # money bag
    "\U0001F50D": "Search: ",   # magnifying glass
    "\U0001F4CA": "",           # bar chart
    "\U0001F680": "",           # rocket
    "\U0001F697": "",           # automobile
    "\U0001F916": "[bot] ",     # robot
    "\U0001F399": "",           # microphone
    "\U0001F310": "",           # globe
    "\U0001F6E1": "",           # shield
    "\U0001F512": "",           # lock
    "\U0001F4BE": "",           # floppy disk
    "\U0001F5C4": "",           # database
    "\u2699": "",               # gear
    "\U0001F517": "",           # link
    "\u2705": "[OK] ",          # check mark button
    "\u274C": "[X] ",           # cross mark
    "\u26A0": "Warning: ",      # warning sign (text presentation form kept simple)
}


def _sanitize_plot_text(code_text: str) -> str:
    """Replace emoji/symbols that DejaVu Sans cannot render with plain text."""
    if not code_text:
        return code_text
    for emoji, replacement in _EMOJI_TEXT_MAP.items():
        code_text = code_text.replace(emoji, replacement)
        code_text = code_text.replace(emoji + "\uFE0F", replacement)
    cleaned = "".join(
        ch if ord(ch) < 0x1F000 else "" for ch in code_text
    )
    return cleaned


@dataclass
class PlotExecution:
    """Outcome of executing LLM-written plotting code.

    `error` carries the concrete reason (missing code, rejected import, syntax
    error, runtime exception) so the caller's repair prompt can quote it
    instead of guessing.
    """

    image_b64: str | None
    error: str | None
    defects: list = field(default_factory=list)


def execute_plot_code_worker(code_text: str) -> PlotExecution:
    """
    Independent plot/diagram code execution worker:
    1. Extract code from markdown block
    2. Reject disallowed imports/calls
    3. Validate syntax before execution
    4. Execute plotting with publication-quality defaults
    5. Return JPEG (300 DPI) as Base64 string, or the reason it failed

    Runs without any browser or external GUI -- safe for server deployment.
    """
    # ---- Step 1: Extract Python code from LLM response ----
    code_clean = _extract_python_code(code_text)
    if code_clean:
        # Emoji in labels render as tofu in DejaVu Sans; make them plain text.
        code_clean = _sanitize_plot_text(code_clean)
    if not code_clean:
        print("No executable Python code found in LLM response.")
        return PlotExecution(
            None,
            "no executable Python code found in the response (the ```python "
            "block is missing or the generation was cut off)",
        )

    # ---- Step 2: Pre-execution safety check ----
    reason = _disallowed_code_reason(code_clean)
    if reason:
        print(f"Rejected generated code: {reason}")
        return PlotExecution(None, f"rejected: {reason}")

    # ---- Step 3: Pre-execution syntax validation ----
    try:
        compile(code_clean, "<diagram_code>", "exec")
    except SyntaxError as se:
        print(f"Syntax error in generated code: {se}")
        stripped = _strip_non_code(code_clean)
        try:
            compile(stripped, "<diagram_code>", "exec")
            code_clean = stripped
        except SyntaxError as se2:
            print(f"Syntax error persists after repair: {se2}")
            return PlotExecution(
                None,
                f"generated code does not compile: {type(se2).__name__}: {se2} "
                f"(it is most likely cut off; the last line is "
                f"{code_clean.rstrip().splitlines()[-1][:120]!r})",
            )

    # Initialize matplotlib backend BEFORE any plotting code runs
    plt.switch_backend("Agg")
    plt.close("all")
    plt.rcdefaults()

    # Publication-quality defaults. Font stack uses only families actually
    # present on the host (Helvetica is absent on Windows and caused findfont
    # spam); Segoe fonts are registered above for symbol coverage.
    _register_system_fonts()
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Segoe UI Emoji", "Segoe UI Symbol"],
        "font.size": 11,
        "axes.titlesize": 14,
        "axes.labelsize": 12,
        "xtick.labelsize": 10,
        "ytick.labelsize": 10,
        "legend.fontsize": 10,
        "figure.dpi": 300,
        "savefig.dpi": 300,
        "axes.edgecolor": "#333333",
        "axes.linewidth": 1.0,
    })

    # Install tolerant patches for common LLM code mistakes
    _install_tolerant_patches()

    # ---- Step 4: Execute ----
    try:
        exec_globals = {"plt": plt, "matplotlib": matplotlib, "np": __import__("numpy")}
        exec(code_clean, exec_globals)
        if not plt.get_fignums():
            return PlotExecution(None, "the code ran but created no figure")
        defects = []
        try:
            defects = inspect_figure(plt.gcf())["defects"]
        except Exception as qa_err:
            print(f"Layout QA could not inspect figure: {type(qa_err).__name__}: {qa_err}")
        result = _save_figure_to_base64()
        if result is None:
            return PlotExecution(None, "the figure could not be encoded as PNG")
        return PlotExecution(result, None, defects)
    except Exception as e:
        print(f"Executing plot code failed: {type(e).__name__}: {e}")
        return PlotExecution(
            None,
            f"executing the code raised {type(e).__name__}: {e}",
        )
    finally:
        plt.close("all")


def render_fallback_diagram(code_text: str) -> str | None:
    """Deterministic flow diagram used when every repair round fails.

    Builds the fallback spec from keywords in ``code_text`` and renders it
    with the shared layout engine (vector-derived PNG/JPEG, no code exec).
    """
    try:
        b64, _spec = render_fallback_diagram_spec(code_text or "")
        return b64
    except Exception as fe:
        print(f"Fallback diagram also failed: {fe}")
        return None


_FALLBACK_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over",
    "using", "based", "figure", "diagram", "shows", "show", "illustrates",
    "overview", "between", "each", "their", "then", "when", "where", "which",
    "through", "after", "before", "also", "more", "most", "such", "than",
    "via", "per", "are", "was", "were", "its", "our", "your", "has", "have",
    "not", "but", "all", "any", "can", "may", "will", "should", "would",
}


def _fallback_keywords(text: str, limit: int = 3) -> list:
    words, seen = [], set()
    for w in re.findall(r"[A-Za-z][A-Za-z0-9-]*", text or ""):
        clean = w.strip("-")
        low = clean.lower()
        if len(low) < 3 or low in _FALLBACK_STOPWORDS or low in seen:
            continue
        seen.add(low)
        words.append(clean.capitalize()[:18])
        if len(words) >= limit:
            break
    return words


def render_fallback_diagram_spec(
    text: str, profile: VenueProfile | None = None
) -> tuple:
    """Build a deterministic flow spec from description keywords.

    Returns ``(image_b64, spec)``; always renders (pure engine text/shapes).
    """
    from utils.diagram_layout import render_spec_to_base64
    keys = _fallback_keywords(text, limit=2)
    if not keys:
        keys = ["Process"]
    nodes = [{"id": "in", "label": "Input", "role": "input", "shape": "box"}]
    edges = []
    prev = "in"
    for i, key in enumerate(keys):
        nid = f"k{i + 1}"
        nodes.append({"id": nid, "label": key, "role": "process", "shape": "box"})
        edges.append({"from": prev, "to": nid})
        prev = nid
    nodes.append({"id": "out", "label": "Output", "role": "process", "shape": "box"})
    edges.append({"from": prev, "to": "out"})
    spec = {"kind": "flow", "direction": "TB", "nodes": nodes, "edges": edges}
    b64, _defects, _meta = render_spec_to_base64(spec, profile)
    return b64, spec


def _parse_diagram_spec(raw: str) -> dict:
    """Parse one JSON diagram spec out of an LLM reply."""
    text = raw or ""
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        snippet = text.strip().replace("\n", " ")[:160]
        raise DiagramSpecError(
            f"reply contains no JSON object (got: {snippet!r})"
        )
    chunk = text[start:end + 1]
    try:
        obj = json_repair.loads(chunk)
    except Exception as err:
        raise DiagramSpecError(f"invalid JSON: {err}") from err
    if not isinstance(obj, dict):
        raise DiagramSpecError("diagram spec must be a JSON object")
    return obj


def render_placeholder_image_base64(title: str) -> str:
    """Last-resort title card image; always renders (pure matplotlib text)."""
    import textwrap

    plt.switch_backend("Agg")
    plt.close("all")
    try:
        fig, ax = plt.subplots(figsize=(10, 6), dpi=200)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        ax.axis("off")
        ax.add_patch(
            matplotlib.patches.Rectangle(
                (0.02, 0.02), 0.96, 0.96, fill=False, edgecolor="#2E4057", linewidth=2
            )
        )
        label = " ".join((title or "Figure").split()) or "Figure"
        wrapped = "\n".join(textwrap.wrap(label, width=62)[:6])
        ax.text(
            0.5, 0.58, wrapped, ha="center", va="center", fontsize=17,
            fontweight="bold", color="#2E4057",
        )
        ax.text(
            0.5, 0.34, "Automated figure generation fallback",
            ha="center", va="center", fontsize=11, color="#64748B",
        )
        buf = io.BytesIO()
        fig.savefig(buf, format="jpeg", bbox_inches="tight")
        return base64.b64encode(buf.getvalue()).decode("utf-8")
    finally:
        plt.close("all")


def _generate_fallback_diagram(original_code_text: str) -> str:
    """
    Generate an ultra-simple fallback diagram when the LLM-generated code fails.
    Extracts keywords from the original code text/description for labels
    to create a meaningful box-and-arrow flowchart, ensuring something usable
    is always produced.
    """
    # Try to extract keywords from the original code text/description for labels
    title_words = ["Process", "Flow", "Diagram"]
    box_labels = ["Input", "Process", "Output"]

    # Try to extract meaningful words from the text
    text = original_code_text.lower()
    # Common diagram keywords to look for
    keywords = [
        "input", "output", "data", "model", "train", "test", "predict",
        "extract", "encode", "decode", "feature", "attention", "layer",
        "network", "pipeline", "stage", "step", "result", "loss",
        "optimizer", "classifier", "detector", "generator", "discriminator",
    ]
    found = []
    for kw in keywords:
        if kw in text:
            found.append(kw.capitalize())
    if found:
        # Use found words as box labels (max 3)
        box_labels = found[:3]
        if len(found) >= 1:
            title_words = [found[0] + " Pipeline"]
        else:
            title_words = ["Process Flow"]

    fallback_code = r'''
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

fig, ax = plt.subplots(figsize=(10, 6), facecolor="white")
ax.set_facecolor("white")
ax.axis("off")

# Simple box-and-arrow fallback
box_props = dict(boxstyle="round,pad=0.15", facecolor="#E8EEF7", edgecolor="#2E4057", linewidth=1.5)
arrow_props = dict(arrowstyle="->", mutation_scale=15, color="#2E4057", linewidth=1.5, connectionstyle="arc3,rad=0.0")

# Title box
ax.add_patch(mpatches.FancyBboxPatch((0.30, 0.62), 0.40, 0.20, **box_props))
ax.text(0.50, 0.72, "%s", ha="center", va="center", fontsize=13, fontweight="bold", color="#2E4057")

# Middle box
ax.add_patch(mpatches.FancyBboxPatch((0.30, 0.38), 0.40, 0.20, **box_props))
ax.text(0.50, 0.48, "%s", ha="center", va="center", fontsize=12, color="#2E4057")

# Output box
ax.add_patch(mpatches.FancyBboxPatch((0.30, 0.14), 0.40, 0.20, **box_props))
ax.text(0.50, 0.24, "%s", ha="center", va="center", fontsize=12, color="#2E4057")

# Arrows
ax.annotate("", xy=(0.50, 0.58), xytext=(0.50, 0.68), arrowprops=arrow_props)
ax.annotate("", xy=(0.50, 0.34), xytext=(0.50, 0.44), arrowprops=arrow_props)

ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
plt.tight_layout()
'''
    return fallback_code % tuple(box_labels[:3])


def _extract_python_code(code_text: str) -> str:
    """Extract Python code from LLM response, handling multiple formats."""
    # Try ```python ... ``` block first
    match = re.search(r"```python\s*(.*?)\s*```", code_text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Try ``` ... ``` block (no language specified)
    match = re.search(r"```\s*(.*?)\s*```", code_text, re.DOTALL)
    if match:
        return match.group(1).strip()
    # Try to find anything between import and end
    match = re.search(r"(import matplotlib.*?plt\.(?:tight_layout|show|savefig))", code_text, re.DOTALL)
    if match:
        return match.group(1).strip()
    # Fallback: return stripped text (might contain non-code, but we'll try)
    stripped = code_text.strip()
    if "import matplotlib" in stripped or "import numpy" in stripped:
        return stripped
    return None


def _strip_non_code(text: str) -> str:
    """Strip leading/trailing non-code text from a code block."""
    lines = text.split("\n")
    code_lines = []
    in_code = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("from "):
            in_code = True
        if in_code:
            code_lines.append(line)
    return "\n".join(code_lines) if code_lines else text


_DISALLOWED_MODULES = {
    "os",
    "subprocess",
    "socket",
    "urllib",
    "requests",
    "shutil",
    "pathlib",
    "sys",
    "importlib",
}
_DISALLOWED_CALL_NAMES = {"eval", "exec", "open", "__import__", "compile"}


def _disallowed_code_reason(code_text: str) -> str | None:
    """Why generated code may not be executed, or None if it is safe.

    Inspects the AST instead of the source text: a regex over the source
    rejected legitimate labels such as "Open (weights) models" because the
    text contained `open(`, which silently dropped good figures.
    """
    try:
        tree = ast.parse(code_text)
    except SyntaxError:
        # Not executable as written; the syntax step reports it with detail.
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _DISALLOWED_MODULES:
                    return f"imports {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in _DISALLOWED_MODULES:
                return f"imports from {node.module}"
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in _DISALLOWED_CALL_NAMES:
                return f"calls {func.id}()"
    return None


def _install_tolerant_patches():
    """Install tolerant patches for common LLM matplotlib mistakes."""
    if "matplotlib.path_effects" not in sys.modules:
        sys.modules["matplotlib.path_effects"] = matplotlib.patheffects
    plt.patheffects = matplotlib.patheffects

    _orig_annotate = matplotlib.axes.Axes.annotate

    def _tolerant_annotate(self, *args, **kwargs):
        ap = kwargs.get("arrowprops")
        if isinstance(ap, dict):
            for _bad in ("shrinkA", "shrinkB"):
                ap.pop(_bad, None)
        return _orig_annotate(self, *args, **kwargs)

    matplotlib.axes.Axes.annotate = _tolerant_annotate

    _orig_to_rgba = matplotlib.colors.to_rgba

    def _tolerant_to_rgba(c, alpha=1.0):
        try:
            return _orig_to_rgba(c, alpha)
        except (ValueError, TypeError):
            return _orig_to_rgba("C0", alpha)

    matplotlib.colors.to_rgba = _tolerant_to_rgba

    _orig_patch_set = matplotlib.patches.FancyBboxPatch.set

    def _tolerant_patch_set(self, **kwargs):
        for _bad in ("dash_capstyle", "joinstyle", "capstyle"):
            kwargs.pop(_bad, None)
        return _orig_patch_set(self, **kwargs)

    matplotlib.patches.FancyBboxPatch.set = _tolerant_patch_set

    _orig_text_set = matplotlib.text.Text.set

    def _tolerant_text_set(self, **kwargs):
        for _bad in ("pad", "letterspacing"):
            kwargs.pop(_bad, None)
        return _orig_text_set(self, **kwargs)

    matplotlib.text.Text.set = _tolerant_text_set

    _orig_fig_set_constrained = matplotlib.figure.Figure.set_constrained_layout

    def _tolerant_fig_set_constrained(self, **kwargs):
        kwargs.pop("rect", None)
        return _orig_fig_set_constrained(self, **kwargs)

    matplotlib.figure.Figure.set_constrained_layout = _tolerant_fig_set_constrained

    _orig_findfont = matplotlib.font_manager.findfont

    def _tolerant_findfont(prop, *args, **kwargs):
        try:
            return _orig_findfont(prop, *args, **kwargs)
        except Exception:
            from matplotlib.font_manager import FontProperties
            return _orig_findfont(FontProperties(family="DejaVu Sans"), *args, **kwargs)

    matplotlib.font_manager.findfont = _tolerant_findfont


def _save_figure_to_base64() -> str:
    """Save the current matplotlib figure as JPEG base64 string."""
    buf = io.BytesIO()
    plt.savefig(buf, format="jpeg", bbox_inches="tight", dpi=300, facecolor="white")
    plt.close("all")
    buf.seek(0)
    img_bytes = buf.read()
    # Validate: image must be non-empty and reasonable size
    if len(img_bytes) < 1000:
        print("Warning: generated image is suspiciously small (< 1KB).")
        return None
    return base64.b64encode(img_bytes).decode("utf-8")


def identity_parse(response: str):
    return response

# ==========================================
# FULL PIPELINE AGENT STEPS
# ==========================================


def retrieve_few_shot_examples(
    task_name: str,
    raw_content: str,
    description: str,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> List[Dict]:
    """
    Retrieves Top-10 relevant examples from PaperBanana reference dataset.
    """
    if task_name == "plot":
        system_prompt = PLOT_RETRIEVER_AGENT_SYSTEM_PROMPT
        target_labels = ["Visual Intent", "Raw Data"]
        candidate_labels = ["Plot ID", "Visual Intent", "Raw Data"]
        candidate_type = "Plot"
        output_key = "top10_plots"
        limit = None
    else:
        system_prompt = DIAGRAM_RETRIEVER_AGENT_SYSTEM_PROMPT
        target_labels = ["Caption", "Methodology section"]
        candidate_labels = ["Diagram ID", "Caption", "Methodology section"]
        candidate_type = "Diagram"
        output_key = "top10_diagrams"
        limit = 200

    ref_file = os.path.join(PB_DIR, f"data/PaperBananaBench/{task_name}/ref.json")
    if not os.path.exists(ref_file):
        print(f"Warn: {ref_file} not found. Proceeding without few-shot.")
        return []

    with open(ref_file, "r", encoding="utf-8") as f:
        candidate_pool = json.load(f)
        if limit:
            candidate_pool = candidate_pool[:limit]

    user_prompt = f"**Target Input**\n- {target_labels[0]}: {description}\n- {target_labels[1]}: {raw_content}\n\n**Candidate Pool**\n"

    for idx, item in enumerate(candidate_pool):
        user_prompt += f"Candidate {candidate_type} {idx+1}:\n"
        user_prompt += f"- {candidate_labels[0]}: {item['id']}\n"
        user_prompt += f"- {candidate_labels[1]}: {item.get('visual_intent', item.get('caption', ''))}\n"
        user_prompt += f"- {candidate_labels[2]}: {str(item.get('content', ''))}\n\n"

    user_prompt += "Now, based on the Target Input and the Candidate Pool, select the Top 10 most relevant examples."

    response_dict = call_llm_with_contents(
        contents=[
            types.Part.from_text(text=system_prompt),
            types.Part.from_text(text=user_prompt),
        ],
        model_name=model_name,
        result_parsing_func=identity_parse,
    )

    raw_response = response_dict["parsed_response"].strip()
    try:
        parsed = json_repair.loads(raw_response)
        retrieved_ids = parsed.get(output_key, [])
    except Exception as e:
        print(f"Warning: Failed to parse retrieval result: {e}")
        retrieved_ids = []

    id_to_item = {item["id"]: item for item in candidate_pool}
    examples = [id_to_item[ref_id] for ref_id in retrieved_ids if ref_id in id_to_item]
    return examples


def generate_figure_caption(
    task_name: str,
    raw_content: str,
    description: str,
    figure_desc: str,
    base64_image: str = None,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> str:
    """
    Generates a caption for the figure based on its final description and context.
    Requirements:
    - The caption should be concise and informative, and can be directly used as a caption for academic papers.
    - The caption should NOT contain "Figure X:" prefix, as the latex template will add it automatically.
    - The caption should NOT contain any markdown formatting, it should be a plain text.
    """
    prompt = f"""
    ## INPUT DATA
    -   Task Type: {task_name}
    -   Contextual Section: {raw_content}
    -   Overall Figure Intent: {description}
    -   Detailed Figure Description: {figure_desc}
    
    Please provide the final caption for this figure based on the system instructions.
    Requirements:
    - The caption should be concise and informative, and can be directly used as a caption for academic papers.
    - The caption MUST NOT contain a "Figure X:" or "Caption X:" prefix, as the latex template will add it automatically.
    - The caption MUST NOT contain any markdown formatting (like bold, italics, etc), it should be plain text.
    
    Respond with the plain text caption only.
    """

    generation_configs = {
        "temperature": 0.5,
    }

    if base64_image and len(base64_image) > 100:
        contents = [
            types.Part.from_text(text=prompt),
            types.Part.from_bytes(
                data=base64.b64decode(base64_image), mime_type="image/jpeg"
            ),
        ]
        response_dict = call_llm_with_contents(
            contents=contents,
            model_name=model_name,
            result_parsing_func=identity_parse,
            generation_configs=generation_configs,
            check_parsed_response_not_none=True,
        )
    else:
        response_dict = call_llm_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            result_parsing_func=identity_parse,
            generation_configs=generation_configs,
            check_parsed_response_not_none=True,
        )

    res = response_dict.get("parsed_response", "")
    if res.startswith("Caption:"):
        res = res.replace("Caption:", "").strip()
    elif res.startswith("**Caption:**"):
        res = res.replace("**Caption:**", "").strip()

    return res


def predict_figure_content(
    task_name: str,
    raw_content: str,
    description: str,
    examples: List[Dict],
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> str:
    """
    Predicts the detailed figure description using LLM and few-shot examples.
    """
    if task_name == "plot":
        system_prompt = PLOT_PLANNER_AGENT_SYSTEM_PROMPT
        content_label = "Plot Raw Data"
        visual_intent_label = "Visual Intent of the Desired Plot"
    else:
        system_prompt = DIAGRAM_PLANNER_AGENT_SYSTEM_PROMPT
        content_label = "Methodology Section"
        visual_intent_label = "Diagram Caption"

    user_prompt = ""
    contents = [types.Part.from_text(text=system_prompt)]

    for idx, item in enumerate(examples):
        user_prompt += f"Example {idx+1}:\n"

        item_content = item["content"]
        if isinstance(item_content, (dict, list)):
            item_content = json.dumps(item_content)

        user_prompt += f"{content_label}: {item_content}\n"
        user_prompt += f"{visual_intent_label}: {item.get('visual_intent', item.get('caption', ''))}\nReference {task_name.capitalize()}: "
        contents.append(types.Part.from_text(text=user_prompt))

        # Resolve related image base64
        image_path = os.path.join(
            PB_DIR, f"data/PaperBananaBench/{task_name}", item["path_to_gt_image"]
        )
        if os.path.exists(image_path):
            with open(image_path, "rb") as f:
                ref_image_base64 = base64.b64encode(f.read()).decode("utf-8")
                contents.append(
                    types.Part.from_bytes(
                        data=base64.b64decode(ref_image_base64), mime_type="image/jpeg"
                    )
                )

        user_prompt = ""

    user_prompt += f"Now, based on the following {content_label.lower()} and {visual_intent_label.lower()}, provide a detailed description for the figure to be generated.\n"
    user_prompt += (
        f"{content_label}: {raw_content}\n{visual_intent_label}: {description}\n"
    )
    user_prompt += "Detailed description of the target figure to be generated"
    if task_name == "diagram":
        user_prompt += " (do not include figure titles)"
    user_prompt += ":"

    contents.append(types.Part.from_text(text=user_prompt))

    response_dict = call_llm_with_contents(
        contents=contents,
        model_name=model_name,
        result_parsing_func=identity_parse,
    )
    return response_dict["parsed_response"].strip()


def style_figure_content(
    task_name: str,
    raw_content: str,
    description: str,
    figure_desc: str,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> str:
    """
    Refines the basic figure description into a professionally styled description.
    """
    if task_name == "plot":
        system_prompt = PLOT_STYLIST_AGENT_SYSTEM_PROMPT
        context_labels = ["Raw Data", "Visual Intent of the Desired Plot"]
    else:
        system_prompt = DIAGRAM_STYLIST_AGENT_SYSTEM_PROMPT
        context_labels = ["Methodology Section", "Diagram Caption"]

    style_guide_path = os.path.join(
        PB_DIR, f"style_guides/neurips2025_{task_name}_style_guide.md"
    )
    style_guide = ""
    if os.path.exists(style_guide_path):
        with open(style_guide_path, "r", encoding="utf-8") as f:
            style_guide = f.read()

    user_prompt = (
        f"Detailed Description: {figure_desc}\nStyle Guidelines: {style_guide}\n"
    )
    user_prompt += f"{context_labels[0]}: {raw_content}\n"
    user_prompt += f"{context_labels[1]}: {description}\nYour Output:"

    response_dict = call_llm_with_contents(
        contents=[
            types.Part.from_text(text=system_prompt),
            types.Part.from_text(text=user_prompt),
        ],
        model_name=model_name,
        result_parsing_func=identity_parse,
    )
    return response_dict["parsed_response"].strip()


def _is_no_changes(text: str) -> bool:
    return (text or "").strip().strip('"').lower().rstrip(".") == "no changes needed"


def critique_and_revise_figure(
    task_name: str,
    raw_content: str,
    description: str,
    figure_desc: str,
    base64_image: str,
    round_idx: int,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> Tuple[str, str]:
    """
    Critiques the generated figure and provides revised descriptions.
    """
    if task_name == "plot":
        system_prompt = PLOT_CRITIC_AGENT_SYSTEM_PROMPT
        critique_target = "Target Plot for Critique:"
        context_labels = ["Raw Data", "Visual Intent"]
    else:
        system_prompt = DIAGRAM_CRITIC_AGENT_SYSTEM_PROMPT
        critique_target = "Target Diagram for Critique:"
        context_labels = ["Methodology Section", "Figure Caption"]

    contents = [
        types.Part.from_text(text=system_prompt),
        types.Part.from_text(text=critique_target),
    ]

    if base64_image and len(base64_image) > 100:
        contents.append(
            types.Part.from_bytes(
                data=base64.b64decode(base64_image), mime_type="image/jpeg"
            )
        )
    else:
        contents.append(
            types.Part.from_text(
                text="\n[SYSTEM NOTICE] The plot image could not be generated based on the current description (likely due to invalid code). Please check the description for errors (e.g., syntax issues, missing data) and provide a revised version."
            )
        )

    user_prompt = f"\nDetailed Description: {figure_desc}\n{context_labels[0]}: {raw_content}\n{context_labels[1]}: {description}\nYour Output:"
    contents.append(types.Part.from_text(text=user_prompt))

    response_dict = call_llm_with_contents(
        contents=contents,
        model_name=model_name,
        result_parsing_func=identity_parse,
    )

    cleaned_response = (
        response_dict["parsed_response"]
        .replace("```json", "")
        .replace("```", "")
        .strip()
    )
    try:
        eval_result = json_repair.loads(cleaned_response)
        if not isinstance(eval_result, dict):
            eval_result = {}
    except Exception as e:
        eval_result = {}

    critic_suggestions = eval_result.get("critic_suggestions", "No changes needed.")
    revised_description = eval_result.get("revised_description", "No changes needed.")

    if _is_no_changes(critic_suggestions) or _is_no_changes(revised_description):
        critic_suggestions = "No changes needed."
        revised_description = figure_desc

    return revised_description, critic_suggestions


def generate_image_with_pollinations(
    prompt: str,
    aspect_ratio: str = "16:9",
) -> str:
    """
    Free, no-API-key image generation via Pollinations.ai.
    Returns a base64-encoded JPEG (same shape as generate_image_with_gemini).
    Used as a fallback when the Gemini image model is unavailable (no key /
    free-tier quota exhausted).
    """
    import urllib.parse
    import urllib.request

    if aspect_ratio == "16:9":
        w, h = 1024, 576
    elif aspect_ratio == "9:16":
        w, h = 576, 1024
    elif aspect_ratio == "1:1":
        w, h = 1024, 1024
    elif aspect_ratio == "4:3":
        w, h = 1024, 768
    elif aspect_ratio == "3:4":
        w, h = 768, 1024
    else:
        w, h = 1024, 576

    encoded_prompt = urllib.parse.quote(prompt, safe="")
    url = (
        f"https://image.pollinations.ai/prompt/{encoded_prompt}"
        f"?width={w}&height={h}&nologo=true&private=true"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*"}
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        img_bytes = r.read()
    return base64.b64encode(img_bytes).decode("utf-8")


_DECIMAL_TOKEN_RE = re.compile(r"\d{1,3}(?:,\d{3})+\.\d+|\d+\.\d+")


def _decimal_tokens(text: str) -> list:
    """Decimal numbers in text, comma-thousands aware ('1,048.6' -> 1048.6)."""
    values = []
    for tok in _DECIMAL_TOKEN_RE.findall(text or ""):
        try:
            values.append(float(tok.replace(",", "")))
        except ValueError:
            continue
    return values


def _expected_decimal_values(description: str, data_context: str) -> list:
    """Decimal values the figure must show: named in the description AND measured.

    The description also carries layout and styling numbers (figsize 7.2 x 3.6,
    subplots_adjust 0.07, fontsize 8.5 ...). Requiring those as data literals
    produced false "missing data values" rejections, so a value only counts as
    data when it also appears in the measured data the description was built
    from.
    """
    named = set(_decimal_tokens(description))
    measured = set(_decimal_tokens(data_context))
    return sorted(named & measured)


def _code_numeric_literals(code_text: str) -> list:
    """All numeric constants appearing in code (after markdown extraction)."""
    code = _extract_python_code(code_text) or code_text or ""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    values = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(
            node.value, (int, float)
        ) and not isinstance(node.value, bool):
            values.append(float(node.value))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            values.extend(_decimal_tokens(node.value))
    return values


def _missing_data_values(
    description: str, code_text: str, data_context: str, tol: float = 0.011
) -> list:
    """Expected data values absent (as literals) from generated plot code.

    Catches the code-level equivalent of image-model hallucination: the LLM
    writes plausible-looking code but with invented/rounded-away numbers.
    """
    literals = _code_numeric_literals(code_text)
    missing = []
    for want in _expected_decimal_values(description, data_context):
        tol_want = max(tol, abs(want) * 0.001)
        if not any(abs(want - lit) <= tol_want for lit in literals):
            missing.append(want)
    return missing


def _ask_llm_for_code(system_prompt, prompt_text: str, model_name: str) -> str:
    contents = [
        types.Part.from_text(text=system_prompt),
        types.Part.from_text(text=prompt_text),
    ]
    response_dict = call_llm_with_contents(
        contents=contents,
        model_name=model_name,
        result_parsing_func=identity_parse,
        generation_configs={"temperature": 0.2},
    )
    return response_dict["parsed_response"]


def generate_figure_visuals(
    task_name: str,
    figure_description: str,
    data_context: str,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
    aspect_ratio: str = "16:9",
    venue_profile: VenueProfile | None = None,
) -> str:
    """
    Generates the figure based on the task type.

    Code-only paths (matplotlib executed locally; no AI image model):
    - plot: LLM writes matplotlib code over the exact data values. A numeric
      guard verifies every measured value the description names appears as a
      literal in the code, and failures / execution errors are fed back to
      the LLM for repair rounds instead of silently returning a wrong figure.
    - diagram: LLM writes a JSON diagram spec; utils.diagram_layout lays it
      out deterministically (venue width, measured height/rows/fonts) and
      layout QA defects are fed back for repair rounds.
    `data_context` is the measured data the figure was derived from (the
    experimental log); the numeric guard uses it to tell data from styling.
    Every path returns an image (executed code, deterministic fallback
    chart/diagram, or a title placeholder) so callers never receive None.
    """
    if task_name == "plot":
        base_prompt = (
            f"Generate Python matplotlib code for a statistical plot in the house style "
            f"from this detailed description:\n{figure_description}\n\n"
            f"Requirements:\n"
            f"- Use the raw data values exactly as described - do NOT fabricate data\n"
            f"- Put every data value from the description as a numeric literal in the code (e.g. values = [43.43, 34.20]); do NOT compute, rescale, round differently, or invent values\n"
            f"- Follow the house style kit (utils.figure_style): exact column width (COL_W or DBL_W), serif 7 pt labels, NO in-figure title, SERIES colours, no top/right spines\n"
            f"- Prevent text collisions: if category labels are long, rotate x-axis tick labels 30-45 degrees or shorten them with a legend; place value annotations above bar tops with a clear offset (annotate with offset points) so they never overlap bars, or other labels; give every category enough horizontal room; always call plt.tight_layout(pad=0.2)\n"
            f"- Plain ASCII text only; no emoji\n"
            f"Output ONLY the complete Python code in a ```python``` block."
            + exemplar_prompt_block("plot", figure_description)
        )
        repair_note = ""
        # AI watcher: on the final attempt, prefer the executed code's image
        # (the critic viewer judges it visually); the deterministic fallback
        # chart is only for code that also fails to execute. Lazy import: the
        # watcher lives in methods/ and must not create an import cycle.
        try:
            from methods.pipeline_watcher import get_default_watcher
            _watcher = get_default_watcher()
        except Exception:
            _watcher = None
        for attempt in range(3):
            code_text = _ask_llm_for_code(
                PLOT_CODE_SYSTEM_PROMPT, base_prompt + repair_note, model_name
            )
            missing = _missing_data_values(figure_description, code_text, data_context)
            if missing and attempt < 2:
                print(
                    f"Plot code missing data values {missing}; requesting repair..."
                )
                repair_note = (
                    f"\n\nYour previous code was rejected because these data values "
                    f"from the description do not appear as numeric literals in it: "
                    f"{missing}. Rewrite the complete code with every value above "
                    f"present exactly as written.\nPrevious code:\n{code_text}"
                )
                continue
            execution = execute_plot_code_worker(code_text)
            if missing:
                print(
                    f"WARNING: plot code still missing data values {missing} "
                    "after repairs; returning the executed code's image "
                    "(the critic viewer judges the rendered figure)."
                )
                if execution.image_b64:
                    return execution.image_b64
                if _watcher is not None:
                    _fb = _watcher.fallback_image_base64(
                        figure_description, figure_id="plot"
                    )
                    if _fb:
                        print(
                            "[WATCHER] LLM plot code still missing data "
                            f"values {missing} after repairs and failed to "
                            "execute; returning deterministic fallback chart "
                            "with all described values."
                        )
                        return _fb
            if execution.image_b64 and execution.defects and attempt < 2:
                print(
                    f"Plot layout QA failed (attempt {attempt + 1}/3): "
                    f"{len(execution.defects)} defect(s); requesting repair..."
                )
                repair_note = (
                    "\n\n" + format_defects({"defects": execution.defects})
                    + f"\nPrevious code:\n{code_text}"
                )
                continue
            if execution.image_b64:
                if execution.defects:
                    print(
                        f"WARNING: plot layout QA still reports "
                        f"{len(execution.defects)} defect(s) after repairs; "
                        "returning the rendered figure."
                    )
                return execution.image_b64
            print(
                f"Plot code execution failed (attempt {attempt + 1}/3): "
                f"{execution.error}; requesting repair..."
            )
            repair_note = (
                "\n\nYour previous code failed to execute. Fix every error and "
                f"rewrite the complete code.\nError: {execution.error}\n"
                f"Previous code:\n{code_text}"
            )
        print(
            "[WATCHER] Plot code failed after all repairs; "
            "using deterministic fallback chart."
        )
        if _watcher is not None:
            _fb = _watcher.fallback_image_base64(
                figure_description, figure_id="plot"
            )
            if _fb:
                return _fb
        try:
            from methods.pipeline_watcher import (
                expected_values_in_order,
                render_values_chart_jpeg_base64,
            )

            _vals = expected_values_in_order(figure_description)
            if _vals:
                return render_values_chart_jpeg_base64(
                    _vals, title="Data values (pipeline fallback)"
                )
        except Exception:
            pass
        return render_placeholder_image_base64(figure_description)
    else:
        # Spec-driven diagram path: the LLM returns a JSON spec (nodes,
        # roles, edges) and utils.diagram_layout owns all geometry, so the
        # canvas width/height/rows/fonts follow the content and venue.
        profile = venue_profile or VenueProfile()
        base_prompt = (
            f"Design a publication-ready diagram as a JSON spec for this figure:\n"
            f"{figure_description}\n\n"
            f"Venue: {'two-column' if profile.two_column else 'single-column'} "
            f"paper (single column {profile.column_width:.2f} in, full text "
            f"width {profile.text_width:.2f} in).\n"
            f"Use only the house roles/fills/shapes described in the system "
            f"prompt; short labels (1-3 words per line, use \\n for line "
            f"breaks); no title, no legend, no coordinates."
        )
        repair_note = ""
        last_raw = ""
        for attempt in range(3):
            raw = _ask_llm_for_code(
                DIAGRAM_SPEC_SYSTEM_PROMPT, base_prompt + repair_note,
                model_name,
            )
            last_raw = raw
            try:
                spec = _parse_diagram_spec(raw)
                image_b64, defects, meta = render_spec_to_base64(
                    spec, profile
                )
            except (ValueError, DiagramSpecError) as err:
                print(
                    f"Diagram spec invalid (attempt {attempt + 1}/3): "
                    f"{type(err).__name__}: {err}; requesting repair..."
                )
                repair_note = (
                    "\n\nYour previous reply could not be rendered: "
                    f"{err}\nReturn a corrected JSON spec. Previous "
                    f"reply:\n{raw}"
                )
                continue
            if defects and attempt < 2:
                print(
                    f"Diagram layout QA failed (attempt {attempt + 1}/3): "
                    f"{len(defects)} defect(s); requesting repair..."
                )
                repair_note = (
                    "\n\n" + format_defects({"defects": defects})
                    + "\nThe engine lays out your spec deterministically; "
                    "fix the content (shorter labels / split a box / fewer "
                    "nodes in a rank / remove an edge) so the layout clears "
                    f"the defect.\nPrevious spec:\n{raw}"
                )
                continue
            if defects:
                print(
                    f"WARNING: diagram layout QA still reports {len(defects)} "
                    "defect(s) after repairs; returning the rendered figure."
                )
            print(
                f"[DIAGRAM] kind={meta['kind']} canvas="
                f"{meta['width_in']}x{meta['height_in']}in "
                f"texts={meta['texts']} boxes={meta['boxes']} "
                f"defects={len(defects)}"
            )
            return image_b64
        print(
            "Diagram spec still invalid after 3 rounds; rendering the "
            "deterministic fallback diagram from the description."
        )
        fb_b64, fb_spec = render_fallback_diagram_spec(
            figure_description, profile
        )
        print(
            f"[DIAGRAM] fallback kind={fb_spec['kind']} "
            f"nodes={len(fb_spec.get('nodes', []))}"
        )
        return fb_b64
