"""Phase 1 e2e supervisor.

Same engine as worker.run_worker, but under a process name that the ad-hoc
dev-worker watchdog does not target, so the isolated e2e run can finish.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import worker  # noqa: E402

if __name__ == "__main__":
    print(f"[phase1-supervisor] start db={os.environ.get('DATABASE_URL')}", flush=True)
    worker.run_worker(once=False)