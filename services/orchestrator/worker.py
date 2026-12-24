"""Paper Orchestra orchestrator worker.

Claims jobs from the Postgres queue (FOR UPDATE SKIP LOCKED) and runs
paper_writing_cli.py as a supervised subprocess.

Phase 1 guarantees:
  * the subprocess gets an *allowlisted* environment — no master key, no DB URL,
    no server-owned LLM key — and the user's decrypted BYOK key only, via
    PAPER_LLM_API_KEY;
  * the job lease is renewed by a heartbeat thread; if renewal fails the whole
    child process tree is killed and the worker stops writing;
  * a stall detector kills a run that makes no progress for STALL_MINUTES and a
    hard ceiling kills a run that exceeds MAX_RUN_HOURS;
  * a run is "succeeded" only when the CLI exits 0, final_paper.pdf exists and is
    non-empty, and the artifacts are registered in the database.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

# ---------------------------------------------------------------------------
# Checkpoint helpers — resume support for crashed runs
# ---------------------------------------------------------------------------

CHECKPOINT_STEPS = (
    "outline",
    "literature",
    "plotting",
    "section_writing",
    "plagiarism_check",
    "content_refinement",
    "compile",
)


def read_checkpoint(run_dir: str) -> dict[str, Any]:
    """Read checkpoint.json from a run's output directory.

    Returns the parsed checkpoint dict, or an empty dict if none exists.
    """
    cp_path = os.path.join(run_dir, "output", "checkpoint.json")
    try:
        with open(cp_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def completed_steps(checkpoint: dict[str, Any]) -> set[str]:
    """Return the set of step names already completed in a checkpoint."""
    steps = checkpoint.get("steps", {}) if checkpoint else {}
    return {name for name, info in steps.items() if info.get("ok")}


def last_step(checkpoint: dict[str, Any]) -> str | None:
    """Return the last completed step name, or None."""
    steps = checkpoint.get("steps", {}) if checkpoint else {}
    if not steps:
        return None
    # Steps are recorded in order; return the last one inserted.
    return list(steps.keys())[-1]


def atomic_write_json(path: str, data: dict[str, Any]) -> None:
    """Atomically write JSON to path via temp file + rename (crash-safe)."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgres://postgres@127.0.0.1:5432/paper_orchestra_dev"
)
CLI_PATH = os.environ.get("PAPER_CLI_PATH", "paper_writing_cli.py")
WORKER_ID = os.environ.get("WORKER_ID", f"worker-{os.getpid()}")
LEASE_MS = int(os.environ.get("LEASE_MS", "60000"))
POLL_INTERVAL_MS = int(os.environ.get("POLL_INTERVAL_MS", "2000"))

HEARTBEAT_SECONDS = float(os.environ.get("WORKER_HEARTBEAT_SECONDS", "20"))
# Longest legitimate silence between checkpoints observed in a real run:
# content refinement + LaTeX compile was 40.2 min ("section_writing" 23:37:57 ->
# "compile" 00:18:10); literature alone is 20.25 min. 60 min sits above the
# observed maximum and far below the hard ceiling.
STALL_MINUTES = float(os.environ.get("WORKER_STALL_MINUTES", "60"))
# Longest observed full pipeline spans ~2 h, but that includes pauses; the
# hard ceiling is a safety net, not a normal bound.
MAX_RUN_HOURS = float(os.environ.get("WORKER_MAX_RUN_HOURS", "6"))

MAX_FILE_BYTES = 5 * 1024 * 1024
KEY_MAX_AGE_DAYS = int(os.environ.get("BYOK_MAX_AGE_DAYS", "30"))

# Repo root is two levels up from services/orchestrator/worker.py.
REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
CLI_PATH_ABS = os.path.join(REPO_ROOT, CLI_PATH)

REQUIRED_INPUT_KEYS = {"raw_materials_dir", "latex_template_dir"}

INPUT_TO_CLI_ARG = {
    "raw_materials_dir": "raw_materials_dir",
    "latex_template_dir": "latex_template_dir",
    "output_dir": "output_dir",
    "idea_filename": "idea_filename",
    "experimental_log_filename": "experimental_log_filename",
    "writer_model_name": "writer_model_name",
    "reflection_model_name": "reflection_model_name",
    "research_cutoff": "research_cutoff",
    "use_plotting": "use_plotting",
    "plotting_model_name": "plotting_model_name",
    "plagiarism_threshold": "plagiarism_threshold",
    "fact_check_threshold": "fact_check_threshold",
}

BOOL_FLAGS = {"use_plotting"}

# Provider -> default model, used only when the request omits "model". Routing
# is by provider now, so the model name no longer selects the client — but a
# default still has to be a model the provider actually serves (verify a new
# entry against the provider's /models first).
PROVIDER_MODELS = {
    "nvidia": "nvidia/nemotron-3-ultra-550b-a55b",
    "openai": "gpt-4o-mini",
    "gemini": "gemini-3-flash-preview",
    # Tokenharbor's canonical DeepSeek model. It needs account balance; the
    # provider also offers "deepseek-v4.1-flash:free" as a limited trial.
    "deepseek": "deepseek-v4.1-flash",
}

# The only variables a pipeline child is allowed to inherit. Everything else —
# DATABASE_URL, BYOK_ENCRYPTION_KEY, EMAIL_PEPPER, AUTH_SECRET, the server's
# NVIDIA/TOKENHARBOUR keys, RAZORPAY_* — is dropped.
CHILD_ENV_ALLOWLIST = {
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
    "TZ",
    "SEMANTIC_SCHOLAR_API_KEY",
    "SEMANTIC_SCHOLAR_API_BASE",
    "IEEE_API_KEY",
}

# Server-owned LLM credentials the worker never needs and must not retain. They
# are dropped from the worker's own environment at startup so they can never be
# inherited by a run, even if the process was launched with them exported.
WORKER_ENV_SECRETS = (
    "NVIDIA_API_KEY",
    "TOKENHARBOUR_API_KEY",
    "SEMANTIC_SCHOLAR_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "VERTEX_AI_PROJECT",
    "VERTEX_AI_LOCATION",
)


def scrub_worker_env() -> None:
    for name in WORKER_ENV_SECRETS:
        os.environ.pop(name, None)


# ---------------------------------------------------------------------------
# Typed errors
# ---------------------------------------------------------------------------


class WorkerError(Exception):
    code = "worker_error"
    failure_class = "platform"
    user_message = "The run could not be completed."

    def __init__(self, user_message: str | None = None) -> None:
        if user_message is not None:
            self.user_message = user_message
        super().__init__(f"{self.code}: {self.user_message}")


class PreflightError(WorkerError):
    """A precondition failed before the pipeline was started."""

    def __init__(
        self,
        code: str,
        user_message: str,
        failure_class: str = "user_input",
    ) -> None:
        self.code = code
        self.failure_class = failure_class
        super().__init__(user_message)


class RunStalled(WorkerError):
    code = "run_stalled"


class RunTimeout(WorkerError):
    code = "run_timeout"


class LeaseLost(WorkerError):
    code = "lease_lost"


class PipelineFailed(WorkerError):
    code = "pipeline_failed"


class MissingPdf(WorkerError):
    code = "missing_pdf"


class GateNotRun(WorkerError):
    code = "gate_not_run"
    failure_class = "platform"
    user_message = "A required quality gate did not run; the paper is not accepted."


class GateFailed(WorkerError):
    code = "gate_failed"
    failure_class = "platform"
    user_message = "A quality gate failed; the paper is not accepted."


class GateStale(WorkerError):
    code = "gate_stale"
    failure_class = "platform"
    user_message = "Gate reports belong to different artifacts; they were not accepted."


class GateSummaryInvalid(WorkerError):
    code = "gate_summary_invalid"
    failure_class = "platform"
    user_message = "The gate summary is incomplete or contradictory; the paper is not accepted."


@dataclass(frozen=True)
class WorkerConfig:
    worker_id: str
    database_url: str
    lease_seconds: float
    heartbeat_seconds: float
    stall_seconds: float
    max_run_seconds: float
    poll_seconds: float


def default_config() -> WorkerConfig:
    return WorkerConfig(
        worker_id=WORKER_ID,
        database_url=DATABASE_URL,
        lease_seconds=LEASE_MS / 1000.0,
        heartbeat_seconds=HEARTBEAT_SECONDS,
        stall_seconds=STALL_MINUTES * 60.0,
        max_run_seconds=MAX_RUN_HOURS * 3600.0,
        poll_seconds=POLL_INTERVAL_MS / 1000.0,
    )


@dataclass(frozen=True)
class PreparedRun:
    run_id: str
    user_id: str
    provider: str
    model: str
    base_url: str
    api_key: str
    raw_dir: str
    template_dir: str
    idea_filename: str
    experimental_log_filename: str
    # Selects the plotting pipeline (which generates figures); default off.
    use_plotting: bool = False
    # When true, the CLI skips the writer and re-runs the quality gates only
    # (used for the one free gates-only re-check on needs_review runs).
    recheck_gates: bool = False
    # Title of the paper, used when fact-checking citations.
    paper_title: str | None = None
    # Requested total paper length including references; None = template default.
    target_pages: int | None = None
    # The provider's wire auth style (bearer | x-api-key | x-goog-api-key).
    auth: str = "bearer"


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def claim_job(
    conn: psycopg.Connection,
    now: datetime,
    lease_ms: int | None = None,
    worker_id: str | None = None,
) -> dict[str, Any] | None:
    """Claim the oldest claimable job with FOR UPDATE SKIP LOCKED.

    A job is claimable when it is queued and due, or when it is 'running' but
    its lease has expired (the previous worker died).
    """
    stale_before = now - timedelta(milliseconds=LEASE_MS if lease_ms is None else lease_ms)
    owner = worker_id or WORKER_ID

    with conn.cursor() as cur:
        cur.execute(
            """
            WITH claimable AS (
                SELECT j.id
                FROM jobs j
                WHERE (j.status = 'queued' AND j.run_after <= %s)
                   OR (j.status = 'running' AND j.locked_at < %s)
                ORDER BY j.run_after
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            UPDATE jobs j
            SET status = 'running',
                locked_by = %s,
                locked_at = %s,
                attempts = j.attempts + 1
            FROM claimable c
            WHERE j.id = c.id
            RETURNING j.id, j.run_id, j.attempts
            """,
            (now, stale_before, owner, now),
        )
        row = cur.fetchone()
        if not row:
            conn.rollback()
            return None

        cur.execute(
            """
            UPDATE runs
            SET status = 'running', started_at = %s
            WHERE id = %s AND status = 'queued'
            """,
            (now, row["run_id"]),
        )
        conn.commit()

        return {
            "job_id": str(row["id"]),
            "run_id": str(row["run_id"]),
            "attempts": row["attempts"],
        }


def get_run_inputs(conn: psycopg.Connection, run_id: str) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute("SELECT inputs FROM runs WHERE id = %s", (run_id,))
        row = cur.fetchone()
        if not row:
            return None
        return row["inputs"] if row["inputs"] else {}


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def _absolute(path: str) -> str:
    return path if os.path.isabs(path) else os.path.join(REPO_ROOT, path)


def decrypt_byok(cipher_text: str) -> str:
    """Decrypt the BYOK row written by web/src/lib/byok.ts.

    Layout: base64(iv[12] || authTag[16] || ciphertext). AES-256-GCM.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    raw_key = os.environ.get("BYOK_ENCRYPTION_KEY")
    if not raw_key:
        raise PreflightError(
            "byok_master_key_missing",
            "Server misconfiguration: BYOK_ENCRYPTION_KEY is not set.",
        )
    try:
        master = base64.b64decode(raw_key)
    except Exception as exc:  # noqa: BLE001
        raise PreflightError(
            "byok_master_key_invalid", "Server misconfiguration: BYOK_ENCRYPTION_KEY is invalid."
        ) from exc

    try:
        raw = base64.b64decode(cipher_text)
    except Exception as exc:  # noqa: BLE001
        raise PreflightError(
            "byok_key_invalid", "Your stored API key is unreadable; please re-save it.", "user_byok"
        ) from exc
    if len(raw) <= 12 + 16:
        raise PreflightError(
            "byok_key_invalid", "Your stored API key is unreadable; please re-save it.", "user_byok"
        )

    iv, tag, body = raw[:12], raw[12:28], raw[28:]
    try:
        plaintext = AESGCM(master).decrypt(iv, body + tag, None)
    except Exception as exc:  # noqa: BLE001
        raise PreflightError(
            "byok_key_invalid",
            "Your stored API key could not be decrypted; please re-save it.",
            "user_byok",
        ) from exc
    return plaintext.decode("utf-8")


def preflight(conn: psycopg.Connection, run_id: str, now: datetime | None = None) -> PreparedRun:
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT user_id, inputs FROM runs WHERE id = %s", (run_id,))
        run = cur.fetchone()
        if not run:
            raise PreflightError("run_missing", "This run no longer exists.")
        user_id = str(run["user_id"])
        inputs = run["inputs"] or {}

        missing = REQUIRED_INPUT_KEYS - set(inputs.keys())
        if missing:
            raise PreflightError(
                "missing_inputs",
                f"The run is missing required inputs: {', '.join(sorted(missing))}.",
            )

        provider = inputs.get("provider")
        if not provider:
            raise PreflightError("missing_provider", "The run did not choose a provider.")
        template_id = inputs.get("template_id")
        if not template_id:
            raise PreflightError("missing_template", "The run did not choose a template.")

        raw_dir = _absolute(str(inputs["raw_materials_dir"]))
        template_dir = _absolute(str(inputs["latex_template_dir"]))
        if not os.path.isdir(raw_dir):
            raise PreflightError(
                "inputs_missing", "The uploaded input files could not be found."
            )
        if not os.path.isdir(template_dir):
            raise PreflightError(
                "template_missing", "The selected template files could not be found."
            )

        cur.execute(
            'SELECT enabled, compile_verified, files_path, page_limit FROM templates WHERE id = %s',
            (template_id,),
        )
        template = cur.fetchone()
        if not template:
            raise PreflightError("template_unknown", "The selected template does not exist.")
        if not template["enabled"]:
            raise PreflightError("template_disabled", "The selected template is not available.")
        if not template["compile_verified"]:
            raise PreflightError(
                "template_unverified",
                "The selected template has not passed a compile check.",
            )

        target_pages_raw = inputs.get("target_pages")
        target_pages: int | None = None
        if target_pages_raw is not None:
            if isinstance(target_pages_raw, bool):
                raise PreflightError(
                    "invalid_target_pages",
                    "Target pages must be a whole number between 1 and 30.",
                )
            try:
                target_pages = int(target_pages_raw)
            except (TypeError, ValueError):
                raise PreflightError(
                    "invalid_target_pages",
                    "Target pages must be a whole number between 1 and 30.",
                ) from None
            if not 1 <= target_pages <= 30:
                raise PreflightError(
                    "invalid_target_pages",
                    "Target pages must be a whole number between 1 and 30.",
                )
            page_limit = template.get("page_limit")
            if page_limit is not None and target_pages > int(page_limit):
                raise PreflightError(
                    "target_pages_exceed_limit",
                    f"This template allows at most {page_limit} pages including references.",
                )

        cur.execute(
            'SELECT "baseUrl", auth, enabled, verified FROM providers WHERE id = %s',
            (provider,),
        )
        provider_row = cur.fetchone()
        if not provider_row:
            raise PreflightError("provider_unknown", "The selected provider does not exist.")
        if not provider_row["enabled"]:
            raise PreflightError(
                "provider_disabled", "The selected provider is currently disabled."
            )
        if not provider_row["verified"]:
            raise PreflightError(
                "provider_unverified", "The selected provider has not been verified."
            )
        base_url = provider_row["baseUrl"]

        cur.execute(
            "SELECT cipher_text, created_at FROM byok_keys WHERE user_id = %s AND provider = %s",
            (user_id, provider),
        )
        key_row = cur.fetchone()
        if not key_row:
            raise PreflightError(
                "no_byok_key",
                f"No saved API key for {provider}. Add one in account settings.",
                "user_byok",
            )
        created = key_row["created_at"]
        if created < now - timedelta(days=KEY_MAX_AGE_DAYS):
            raise PreflightError(
                "byok_key_stale",
                f"Your {provider} API key has not been validated in over {KEY_MAX_AGE_DAYS} days; re-save it.",
                "user_byok",
            )
        api_key = decrypt_byok(key_row["cipher_text"])

    for dirpath, _dirnames, filenames in os.walk(raw_dir):
        for name in filenames:
            size = os.path.getsize(os.path.join(dirpath, name))
            if size > MAX_FILE_BYTES:
                raise PreflightError(
                    "upload_too_large",
                    f"Input file '{name}' exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB limit.",
                )

    model = inputs.get("model") or PROVIDER_MODELS.get(provider)
    if not model:
        raise PreflightError(
            "model_required", f"Choose a model for provider '{provider}'."
        )

    idea = inputs.get("idea") or {}
    log = inputs.get("experimental_log") or {}
    return PreparedRun(
        run_id=run_id,
        user_id=user_id,
        provider=provider,
        model=model,
        base_url=base_url,
        api_key=api_key,
        raw_dir=raw_dir,
        template_dir=template_dir,
        idea_filename=str(idea.get("filename") or "idea_sparse.md"),
        experimental_log_filename=str(log.get("filename") or "experimental_log.md"),
        use_plotting=bool(inputs.get("use_plotting", False)),
        recheck_gates=bool(inputs.get("recheck_gates", False)),
        paper_title=inputs.get("paper_title"),
        target_pages=target_pages,
        auth=str(provider_row["auth"]),
    )


# ---------------------------------------------------------------------------
# Child environment / command
# ---------------------------------------------------------------------------


def build_child_env(
    prepared: PreparedRun, job_id: str | None = None, attempt: int | None = None
) -> dict[str, str]:
    env = {k: os.environ[k] for k in CHILD_ENV_ALLOWLIST if k in os.environ}
    env.update(
        {
            "PAPER_SAAS_MODE": "1",
            "PAPER_LLM_PROVIDER": prepared.provider,
            "PAPER_LLM_MODEL": prepared.model,
            "PAPER_LLM_BASE_URL": prepared.base_url,
            "PAPER_LLM_API_KEY": prepared.api_key,
            "PAPER_LLM_AUTH": prepared.auth,
        }
    )
    if job_id is not None:
        env["PAPER_JOB_ID"] = str(job_id)
    if attempt is not None:
        env["PAPER_ATTEMPT"] = str(attempt)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def build_cli_args(inputs: dict[str, Any]) -> list[str] | None:
    """Build CLI argument list from run inputs (kept for tests/back-compat)."""
    missing = REQUIRED_INPUT_KEYS - set(inputs.keys())
    if missing:
        return None

    args: list[str] = []
    for key, cli_arg in INPUT_TO_CLI_ARG.items():
        if key not in inputs:
            continue
        value = inputs[key]
        if value is None or value == "":
            continue
        if key in BOOL_FLAGS:
            args.append(f"--{cli_arg}")
            args.append("true" if value else "false")
        elif isinstance(value, bool):
            args.append(f"--{cli_arg}")
            args.append("true" if value else "false")
        else:
            args.append(f"--{cli_arg}")
            args.append(str(value))
    return args


def build_command(
    prepared: PreparedRun,
    output_dir: str,
    resume_session: str | None = None,
) -> list[str]:
    args = [
        sys.executable,
        "-u",
        CLI_PATH_ABS,
        "--raw_materials_dir",
        prepared.raw_dir,
        "--latex_template_dir",
        prepared.template_dir,
        "--output_dir",
        output_dir,
        "--idea_filename",
        prepared.idea_filename,
        "--experimental_log_filename",
        prepared.experimental_log_filename,
        "--writer_model_name",
        prepared.model,
        "--reflection_model_name",
        prepared.model,
        # Forward the module selection explicitly so the CLI runs the same
        # pipeline module (and therefore the same resume logic) every time.
        "--use_plotting",
        "true" if prepared.use_plotting else "false",
    ]
    if prepared.recheck_gates:
        args.append("--recheck-gates")
    if prepared.target_pages is not None:
        args.extend(["--target_pages", str(prepared.target_pages)])
    if prepared.paper_title:
        args.extend(["--paper-title", prepared.paper_title])
    if resume_session:
        args.extend(["--resume-session", resume_session])
    return args


# ---------------------------------------------------------------------------
# Process control
# ---------------------------------------------------------------------------


def spawn(command: list[str], cwd: str, env: dict[str, str]) -> subprocess.Popen:
    kwargs: dict[str, Any] = dict(
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        env=env,
    )
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(command, **kwargs)


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill the whole process tree, on Windows and POSIX."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            return
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


class LeaseKeeper:
    """Renews the job lease on its own connection; signals loss immediately."""

    def __init__(
        self,
        database_url: str,
        job_id: str,
        worker_id: str,
        interval: float,
        on_lost,
    ) -> None:
        self.database_url = database_url
        self.job_id = job_id
        self.worker_id = worker_id
        self.interval = interval
        self.on_lost = on_lost
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        conn = psycopg.connect(self.database_url, autocommit=True)
        try:
            while not self._stop.wait(self.interval):
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE jobs SET locked_at = now() "
                        "WHERE id = %s AND locked_by = %s AND status = 'running'",
                        (self.job_id, self.worker_id),
                    )
                    ok = cur.rowcount == 1
                if not ok:
                    self.lost.set()
                    try:
                        self.on_lost()
                    finally:
                        return
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)


class Progress:
    """Monotonic clock of the last sign of life (stdout line or checkpoint)."""

    def __init__(self, watch: list[str]) -> None:
        self.last = time.monotonic()
        self._watch = watch
        self._mtime: dict[str, float] = {}

    def touch(self) -> None:
        self.last = time.monotonic()

    def poll_files(self) -> None:
        for path in self._watch:
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if self._mtime.get(path) != mtime:
                self._mtime[path] = mtime
                self.touch()


def supervise(
    proc: subprocess.Popen,
    config: WorkerConfig,
    lease: LeaseKeeper,
    progress: Progress,
    log_sink: list[str],
    log_file: Any = None,
    redact: str = "",
    conn: psycopg.Connection | None = None,
    run_id: str | None = None,
    user_id: str | None = None,
    worker_id: str | None = None,
    job_id: str | None = None,
    event_start_seq: int = 0,
) -> int:
    start = time.monotonic()
    done = object()
    q: queue.Queue[Any] = queue.Queue()
    next_seq = event_start_seq

    def reader() -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                q.put(line)
                progress.touch()
        finally:
            q.put(done)

    threading.Thread(target=reader, daemon=True).start()

    while True:
        if lease.lost.is_set():
            kill_tree(proc)
            raise LeaseLost("This worker lost its lease; another worker took over.")

        try:
            item = q.get(timeout=0.5)
        except queue.Empty:
            item = None

        if item is done:
            break
        if isinstance(item, str):
            log_sink.append(item)
            if log_file is not None:
                log_file.write(item.replace(redact, "[REDACTED]"))
                log_file.flush()
            # Pipeline-emitted events: store in run_events with fencing so a
            # stale worker whose lease was lost cannot write events.
            if conn is not None and item.startswith("EVENT:"):
                ev = _parse_event_line(item)
                if ev is not None:
                    next_seq += 1
                    _insert_event_fenced(
                        conn,
                        job_id,
                        worker_id,
                        run_id,
                        user_id,
                        next_seq,
                        str(ev.get("type", "run")),
                        str(ev.get("message", "")),
                        ev.get("data") or {},
                        step=str(ev.get("step")) if ev.get("step") is not None else None,
                        level="info",
                    )
                    conn.commit()

        progress.poll_files()
        now = time.monotonic()
        if now - progress.last > config.stall_seconds:
            kill_tree(proc)
            raise RunStalled(
                f"The pipeline made no progress for {config.stall_seconds / 60:.0f} minutes "
                "and was stopped automatically."
            )
        if now - start > config.max_run_seconds:
            kill_tree(proc)
            raise RunTimeout(
                f"The run exceeded the maximum allowed time of "
                f"{config.max_run_seconds / 3600:.1f} hours and was stopped."
            )

    return proc.wait()


# ---------------------------------------------------------------------------
# Artifacts and fenced completion
# ---------------------------------------------------------------------------

REPORT_SUFFIXES = ("plagiarism_report.json", "fact_check_report.json")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}

# Every run must leave these behind (see methods/gates.py). A missing file means
# the gate stage did not run; a summary with a failed gate means it did not pass.
GATE_REPORT_FILES = (
    "plagiarism_report.json",
    "fact_check_report.json",
    "number_consistency_report.json",
    "references_report.json",
    "audit_report.json",
)

# gate name -> report file (methods/gates.py SUMMARY_GATES), in report order.
GATE_REPORT_BY_NAME = {
    "boilerplate": "boilerplate_report.json",
    "references": "references_report.json",
    "pdf_audit": "audit_report.json",
    "plagiarism": "plagiarism_report.json",
    "number_consistency": "number_consistency_report.json",
    "number_provenance": "number_provenance_report.json",
    "fact_check": "fact_check_report.json",
}


def read_gates_summary(output_dir: str) -> dict[str, Any]:
    with open(os.path.join(output_dir, "gates_summary.json"), encoding="utf-8") as f:
        return json.load(f)


def _quality_modules():
    """Import the gate modules on demand (they are not worker dependencies)."""
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    from methods import artifacts, deterministic_gates, gates

    return artifacts, deterministic_gates, gates


def verify_gates(
    output_dir: str, job_id: str | None = None, attempt: int | None = None
) -> dict[str, Any]:
    """Accept the run only if the gates ran, passed, and cover THESE artifacts.

    1. every required report exists;
    2. every report is stamped with the final .tex/.pdf hashes and this attempt;
    3. the deterministic gates are re-run here (the subprocess is not trusted);
    4. the subprocess's per-gate verdicts must agree with the re-run;
    5. the summary must hold exactly the six gate names with booleans.
    """
    artifacts, deterministic, gates_mod = _quality_modules()

    missing = [
        name for name in GATE_REPORT_FILES if not os.path.isfile(os.path.join(output_dir, name))
    ]
    if missing:
        raise GateNotRun("Missing gate report(s): " + ", ".join(missing))

    try:
        with open(os.path.join(output_dir, "gates_summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
        reported = gates_mod.validate_summary(summary)
    except (OSError, json.JSONDecodeError, gates_mod.SummaryInvalid) as exc:
        raise GateSummaryInvalid(f"gates_summary.json: {exc}") from exc

    tex_path = artifacts.final_tex_path(output_dir)
    pdf_path = artifacts.final_pdf_path(output_dir)
    tex = open(tex_path, encoding="utf-8").read()
    expected = {
        "tex_sha256": artifacts.sha256_file(tex_path),
        "pdf_sha256": artifacts.sha256_file(pdf_path),
        "job_id": job_id,
        "attempt": attempt,
    }
    for name in gates_mod.SUMMARY_GATES:
        path = os.path.join(output_dir, gates_mod.REPORT_FILES[name])
        try:
            with open(path, encoding="utf-8") as f:
                stamp = (json.load(f).get("artifact") or {})
        except (OSError, json.JSONDecodeError) as exc:
            raise GateSummaryInvalid(f"{name} report unreadable: {exc}") from exc
        for key, value in expected.items():
            if stamp.get(key) != value:
                raise GateStale(
                    f"{name} report: {key} is {stamp.get(key)!r}, artifacts say {value!r}"
                )

    rerun = deterministic.run_deterministic(
        output_dir,
        tex,
        pdf_path,
        artifacts.compile_log_path(output_dir),
    )
    failed_now = [name for name, result in rerun.items() if not result["ok"]]
    if failed_now:
        raise GateFailed("Gate(s) failed when re-run by the worker: " + ", ".join(failed_now))
    for name, result in rerun.items():
        if reported[name] != bool(result["ok"]):
            raise GateSummaryInvalid(
                f"{name}: summary says {reported[name]}, worker re-run says {result['ok']}"
            )

    failed = [name for name, ok in reported.items() if not ok]
    if not summary.get("ok") or failed:
        raise GateFailed("Failed gate(s): " + (", ".join(failed) or "unknown"))
    return summary


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_artifacts(output_dir: str) -> list[dict[str, Any]]:
    artifacts: list[dict[str, Any]] = []
    skip_root = os.path.join(output_dir, "raw_materials")
    for dirpath, _dirnames, filenames in os.walk(output_dir):
        if os.path.abspath(dirpath) == os.path.abspath(skip_root):
            continue
        if "pdf_screenshots" in dirpath.split(os.sep):
            continue  # internal critique grids, not deliverables
        for name in filenames:
            path = os.path.join(dirpath, name)
            suffix = os.path.splitext(name)[1].lower()
            if suffix == ".pdf":
                kind = "pdf"
            elif suffix == ".tex":
                kind = "tex"
            elif suffix == ".bib":
                kind = "bib"
            elif name in REPORT_SUFFIXES:
                kind = "report"
            elif suffix in IMAGE_SUFFIXES:
                kind = "figure"
            else:
                continue
            rel = os.path.relpath(path, REPO_ROOT).replace(os.sep, "/")
            artifacts.append(
                {
                    "kind": kind,
                    "storage_path": rel,
                    "size_bytes": os.path.getsize(path),
                    "sha256": _sha256(path),
                }
            )
    return sorted(artifacts, key=lambda a: a["storage_path"])


def _fenced_run_update(
    cur,
    run_id: str,
    job_id: str,
    worker_id: str,
    *,
    status: str,
    failure_class: str | None,
    outputs: dict[str, Any],
) -> bool:
    cur.execute(
        """
        UPDATE runs
        SET status = %s, failure_class = %s, outputs = %s, finished_at = now()
        WHERE id = %s
          AND EXISTS (
            SELECT 1 FROM jobs
            WHERE id = %s AND locked_by = %s AND status = 'running'
          )
        """,
        (status, failure_class, json.dumps(outputs), run_id, job_id, worker_id),
    )
    return cur.rowcount == 1


def _fenced_job_update(cur, job_id: str, worker_id: str, status: str) -> bool:
    cur.execute(
        """
        UPDATE jobs SET status = %s, finished_at = now()
        WHERE id = %s AND locked_by = %s AND status = 'running'
        """,
        (status, job_id, worker_id),
    )
    return cur.rowcount == 1


def _next_seq(cur, run_id: str) -> int:
    cur.execute("SELECT COALESCE(MAX(seq), 0) FROM run_events WHERE run_id = %s", (run_id,))
    return int(_first_col(cur) or 0) + 1


def _insert_event(
    cur,
    run_id: str,
    user_id: str,
    seq: int,
    kind: str,
    message: str,
    payload: dict[str, Any] | None = None,
    step: str | None = None,
    level: str | None = None,
) -> None:
    cur.execute(
        "INSERT INTO run_events "
        "(run_id, user_id, seq, kind, message, payload, step, level) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            run_id,
            user_id,
            seq,
            kind,
            message,
            json.dumps(payload or {}),
            step,
            level,
        ),
    )


def _insert_event_fenced(
    conn: psycopg.Connection,
    job_id: str,
    worker_id: str,
    run_id: str,
    user_id: str,
    seq: int,
    kind: str,
    message: str,
    payload: dict[str, Any] | None = None,
    step: str | None = None,
    level: str | None = None,
) -> bool:
    """Insert one run_event, rejected unless this worker still owns the running
    job. A stale worker whose lease was lost must not write events."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM jobs WHERE id = %s AND locked_by = %s AND status = 'running'",
            (job_id, worker_id),
        )
        if not cur.fetchone():
            return False
        cur.execute(
            "INSERT INTO run_events "
            "(run_id, user_id, seq, kind, message, payload, step, level) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                run_id,
                user_id,
                seq,
                kind,
                message,
                json.dumps(payload or {}),
                step,
                level,
            ),
        )
    return True


def _parse_event_line(line: str) -> dict[str, Any] | None:
    """Parse an ``EVENT:...`` line from the pipeline stdout, or None."""
    if not line.startswith("EVENT:"):
        return None
    try:
        return json.loads(line[len("EVENT:"):].strip())
    except ValueError:
        return None


def _first_col(cur) -> Any:
    """Return the first column of the current row, for both dict and tuple rows."""
    row = cur.fetchone()
    if row is None:
        return None
    if isinstance(row, dict):
        return list(row.values())[0]
    return row[0]


def refund_run(
    conn: psycopg.Connection,
    run_id: str,
    user_id: str,
    job_id: str,
    worker_id: str,
    reason: str,
) -> bool:
    """Refund one credit for `run_id`. The ONE refund function.

    Idempotent: returns False if already refunded or if there is no -1 consume
    row for this run. Fenced: only the worker that still owns the running job
    may refund, so a stale worker cannot double-spend.
    """
    with conn.cursor() as cur:
        # Fence: only this worker may refund this job's run.
        cur.execute(
            "SELECT 1 FROM jobs WHERE id = %s AND locked_by = %s AND status = 'running'",
            (job_id, worker_id),
        )
        if not cur.fetchone():
            return False
        # Already refunded?
        cur.execute("SELECT 1 FROM usage_ledger WHERE run_id = %s AND delta = 1", (run_id,))
        if cur.fetchone():
            return False
        # Must have a -1 consume row to refund.
        cur.execute("SELECT 1 FROM usage_ledger WHERE run_id = %s AND delta = -1", (run_id,))
        if not cur.fetchone():
            return False
        cur.execute(
            "INSERT INTO usage_ledger (user_id, run_id, delta, reason) "
            "VALUES (%s, %s, 1, %s)",
            (user_id, run_id, reason),
        )
    return True


def _insert_run_logs(
    conn: psycopg.Connection,
    job_id: str,
    worker_id: str,
    run_id: str,
    user_id: str,
    lines: list[str],
    redact_key: str,
) -> None:
    """Write redacted, size-capped technical lines into run_logs (fenced).

    Rejected unless this worker still owns the job — a stale worker must not
    overwrite the technical log.
    """
    MAX_LOG_BYTES = 2000
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM jobs WHERE id = %s AND locked_by = %s",
            (job_id, worker_id),
        )
        if not cur.fetchone():
            return
        cur.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM run_logs WHERE run_id = %s",
            (run_id,),
        )
        seq = int(_first_col(cur) or 0)
        for line in lines:
            seq += 1
            msg = line
            if redact_key:
                msg = msg.replace(redact_key, "[REDACTED]")
            encoded = msg.encode("utf-8", errors="replace")
            if len(encoded) > MAX_LOG_BYTES:
                msg = msg[:MAX_LOG_BYTES] + "... [truncated]"
            cur.execute(
                "INSERT INTO run_logs (run_id, user_id, seq, message) "
                "VALUES (%s, %s, %s, %s)",
                (run_id, user_id, seq, msg),
            )


GATE_LABELS = {
    "boilerplate": "Boilerplate text",
    "references": "References",
    "pdf_audit": "PDF layout",
    "plagiarism": "Plagiarism",
    "number_consistency": "Number consistency",
    "number_provenance": "Number provenance",
    "fact_check": "Fact check",
}


def _gate_events(
    cur,
    run_id: str,
    user_id: str,
    seq: int,
    output_dir: str | None,
    attempt: int | None = None,
) -> int:
    """One event per gate report bound to this attempt, ordered, with a message.

    When `seq` is 0, the next available per-run sequence is determined from the
    existing rows, so re-checks on a needs_review run continue after the events
    from the first pass instead of colliding with them.
    """
    if seq == 0:
        cur.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM run_events WHERE run_id = %s",
            (run_id,),
        )
        row = cur.fetchone()
        seq = row["next_seq"] if row else 1
    if not output_dir:
        return seq
    for gate, filename in GATE_REPORT_BY_NAME.items():
        path = os.path.join(output_dir, filename)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                report = json.load(f)
        except (OSError, json.JSONDecodeError):
            report = {"ok": False, "issues": [{"type": "unreadable_report"}]}
        # A report from an earlier attempt describes other artifacts; never
        # stream it as if it were this run's result.
        if attempt is not None and report.get("provenance", {}).get("attempt") != attempt:
            continue
        ok = bool(report.get("ok"))
        issues = report.get("issues") or []
        label = GATE_LABELS.get(gate, gate)
        message = (
            f"{label}: passed"
            if ok
            else f"{label}: {len(issues)} problem(s) — {issues[0].get('type', 'failed')}"
            if issues
            else f"{label}: failed"
        )
        _insert_event(
            cur,
            run_id,
            user_id,
            seq,
            "gate",
            message,
            {"gate": gate, "ok": ok},
            step=gate,
            level="success" if ok else "error",
        )
        seq += 1
    return seq


def finish_success(
    conn: psycopg.Connection,
    prepared: PreparedRun,
    job_id: str,
    worker_id: str,
    output_dir: str,
    attempt: int | None = None,
) -> None:
    artifacts = collect_artifacts(output_dir)
    try:
        with conn.cursor() as cur:
            for a in artifacts:
                cur.execute(
                    """
                    INSERT INTO artifacts
                        (user_id, run_id, kind, storage_path, size_bytes, sha256)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        prepared.user_id,
                        prepared.run_id,
                        a["kind"],
                        a["storage_path"],
                        a["size_bytes"],
                        a["sha256"],
                    ),
                )
            ok = _fenced_run_update(
                cur,
                prepared.run_id,
                job_id,
                worker_id,
                status="succeeded",
                failure_class=None,
                outputs={"artifacts": artifacts, "output_dir": os.path.relpath(output_dir, REPO_ROOT)},
            )
            if not ok:
                raise LeaseLost("This worker lost its lease before recording success.")
            # A run cannot be marked succeeded while unresolved unverified
            # claims exist. Check before marking success.
            cur.execute(
                "SELECT count(*) FROM unverified_claims WHERE run_id = %s AND status = 'unresolved'",
                (prepared.run_id,),
            )
            if int(_first_col(cur) or 0) > 0:
                raise GateFailed(
                    "Unresolved unverified claims exist; run cannot be completed "
                    "until all claims are confirmed, removed, or generalized."
                )
            # One run_event per gate, so the user sees each gate's result.
            summary = read_gates_summary(output_dir)
            seq = _gate_events(cur, prepared.run_id, prepared.user_id, 0, output_dir, attempt)
            _insert_event(
                cur,
                prepared.run_id,
                prepared.user_id,
                seq,
                "run",
                "Paper ready: every quality check passed.",
                {"status": "succeeded", "gates": summary.get("gates")},
            )
            _fenced_job_update(cur, job_id, worker_id, "done")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def finish_needs_review(
    conn: psycopg.Connection,
    prepared: PreparedRun,
    job_id: str,
    worker_id: str,
    output_dir: str,
    gate_error: GateFailed,
    *,
    attempt: int | None = None,
) -> None:
    """Mark the run `needs_review` when every writing step finished but a gate
    failed.

    The PDF and gate reports are registered as downloadable artifacts so the
    user can review them as a draft. No credit is refunded (failure_class is
    NULL — this is not a failure). The user gets one free gates-only re-check.
    """
    artifacts = collect_artifacts(output_dir)
    try:
        with conn.cursor() as cur:
            for a in artifacts:
                cur.execute(
                    """
                    INSERT INTO artifacts
                        (user_id, run_id, kind, storage_path, size_bytes, sha256)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        prepared.user_id,
                        prepared.run_id,
                        a["kind"],
                        a["storage_path"],
                        a["size_bytes"],
                        a["sha256"],
                    ),
                )
            ok = _fenced_run_update(
                cur,
                prepared.run_id,
                job_id,
                worker_id,
                status="needs_review",
                failure_class=None,
                outputs={
                    "artifacts": artifacts,
                    "output_dir": os.path.relpath(output_dir, REPO_ROOT),
                    "draft": True,
                    "gate_error": gate_error.code,
                },
            )
            if not ok:
                raise LeaseLost("This worker lost its lease before recording needs_review.")
            # Stream the gate results so the user sees what failed.
            summary = read_gates_summary(output_dir)
            seq = _gate_events(cur, prepared.run_id, prepared.user_id, 0, output_dir, attempt)
            _insert_event(
                cur,
                prepared.run_id,
                prepared.user_id,
                seq,
                "run",
                "Draft ready: writing complete, one or more quality gates failed. "
                "A free gates-only re-check is available.",
                {"status": "needs_review", "gates": summary.get("gates"), "draft": True},
            )
            # Insert unverified claims so the user can resolve them before
            # the run can be completed.
            tex_path = os.path.join(output_dir, "final_paper.tex")
            tex = open(tex_path, encoding="utf-8").read() if os.path.isfile(tex_path) else ""
            insert_unverified_claims(cur, prepared.run_id, output_dir, tex)
            _fenced_job_update(cur, job_id, worker_id, "done")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def insert_unverified_claims(
    conn: psycopg.Connection,
    run_id: str,
    output_dir: str,
    tex: str,
) -> int:
    """Extract unverified claims from gate reports and insert them into the
    unverified_claims table. Returns the number of claims inserted."""
    from methods import gates as gates_mod

    claims = gates_mod.extract_unverified_claims(output_dir, tex)
    if not claims:
        return 0

    with conn.cursor() as cur:
        # Replace existing claims for this run (avoid duplicates on re-check)
        cur.execute("DELETE FROM unverified_claims WHERE run_id = %s", (run_id,))
        for claim in claims:
            cur.execute(
                """
                INSERT INTO unverified_claims
                    (run_id, location, section, text, reason, status)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    claim["location"],
                    claim.get("section"),
                    claim["text"],
                    claim["reason"],
                    claim["status"],
                ),
            )
    return len(claims)


def finish_failure(
    conn: psycopg.Connection,
    run_id: str,
    job_id: str,
    worker_id: str,
    error: WorkerError,
    *,
    user_id: str | None = None,
    output_dir: str | None = None,
    attempt: int | None = None,
) -> None:
    # Resolve the run owner before mutating anything.
    owner = user_id
    if owner is None:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM runs WHERE id = %s", (run_id,))
            row = cur.fetchone()
            owner = str(row["user_id"]) if row else None

    # Refund rule (one function, enforced in refund_run): refund exactly once
    # for platform-side failures only (worker crash, compile error, pipeline
    # bug, ProviderDown). Never for AuthInvalid (user_byok), QuotaExhausted or
    # user-input invalid (user_input), or a user cancel after work started.
    credit_refunded = False
    if owner and error.failure_class == "platform":
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM usage_ledger WHERE run_id = %s AND delta = 1", (run_id,))
            already_refunded = cur.fetchone() is not None
            cur.execute("SELECT 1 FROM usage_ledger WHERE run_id = %s AND delta = -1", (run_id,))
            has_consume = cur.fetchone() is not None
        credit_refunded = (not already_refunded) and has_consume

    outputs = {
        "failure": {"code": error.code, "user_message": error.user_message},
        "credit_refunded": credit_refunded,
    }
    with conn.cursor() as cur:
        ok = _fenced_run_update(
            cur,
            run_id,
            job_id,
            worker_id,
            status="failed",
            failure_class=error.failure_class,
            outputs=outputs,
        )
        if not ok:
            conn.rollback()
            return
        if credit_refunded:
            refund_run(conn, run_id, owner, job_id, worker_id, f"refund: {error.code}")
        # Failures are streamed too: every gate that did run reports what it
        # found, then one event carries the user-facing reason.
        if owner:
            seq = _gate_events(cur, run_id, owner, 0, output_dir, attempt)
            _insert_event(
                cur,
                run_id,
                owner,
                seq,
                "run",
                error.user_message,
                {"status": "failed", "code": error.code, "credit_refunded": credit_refunded},
            )
        _fenced_job_update(cur, job_id, worker_id, "failed")
    conn.commit()


# ---------------------------------------------------------------------------
# Job execution
# ---------------------------------------------------------------------------


def process_job(
    conn: psycopg.Connection,
    job: dict[str, Any],
    *,
    config: WorkerConfig | None = None,
    command: list[str] | None = None,
) -> str:
    """Claim -> preflight -> execute -> register -> update for a single job.

    `command` is a dependency-injection seam for tests only; production callers
    leave it None and the real CLI command is built.
    """
    config = config or default_config()
    run_id = job["run_id"]
    job_id = job["job_id"]

    try:
        prepared = preflight(conn, run_id)
    except WorkerError as error:
        conn.rollback()  # close the preflight read transaction before writing
        finish_failure(conn, run_id, job_id, config.worker_id, error)
        return "failed"
    # preflight only reads. Commit so the long pipeline run does not hold a
    # transaction open: that would freeze now()/created_at for the whole run and
    # pin the snapshot for vacuum.
    conn.commit()

    run_dir = os.path.join(REPO_ROOT, "runs", run_id)
    output_dir = os.path.join(run_dir, "output")
    os.makedirs(output_dir, exist_ok=True)
    log_dir = os.path.join(run_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)

    # --- Resume support: read checkpoint before starting CLI ---
    checkpoint = read_checkpoint(run_dir)
    done_steps = completed_steps(checkpoint)
    resume_session = None
    if done_steps:
        resume_session = run_id  # CLI uses this as the session ID for resume
        print(
            f"[{config.worker_id}] Resume: run {run_id} already completed: "
            f"{', '.join(sorted(done_steps))}"
        )
    else:
        # Fresh run — clear stale output dir to avoid conflicts
        for stale in ("raw_materials", "figures"):
            p = os.path.join(output_dir, stale)
            if os.path.exists(p):
                shutil.rmtree(p, ignore_errors=True)

    argv = (
        command
        if command is not None
        else build_command(prepared, output_dir, resume_session=resume_session)
    )
    env = build_child_env(prepared, job_id, job.get("attempt"))
    progress = Progress([os.path.join(output_dir, "checkpoint.json")])
    log_sink: list[str] = []
    log_path = os.path.join(log_dir, "pipeline.log")
    log_file = open(log_path, "a", encoding="utf-8")  # append on resume

    proc = spawn(argv, run_dir, env)
    lease = LeaseKeeper(
        config.database_url,
        job_id,
        config.worker_id,
        config.heartbeat_seconds,
        lambda: kill_tree(proc),
    )
    lease.start()
    # Announce the run start to the user-facing feed (seq 1; during-run events
    # continue from seq 2 inside supervise). A gates-only re-check does not
    # restart the run, so it does not re-emit run_started.
    if not prepared.recheck_gates:
        _insert_event_fenced(
            conn,
            job_id,
            config.worker_id,
            run_id,
            prepared.user_id,
            1,
            "run",
            "Run started.",
            {
                "template": prepared.template_dir,
                "provider": prepared.provider,
                "model": prepared.model,
            },
            step="start",
            level="info",
        )
        conn.commit()
    returncode: int | None = None
    error: WorkerError | None = None
    try:
        returncode = supervise(
            proc,
            config,
            lease,
            progress,
            log_sink,
            log_file,
            prepared.api_key,
            conn=conn,
            run_id=run_id,
            user_id=prepared.user_id,
            worker_id=config.worker_id,
            job_id=job_id,
            event_start_seq=1,
        )
    except WorkerError as exc:
        error = exc
    finally:
        lease.stop()
        try:
            log_file.close()
        except OSError:
            pass

    if lease.lost.is_set():
        # Another worker owns the job now; never write to it.
        return "lost"
    if isinstance(error, LeaseLost):
        return "lost"
    # Persist the redacted, size-capped technical log for admin download.
    _insert_run_logs(
        conn,
        job_id,
        config.worker_id,
        run_id,
        prepared.user_id,
        log_sink,
        prepared.api_key,
    )
    if error is not None:
        finish_failure(
            conn,
            run_id,
            job_id,
            config.worker_id,
            error,
            user_id=prepared.user_id,
            output_dir=output_dir,
            attempt=job.get("attempt"),
        )
        return "failed"

    try:
        if returncode != 0:
            if prepared.recheck_gates and returncode == 3:
                # Gates re-check failed -> stays needs_review (draft), no refund.
                finish_needs_review(
                    conn,
                    prepared,
                    job_id,
                    config.worker_id,
                    output_dir,
                    GateFailed("Re-check: gates still fail"),
                    attempt=job.get("attempt"),
                )
                return "needs_review"
            raise PipelineFailed(f"The pipeline failed (exit code {returncode}).")
        if prepared.recheck_gates:
            # Gates re-check passed -> promote to succeeded.
            finish_success(
                conn, prepared, job_id, config.worker_id, output_dir, attempt=job.get("attempt")
            )
            return "succeeded"
        pdf = os.path.join(output_dir, "final_paper.pdf")
        if not os.path.isfile(pdf) or os.path.getsize(pdf) == 0:
            raise MissingPdf("The pipeline finished without producing a final PDF.")
        verify_gates(output_dir, job_id, job.get("attempt"))
        finish_success(
            conn, prepared, job_id, config.worker_id, output_dir, attempt=job.get("attempt")
        )
        return "succeeded"
    except GateFailed as exc:
        # Writing complete but a gate failed -> needs_review (draft), no refund.
        finish_needs_review(
            conn,
            prepared,
            job_id,
            config.worker_id,
            output_dir,
            exc,
            attempt=job.get("attempt"),
        )
        return "needs_review"
    except WorkerError as exc:
        if isinstance(exc, LeaseLost):
            return "lost"
        finish_failure(
            conn,
            run_id,
            job_id,
            config.worker_id,
            exc,
            user_id=prepared.user_id,
            output_dir=output_dir,
            attempt=job.get("attempt"),
        )
        return "failed"


# ---------------------------------------------------------------------------
# Worker loop
# ---------------------------------------------------------------------------


def run_worker(once: bool = False, config: WorkerConfig | None = None) -> None:
    config = config or default_config()
    scrub_worker_env()
    conn = psycopg.connect(config.database_url, row_factory=dict_row)
    try:
        while True:
            now = datetime.now(timezone.utc)
            job = claim_job(conn, now, lease_ms=int(config.lease_seconds * 1000))
            if job is None:
                if once:
                    return
                time.sleep(config.poll_seconds)
                continue

            print(
                f"[{config.worker_id}] claimed job {job['job_id']} run {job['run_id']} "
                f"(attempt {job['attempts']})",
                flush=True,
            )
            try:
                outcome = process_job(conn, job, config=config)
                print(
                    f"[{config.worker_id}] job {job['job_id']} -> {outcome}",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[{config.worker_id}] job {job['job_id']} errored: {exc}", flush=True)
                conn.rollback()
            if once:
                return
    finally:
        conn.close()


if __name__ == "__main__":
    run_worker(once=os.environ.get("WORKER_ONCE", "0") == "1")