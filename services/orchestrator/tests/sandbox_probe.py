"""Amendment 4b probe: what can a process launched *as the pipeline* touch?

It is started with the worker's allowlisted child environment and with a
per-run directory as its cwd, then tries to (1) read a different run's
directory and (2) read the repo `.env`. It prints exactly what the OS allows.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import worker  # noqa: E402

CHILD = r"""
import os, sys
other_dir, env_path = sys.argv[1], sys.argv[2]
print("cwd:", os.getcwd())
print("BYOK_ENCRYPTION_KEY in env:", "BYOK_ENCRYPTION_KEY" in os.environ)
print("DATABASE_URL in env:", "DATABASE_URL" in os.environ)
print("NVIDIA_API_KEY in env:", "NVIDIA_API_KEY" in os.environ)
print("PAPER_LLM_API_KEY present:", bool(os.environ.get("PAPER_LLM_API_KEY")))

try:
    names = os.listdir(other_dir)
    print("LIST other run dir: ALLOWED ->", names)
    with open(os.path.join(other_dir, "secret.txt"), "r", encoding="utf-8") as f:
        print("READ other run secret: ALLOWED ->", f.read().strip())
except Exception as e:
    print("OTHER RUN DENIED:", type(e).__name__, e)

try:
    with open(env_path, "r", encoding="utf-8") as f:
        head = f.readline().strip().split("=")[0]
    print("READ repo .env: ALLOWED -> first key name:", head)
except Exception as e:
    print("REPO .ENV DENIED:", type(e).__name__, e)
"""


def main() -> None:
    runs = os.path.join(worker.REPO_ROOT, "runs")
    other = os.path.join(runs, "_probe_other_run")
    mine = os.path.join(runs, "_probe_my_run")
    os.makedirs(other, exist_ok=True)
    os.makedirs(mine, exist_ok=True)
    with open(os.path.join(other, "secret.txt"), "w", encoding="utf-8") as f:
        f.write("RUN-A-SECRET\n")

    prepared = worker.PreparedRun(
        run_id="probe",
        user_id="probe",
        provider="nvidia",
        model="x",
        base_url="https://example.invalid/v1",
        api_key="sk-probe-key",
        raw_dir=mine,
        template_dir=mine,
        idea_filename="idea_sparse.md",
        experimental_log_filename="experimental_log.md",
    )
    env = worker.build_child_env(prepared)
    env_path = os.path.join(worker.REPO_ROOT, ".env")

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(CHILD)
        child_script = f.name

    proc = subprocess.run(
        [sys.executable, child_script, other, env_path],
        cwd=mine,
        env=env,
        capture_output=True,
        text=True,
    )
    print(proc.stdout)
    if proc.stderr:
        print("stderr:", proc.stderr)


if __name__ == "__main__":
    main()