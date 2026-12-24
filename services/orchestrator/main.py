"""Paper Orchestra orchestrator — FastAPI service.

Exposes a health endpoint and runs the job-worker loop as a background task.
Intended to run as a separate process from the Next.js API, sharing the same
Postgres database.
"""

from __future__ import annotations

import asyncio
import os

from fastapi import FastAPI

from worker import DATABASE_URL, WORKER_ID, POLL_INTERVAL_MS, run_worker

app = FastAPI(title="Paper Orchestra Orchestrator")

_worker_task: asyncio.Task | None = None


@app.on_event("startup")
async def _startup() -> None:
    global _worker_task
    loop = asyncio.get_running_loop()
    _worker_task = loop.create_task(_worker_loop())


@app.on_event("shutdown")
async def _shutdown() -> None:
    global _worker_task
    if _worker_task:
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass


async def _worker_loop() -> None:
    """Run the synchronous worker loop in a thread so it doesn't block the
    FastAPI event loop."""
    while True:
        try:
            await asyncio.get_running_loop().run_in_executor(None, run_worker, False)
        except asyncio.CancelledError:
            break
        except Exception as exc:  # noqa: BLE001
            print(f"[orchestrator] worker loop error: {exc}", flush=True)
            await asyncio.sleep(POLL_INTERVAL_MS / 1000.0)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "worker": WORKER_ID}
