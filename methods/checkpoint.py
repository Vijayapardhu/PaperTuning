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

"""Crash-safe checkpoint / resume helpers shared by both pipeline writers.

A checkpoint is a compact JSON file written next to a run's output so a failed
or interrupted run can continue from its last completed step instead of
restarting from the Outline. Both `paper_writer.py` (no plotting) and
`paper_writer_with_plotting.py` use this module, so they record and skip steps
identically.

Shape::

    {
      "sid": <session id>,        # output dir basename
      "s":   <start ts>,
      "u":   <last update ts>,
      "last": <label>,           # liveness only (drives the worker stall detector)
      "steps": {
        "<name>": {
          "ok": 1,
          "t": <seconds>,
          "inputs": <fingerprint sha256>,          # inputs + provider + version
          "outputs": [{"path": ..., "sha256": ...}], # recorded output files
          ...
        },
      },
      "draft": <str>,            # latest raw_draft_paper.tex content, if any
      "original": <str>,         # paper_original.tex content, if any
    }

`step_done` is True only for a step recorded with a truthy `ok`, so a step
recorded as failed is retried on resume.

A step is skipped only when ALL of these hold:
  * it was recorded ok,
  * its recorded `inputs` fingerprint equals the current fingerprint (provider,
    model names, prompt/code version, and all input file contents),
  * every recorded output file still exists and its sha256 matches the
    recorded hash,
  * every path in `requires` still exists.

Steps recorded before fingerprints existed (no `inputs` key) never match —
they re-run on resume.
"""

from __future__ import annotations

import hashlib
import json
import os
import os.path as osp
import time

CHECKPOINT_FILE = "checkpoint.json"

# Bump this whenever prompts, gates, or the writer code change so that
# previously-recorded steps are never reused against a different pipeline.
PIPELINE_VERSION = 2


def checkpoint_path(base_dir: str) -> str:
    return osp.join(base_dir, CHECKPOINT_FILE)


def load_checkpoint(base_dir: str) -> dict:
    """Read the checkpoint for `base_dir`, or return a fresh empty one."""
    p = checkpoint_path(base_dir)
    if osp.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                state = json.load(f)
            if not isinstance(state, dict):
                state = {}
            state.setdefault("sid", osp.basename(osp.abspath(base_dir)))
            if not isinstance(state.get("steps"), dict):
                state["steps"] = {}
            return state
        except (json.JSONDecodeError, OSError):
            pass
    return {"sid": osp.basename(osp.abspath(base_dir)), "s": time.time(), "steps": {}}


def save_checkpoint(base_dir: str, state: dict) -> None:
    """Atomically persist `state` (temp file + rename), so a crash mid-write
    never leaves a truncated checkpoint behind."""
    state.setdefault("sid", osp.basename(osp.abspath(base_dir)))
    if not isinstance(state.get("steps"), dict):
        state["steps"] = {}
    state["u"] = time.time()
    p = checkpoint_path(base_dir)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)  # compact (no indent)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)  # atomic rename — crash-safe


def _sha256_file(path: str | None) -> str | None:
    """sha256 of a file's bytes, or None when the file does not exist or cannot
    be read (e.g. a dummy path in tests). Never raises."""
    if not path:
        return None
    try:
        if not osp.exists(path):
            return None
    except OSError:
        return None
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def inputs_fingerprint(payload: dict) -> str:
    """A stable hash of everything a step's result depends on.

    The payload must contain only stable values: file *contents* (never paths),
    model names, provider id, the pipeline version, and thresholds. It must NOT
    contain run ids, timestamps, absolute paths, or secrets (API keys) — those
    would either prevent skipping ever (unstable) or leak a key into the hash.
    """
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def step_fingerprint(base_fields: dict, prev_outputs: list[str] | None = None):
    """Combine base input fields with hashes of the previous step's outputs.

    Returns (fingerprint_sha256, fields_dict). Chaining previous-step output
    hashes means a rerun upstream invalidates every downstream step: if the
    outline changes, literature's fingerprint changes, then section writing's,
    then refinement's, then compile's.

    Returns the fields dict so callers can log exactly what was hashed.
    """
    fields = dict(base_fields)
    if prev_outputs:
        fields["prev_outputs"] = {p: _sha256_file(p) for p in prev_outputs}
    return inputs_fingerprint(fields), fields


def step_done(
    checkpoint: dict, step_name: str, requires=None, fingerprint: str | None = None
) -> bool:
    """True when the step was recorded ok, its inputs match, and (when a
    fingerprint is supplied) its recorded outputs still exist and match their
    recorded hashes.

    Passing `requires` additionally checks those paths exist.
    Passing `fingerprint` requires the recorded inputs to equal the current
    fingerprint; a mismatch (or a legacy entry with no `inputs`) means the
    step re-runs.
    """
    info = (checkpoint.get("steps") or {}).get(step_name) or {}
    if not info.get("ok"):
        return False
    if fingerprint is None:
        # Legacy call site (no fingerprint): only ok + requires matter.
        for path in requires or ():
            if not osp.exists(path):
                return False
        return True
    # Legacy steps (recorded before fingerprints existed) must rerun.
    if "inputs" not in info:
        return False
    if info.get("inputs") != fingerprint:
        return False
    # Every recorded output file must still exist with the same bytes.
    for out in (info.get("outputs") or []):
        path = out["path"] if isinstance(out, dict) else out
        if not osp.exists(path):
            return False
        if isinstance(out, dict) and out.get("sha256") is not None:
            if _sha256_file(path) != out["sha256"]:
                return False
    for path in requires or ():
        if not osp.exists(path):
            return False
    return True


def completed_steps(checkpoint: dict) -> set[str]:
    """Names of every step recorded as ok (does not check output paths)."""
    steps = checkpoint.get("steps") or {}
    return {name for name, info in steps.items() if info.get("ok")}


def record_step(
    checkpoint: dict,
    base_dir: str,
    step_name: str,
    started: float,
    outputs=None,
    ok: bool = True,
    extra: dict | None = None,
    fingerprint: str | None = None,
) -> None:
    """Record a completed step (duration + output paths + hashes) and persist
    it."""
    if not isinstance(checkpoint.get("steps"), dict):
        checkpoint["steps"] = {}
    entry = {
        "ok": 1 if ok else 0,
        "t": round(time.time() - started, 2),
    }
    if fingerprint is not None:
        entry["inputs"] = fingerprint
    if outputs:
        entry["outputs"] = [{"path": p, "sha256": _sha256_file(p)} for p in outputs]
    if extra:
        entry.update(extra)
    checkpoint["steps"][step_name] = entry
    save_checkpoint(base_dir, checkpoint)


def saved_draft(checkpoint: dict):
    """Latest `raw_draft_paper.tex` content, or None.

    A writer records it as ``record_step(..., extra={"draft": ...})``, which
    lands in ``steps.section_writing.draft``; older checkpoints used a top-level
    ``draft`` or ``steps.section_writing.tex``. All three are accepted so a
    reader and a writer built at different times still agree.
    """
    top = checkpoint.get("draft")
    if isinstance(top, str) and top:
        return top
    entry = (checkpoint.get("steps") or {}).get("section_writing") or {}
    for key in ("draft", "tex"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def touch(base_dir: str, label: str) -> None:
    """Mark liveness (`last`/`u`) without disturbing recorded steps.

    Used by the pipeline and the worker's stall detector; additive only.
    """
    state = load_checkpoint(base_dir)
    state["last"] = label
    save_checkpoint(base_dir, state)
