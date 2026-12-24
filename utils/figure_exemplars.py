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

"""Local house-style figure exemplars (code that passes the layout QA gate).

The code writer is shown the closest exemplar for its task kind so it copies
the kit's idioms (exact column canvas, ``box`` with auto-fitted text, arrow
helpers, ``save`` to PDF) instead of re-deriving layout decisions. Selection
is deterministic keyword overlap -- no LLM, no network, no PaperBanana data
directory required.
"""

from __future__ import annotations

import json
import os.path as osp
import re

_DIR = osp.join(osp.dirname(osp.dirname(osp.abspath(__file__))), "assets", "figure_exemplars")
_MANIFEST = osp.join(_DIR, "manifest.json")


def load_exemplars() -> list[dict]:
    if not osp.exists(_MANIFEST):
        return []
    with open(_MANIFEST, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for item in data.get("exemplars", []):
        code_path = osp.join(_DIR, item["file"])
        if not osp.exists(code_path):
            continue
        with open(code_path, "r", encoding="utf-8") as f:
            code = f.read()
        out.append({**item, "code": code})
    return out


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", (text or "").lower()))


def select_exemplars(kind: str, description: str, k: int = 1) -> list[dict]:
    """Best exemplar(s) of ``kind`` for ``description`` (keyword overlap)."""
    items = [e for e in load_exemplars() if e.get("kind") == kind]
    if not items:
        return []
    query = _tokens(description)
    scored = []
    for idx, item in enumerate(items):
        kw = set(item.get("keywords", []))
        score = len(query & kw) + 0.5 * len(query & _tokens(item.get("title", "")))
        scored.append((-score, idx, item))
    scored.sort(key=lambda row: (row[0], row[1]))
    best_score = -scored[0][0]
    chosen = [scored[0][2]]
    for neg_score, _, item in scored[1:]:
        if len(chosen) >= k or -neg_score < best_score or best_score == 0:
            break
        chosen.append(item)
    return chosen


def exemplar_prompt_block(kind: str, description: str, max_chars: int = 5000) -> str:
    """Prompt section with the closest exemplar's code, or '' if none."""
    items = select_exemplars(kind, description, k=1)
    if not items:
        return ""
    e = items[0]
    code = e["code"]
    if len(code) > max_chars:
        code = code[:max_chars].rstrip() + "\n# ... (truncated)"
    return (
        "\n\nHOUSE-STYLE REFERENCE (an exemplar that passed the layout QA gate; "
        f"copy its kit usage, sizing and restraint -- not its labels/data):\n"
        f"# exemplar: {e['id']} ({e['width']} column) - {e['title']}\n"
        f"```python\n{code.strip()}\n```"
    )
