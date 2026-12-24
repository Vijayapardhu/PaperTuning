"""Single event-emission seam for the pipeline.

Pipeline code calls ``emit(step, type, message, data)`` at each meaningful
stage. Each event is written as a single ``EVENT:<json>`` line on stdout, which
the orchestrator worker parses and inserts into ``run_events`` (with its job's
fencing token) and mirrors into ``run_logs`` (redacted, size-capped).

The child process has no database access (see services/orchestrator/worker.py's
allowlisted child env), so stdout is the only channel back to the worker.
"""

from __future__ import annotations

import json
import sys
from typing import Any


def emit(
    step: str | None,
    type: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> None:
    """Write one structured event to stdout for the worker to ingest.

    `step` is the pipeline stage (outline, literature, section_writing, compile,
    ...), `type` is the event family (run, outline, literature, paper, section,
    check, plot, figure, gate, artifact), `message` is plain English for end
    users, and `data` is a small structured payload. Nothing secret is ever
    included.
    """
    event = {
        "step": step,
        "type": type,
        "message": message,
        "data": data or {},
    }
    print(f"EVENT:{json.dumps(event)}", flush=True)


def _parse_event(line: str) -> dict[str, Any] | None:
    """Parse an ``EVENT:...`` line from the pipeline stdout, or None."""
    if not line.startswith("EVENT:"):
        return None
    body = line[len("EVENT:"):].strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Emit a test event to stdout")
    parser.add_argument("--step", default="demo")
    parser.add_argument("--type", default="run")
    parser.add_argument("--message", default="hello")
    args = parser.parse_args()
    emit(args.step, args.type, args.message, {"demo": True})
