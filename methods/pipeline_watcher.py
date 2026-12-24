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

"""AI pipeline watcher: supervises a paper-generation run and repairs the
failures it observes.

Two jobs, one component:

1. In-process repair partner for plot generation
   (``utils.paper_banana_utils.generate_figure_visuals``). When LLM-written
   plotting code is rejected because required data values never appear as
   literals (``Plot code missing data values [...]``), the watcher records a
   structured incident and, once the LLM repair rounds are exhausted, renders
   a *deterministic* fallback chart from the description's own values instead
   of letting wrong-data code execute anyway.

2. Log tailer for the whole run (``LogTailWatcher``). When the CLI runs with
   ``--verbose`` (output teed to ``<output_dir>/run.log``), the watcher tails
   that log, classifies incidents (plot-data failures, code execution
   failures, critic rejections, arXiv/NVIDIA/IEEE rate limits, LaTeX errors,
   tracebacks), appends them to ``<output_dir>/watcher_incidents.jsonl``, and
   for missing-data incidents writes a data-correct fallback chart into
   ``<output_dir>/watcher_repairs/`` so the repair artifact exists even if
   the in-process fix did not fire.

The watcher never raises into the pipeline: every public method swallows its
own failures (logging to stderr) so supervision can never crash a run.
"""

import base64
import hashlib
import io
import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


def expected_values_in_order(text: str) -> List[float]:
    """Decimal data values named in ``text``, in order of first appearance."""
    if not text:
        return []
    seen = set()
    values = []
    for x in re.findall(r"\d{1,3}(?:,\d{3})+\.\d+|\d+\.\d+", text):
        v = float(x.replace(",", ""))
        if v not in seen:
            seen.add(v)
            values.append(v)
    return values


@dataclass
class WatchIncident:
    ts: float
    category: str
    severity: str
    message: str
    context: Dict = field(default_factory=dict)
    action: str = "logged"
    result: str = ""


# (category, severity, regex) — matched in order, first hit wins per line.
_LOG_RULES = [
    ("plot_still_missing_data", "high",
     re.compile(r"WARNING: plot code still missing data values \[([^\]]+)\]")),
    ("plot_missing_data", "warning",
     re.compile(r"Plot code missing data values \[([^\]]+)\]")),
    ("plot_code_execution_failed", "warning",
     re.compile(r"Plot code execution failed")),
    ("diagram_code_execution_failed", "warning",
     re.compile(r"Diagram code execution failed")),
    ("critic_changes_needed", "info",
     re.compile(r"Critic round \d+: Changes needed")),
    ("arxiv_rate_limited", "warning",
     re.compile(r"arXiv HTTP (429|503); backing off")),
    ("arxiv_disabled", "info",
     re.compile(r"arXiv disabled for")),
    ("arxiv_http_error", "warning",
     re.compile(r"arXiv (HTTP \d+|Error:)")),
    ("llm_rate_limited", "warning",
     re.compile(r"(API call .*failed.*429|Error code: 429)")),
    ("ieee_rate_limited", "warning",
     re.compile(r"IEEE HTTP (596|429|503)")),
    ("latex_error", "high",
     re.compile(r"! (Undefined|LaTeX Error|Package .* Error|Emergency stop)")),
    ("traceback", "high",
     re.compile(r"Traceback \(most recent call last\)")),
]


def _parse_values_group(group: str) -> List[float]:
    values = []
    for tok in group.split(","):
        tok = tok.strip()
        try:
            values.append(float(tok))
        except ValueError:
            continue
    return values


def render_values_chart_png(values: List[float], title: str = "Data values") -> bytes:
    """Deterministic bar/line chart of ``values`` (appearance order). PNG bytes."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not values:
        raise ValueError("no values to plot")
    fig, ax = plt.subplots(figsize=(8, 4), dpi=200)
    x = list(range(1, len(values) + 1))
    if len(values) <= 40:
        bars = ax.bar(x, values, color="#1E3A8A", edgecolor="#111827", linewidth=0.6)
        for rect, v in zip(bars, values):
            ax.annotate(
                f"{v:g}", (rect.get_x() + rect.get_width() / 2, rect.get_height()),
                ha="center", va="bottom", fontsize=7,
            )
        ax.set_xlabel("value index (in description order)")
    else:
        ax.plot(x, values, marker="o", markersize=3, color="#1E3A8A")
        ax.set_xlabel("value index (in description order)")
    ax.set_ylabel("value")
    ax.set_title(title)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def render_values_chart_jpeg_base64(values: List[float], title: str = "Data values") -> str:
    """Same deterministic chart as JPEG base64 (matches the plot worker)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not values:
        raise ValueError("no values to plot")
    fig, ax = plt.subplots(figsize=(8, 4), dpi=300)
    x = list(range(1, len(values) + 1))
    colors = "#1E3A8A"
    if len(values) <= 40:
        bars = ax.bar(x, values, color=colors, edgecolor="#111827", linewidth=0.6)
        for rect, v in zip(bars, values):
            ax.annotate(
                f"{v:g}", (rect.get_x() + rect.get_width() / 2, rect.get_height()),
                ha="center", va="bottom", fontsize=7,
            )
        ax.set_xlabel("value index (in description order)")
    else:
        ax.plot(x, values, marker="o", markersize=3, color=colors)
        ax.set_xlabel("value index (in description order)")
    ax.set_ylabel("value")
    ax.set_title(title)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="jpeg", bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


class PipelineWatcher:
    """Records incidents and repairs plot-data failures deterministically."""

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = base_dir
        self._lock = threading.Lock()
        self.counters: Dict[str, int] = {}
        self.incidents: List[WatchIncident] = []
        self._fallback_done_for: set = set()

    # -- recording ---------------------------------------------------------

    def record(self, category, message, context=None, action="logged",
               result="", severity="warning") -> WatchIncident:
        incident = WatchIncident(
            ts=time.time(), category=category, severity=severity,
            message=str(message), context=dict(context or {}),
            action=action, result=str(result),
        )
        with self._lock:
            self.counters[category] = self.counters.get(category, 0) + 1
            self.incidents.append(incident)
            if self.base_dir:
                try:
                    os.makedirs(self.base_dir, exist_ok=True)
                    path = os.path.join(self.base_dir, "watcher_incidents.jsonl")
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(asdict(incident)) + "\n")
                except Exception:
                    pass
        # Console line goes into run.log under --verbose. Deliberately avoids
        # echoing raw bracketed value lists so the log tailer cannot re-match
        # its own output (tailer also skips [WATCHER] lines defensively).
        try:
            print(
                f"[WATCHER][{severity}] {category} action={action} "
                f"result={result} :: {str(message)[:160]}"
            )
        except Exception:
            pass
        return incident

    # -- in-process plot repair --------------------------------------------

    def note_missing_values(self, figure_id: str, missing: List[float],
                            attempt: int) -> WatchIncident:
        return self.record(
            "plot_missing_data",
            f"figure={figure_id} attempt={attempt} missing_count={len(missing)}",
            context={"figure_id": figure_id, "missing_values": list(missing),
                     "attempt": attempt},
            action="llm_repair_requested" if attempt < 2 else "repairs_exhausted",
        )

    def fallback_image_base64(self, description: str,
                              figure_id: str = "plot") -> Optional[str]:
        """Deterministic JPEG chart from every decimal value in the description.

        Used when LLM plot code still misses required values after repair
        rounds: guarantees the returned figure encodes the described data.
        """
        try:
            values = expected_values_in_order(description)
            if not values:
                return None
            img = render_values_chart_jpeg_base64(
                values, title=f"Data values (watcher fallback: {figure_id})"
            )
            self.record(
                "plot_fallback_rendered",
                f"figure={figure_id} values={len(values)}",
                context={"figure_id": figure_id, "values": values},
                action="deterministic_fallback",
                result=f"{len(values)} values plotted",
                severity="info",
            )
            return img
        except Exception as e:
            self.record(
                "plot_fallback_failed", f"figure={figure_id}: {e}",
                context={"figure_id": figure_id}, action="fallback_failed",
                result=type(e).__name__,
            )
            return None

    # -- log supervision ----------------------------------------------------

    def observe_log_line(self, line: str) -> Optional[WatchIncident]:
        if not line or line.lstrip().startswith("[WATCHER]"):
            return None
        for category, severity, pattern in _LOG_RULES:
            m = pattern.search(line)
            if not m:
                continue
            context = {"line": line.strip()[:300]}
            action, result = "logged", ""
            if category in ("plot_missing_data", "plot_still_missing_data"):
                values = _parse_values_group(m.group(1))
                context["missing_values"] = values
                action, result = self._maybe_write_fallback_artifact(values)
            elif category == "plot_code_execution_failed":
                action = "llm_repair_in_pipeline"
            elif category in ("arxiv_rate_limited", "llm_rate_limited",
                              "ieee_rate_limited"):
                action = "backoff_engaged"
            elif category == "arxiv_disabled":
                action = "circuit_breaker_engaged"
            elif category == "critic_changes_needed":
                action = "critic_regeneration_in_pipeline"
            return self.record(category, line.strip()[:200], context=context,
                               action=action, result=result, severity=severity)
        return None

    def _maybe_write_fallback_artifact(self, values: List[float]):
        """Write a data-correct chart for a missing-values incident (once per
        distinct value set). Returns (action, result_path)."""
        if not self.base_dir or not values:
            return "logged", ""
        key = hashlib.sha256(
            ",".join(f"{v:g}" for v in values).encode()
        ).hexdigest()[:12]
        with self._lock:
            if key in self._fallback_done_for:
                return "fallback_already_written", key
            self._fallback_done_for.add(key)
        try:
            repairs_dir = os.path.join(self.base_dir, "watcher_repairs")
            os.makedirs(repairs_dir, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            path = os.path.join(repairs_dir, f"plot_missing_{stamp}_{key}.png")
            with open(path, "wb") as f:
                f.write(render_values_chart_png(
                    values, title="Missing data values (watcher fallback)"
                ))
            return "deterministic_fallback_written", path
        except Exception as e:
            return "fallback_failed", type(e).__name__


class LogTailWatcher(threading.Thread):
    """Daemon thread tailing ``run.log`` and feeding lines to a watcher."""

    def __init__(self, log_path: str, watcher: PipelineWatcher,
                 poll_interval: float = 1.0):
        super().__init__(daemon=True, name="pipeline-watcher")
        self.log_path = log_path
        self.watcher = watcher
        self.poll_interval = poll_interval
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()

    def run(self):
        # Wait for the log file to appear (--verbose tee creates it early).
        while not self._stop_event.is_set() and not os.path.exists(self.log_path):
            self._stop_event.wait(self.poll_interval)
        if self._stop_event.is_set():
            return
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                f.seek(0, os.SEEK_END)
                while not self._stop_event.is_set():
                    line = f.readline()
                    if not line:
                        self._stop_event.wait(self.poll_interval)
                        continue
                    try:
                        self.watcher.observe_log_line(line)
                    except Exception:
                        pass
        except Exception:
            return


# -- process-wide default watcher (set by the CLI when --watchdog/verbose) --

_DEFAULT_WATCHER: Optional[PipelineWatcher] = None
_DEFAULT_LOCK = threading.Lock()


def set_default_watcher(watcher: Optional[PipelineWatcher]) -> None:
    global _DEFAULT_WATCHER
    with _DEFAULT_LOCK:
        _DEFAULT_WATCHER = watcher


def get_default_watcher() -> PipelineWatcher:
    global _DEFAULT_WATCHER
    with _DEFAULT_LOCK:
        if _DEFAULT_WATCHER is None:
            base = os.environ.get("PAPER_WATCHER_BASE_DIR") or None
            _DEFAULT_WATCHER = PipelineWatcher(base_dir=base)
        return _DEFAULT_WATCHER
