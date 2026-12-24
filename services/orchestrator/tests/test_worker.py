"""Phase 1 worker tests.

These exercise the real supervisor logic against the real test database, with a
controllable pipeline double injected through `process_job(command=...)`.
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

import psycopg
import psycopg.types.json
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import worker  # noqa: E402

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgres://postgres@127.0.0.1:5432/paper_orchestra_test"
)
DOUBLE = os.path.join(os.path.dirname(__file__), "pipeline_double.py")

# 32 deterministic bytes, base64 — the BYOK master key for the test session.
MASTER = base64.b64encode(bytes(range(32))).decode()


def encrypt(plaintext: str) -> str:
    """Encrypt with the same layout as web/src/lib/byok.ts."""
    iv = os.urandom(12)
    blob = AESGCM(base64.b64decode(MASTER)).encrypt(iv, plaintext.encode(), None)
    body, tag = blob[:-16], blob[-16:]
    return base64.b64encode(iv + tag + body).decode()


@pytest.fixture(autouse=True)
def master_key(monkeypatch):
    monkeypatch.setenv("BYOK_ENCRYPTION_KEY", MASTER)


@pytest.fixture
def conn():
    c = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
    try:
        with c.cursor() as cur:
            cur.execute(
                "TRUNCATE jobs, artifacts, runs, byok_keys, providers, templates, users CASCADE"
            )
        c.commit()
        yield c
        with c.cursor() as cur:
            cur.execute(
                "TRUNCATE jobs, artifacts, runs, byok_keys, providers, templates, users CASCADE"
            )
        c.commit()
    finally:
        c.close()


def cfg(**overrides) -> worker.WorkerConfig:
    base = dict(
        worker_id="test-worker",
        database_url=TEST_DATABASE_URL,
        lease_seconds=5.0,
        heartbeat_seconds=1.0,
        stall_seconds=60.0,
        max_run_seconds=120.0,
        poll_seconds=0.05,
    )
    base.update(overrides)
    return worker.WorkerConfig(**base)


def command_for(output_dir: str, mode: str, duration: float = 1.0, tick: float = 0.2) -> list[str]:
    return [
        sys.executable,
        DOUBLE,
        "--output-dir",
        output_dir,
        "--mode",
        mode,
        "--duration",
        str(duration),
        "--tick-seconds",
        str(tick),
    ]


def seed(
    conn,
    tmp_path,
    *,
    provider_enabled: bool = True,
    provider_verified: bool = True,
    template_enabled: bool = True,
    template_verified: bool = True,
    with_byok: bool = True,
    model: str | None = None,
):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO users (email, name) VALUES (%s, %s) RETURNING id",
            (f"w{time.time_ns()}@example.com", "Worker Test"),
        )
        user_id = cur.fetchone()["id"]

        cur.execute(
            """
            INSERT INTO providers (id, name, "baseUrl", auth, enabled, verified)
            VALUES ('nvidia', 'NVIDIA', 'https://integrate.api.nvidia.com/v1', 'bearer', %s, %s)
            """,
            (provider_enabled, provider_verified),
        )
        cur.execute(
            """
            INSERT INTO templates
                (id, name, venue, year, files_path, enabled, compile_verified)
            VALUES ('tpl', 'Tpl', 'V', 2025, %s, %s, %s)
            """,
            (str(tmp_path / "tpl"), template_enabled, template_verified),
        )
        if with_byok:
            cur.execute(
                """
                INSERT INTO byok_keys (user_id, provider, cipher_text, last4)
                VALUES (%s, 'nvidia', %s, '1234')
                """,
                (user_id, encrypt("sk-test-1234")),
            )

        raw = tmp_path / "raw"
        raw.mkdir()
        (raw / "idea_sparse.md").write_text("idea", encoding="utf-8")
        (raw / "experimental_log.md").write_text("log", encoding="utf-8")
        tpl = tmp_path / "tpl"
        tpl.mkdir()
        (tpl / "guidelines.md").write_text("g", encoding="utf-8")
        (tpl / "template.tex").write_text("t", encoding="utf-8")

        inputs = {
            "raw_materials_dir": str(raw),
            "latex_template_dir": str(tpl),
            "template_id": "tpl",
            "provider": "nvidia",
            "model": model,
            "idea": {"type": "text", "filename": "idea_sparse.md"},
            "experimental_log": {"type": "text", "filename": "experimental_log.md"},
        }
        cur.execute(
            "INSERT INTO runs (user_id, status, inputs) VALUES (%s, 'queued', %s) RETURNING id",
            (user_id, psycopg.types.json.Jsonb(inputs)),
        )
        run_id = str(cur.fetchone()["id"])
        cur.execute(
            "INSERT INTO jobs (run_id, status, run_after) VALUES (%s, 'queued', now()) RETURNING id",
            (run_id,),
        )
        job_id = str(cur.fetchone()["id"])
    conn.commit()

    output_dir = os.path.join(worker.REPO_ROOT, "runs", run_id, "output")
    return {
        "run_id": run_id,
        "job_id": job_id,
        "user_id": str(user_id),
        "output_dir": output_dir,
        "raw": raw,
        "tpl": tpl,
    }


def claimed(conn, worker_id="test-worker"):
    job = worker.claim_job(conn, datetime.now(timezone.utc), worker_id=worker_id)
    assert job is not None
    return job


def run_row(conn, run_id):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT status, failure_class, outputs, recheck_used FROM runs WHERE id = %s",
            (run_id,),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------


class TestEnvironmentAllowlist:
    def test_child_env_excludes_secrets(self, monkeypatch):
        for name in [
            "DATABASE_URL",
            "BYOK_ENCRYPTION_KEY",
            "EMAIL_PEPPER",
            "AUTH_SECRET",
            "NVIDIA_API_KEY",
            "TOKENHARBOUR_API_KEY",
            "RAZORPAY_KEY_SECRET",
            "PATH",
        ]:
            monkeypatch.setenv(name, "SECRET-" + name)

        # SEMANTIC_SCHOLAR_API_KEY and IEEE_API_KEY are intentionally passed to
        # child env for literature search / citation enrichment.
        monkeypatch.setenv("SEMANTIC_SCHOLAR_API_KEY", "SECRET-SEMANTIC_SCHOLAR_API_KEY")
        monkeypatch.setenv("IEEE_API_KEY", "SECRET-IEEE_API_KEY")

        prepared = worker.PreparedRun(
            run_id="r",
            user_id="u",
            provider="nvidia",
            model="nvidia/nemotron-3-ultra-550b-a55b",
            base_url="https://integrate.api.nvidia.com/v1",
            api_key="sk-per-job-key",
            raw_dir="/tmp/raw",
            template_dir="/tmp/tpl",
            idea_filename="idea_sparse.md",
            experimental_log_filename="experimental_log.md",
        )
        env = worker.build_child_env(prepared)

        print("child env names:", sorted(env))
        for forbidden in [
            "DATABASE_URL",
            "BYOK_ENCRYPTION_KEY",
            "EMAIL_PEPPER",
            "AUTH_SECRET",
            "NVIDIA_API_KEY",
            "TOKENHARBOUR_API_KEY",
            "RAZORPAY_KEY_SECRET",
        ]:
            assert forbidden not in env, f"{forbidden} leaked into the child env"
        assert env["PAPER_LLM_API_KEY"] == "sk-per-job-key"
        assert env["PAPER_SAAS_MODE"] == "1"
        assert env["PATH"] == "SECRET-PATH"  # only the allowlisted PATH is inherited
        # These are intentionally passed through for citation enrichment
        assert env["SEMANTIC_SCHOLAR_API_KEY"] == "SECRET-SEMANTIC_SCHOLAR_API_KEY"
        assert env["IEEE_API_KEY"] == "SECRET-IEEE_API_KEY"


class TestDecrypt:
    def test_roundtrip(self):
        assert worker.decrypt_byok(encrypt("sk-abc")) == "sk-abc"

    def test_wrong_master_is_typed(self, monkeypatch):
        monkeypatch.setenv("BYOK_ENCRYPTION_KEY", base64.b64encode(b"\x01" * 32).decode())
        with pytest.raises(worker.PreflightError) as exc:
            worker.decrypt_byok(encrypt("sk-abc"))
        assert exc.value.code == "byok_key_invalid"
        assert exc.value.failure_class == "user_byok"


class TestPreflight:
    def test_no_byok_key(self, conn, tmp_path):
        s = seed(conn, tmp_path, with_byok=False)
        with pytest.raises(worker.PreflightError) as exc:
            worker.preflight(conn, s["run_id"])
        assert exc.value.code == "no_byok_key"
        assert exc.value.failure_class == "user_byok"

    def test_provider_disabled(self, conn, tmp_path):
        s = seed(conn, tmp_path, provider_enabled=False)
        with pytest.raises(worker.PreflightError) as exc:
            worker.preflight(conn, s["run_id"])
        assert exc.value.code == "provider_disabled"

    def test_template_unverified(self, conn, tmp_path):
        s = seed(conn, tmp_path, template_verified=False)
        with pytest.raises(worker.PreflightError) as exc:
            worker.preflight(conn, s["run_id"])
        assert exc.value.code == "template_unverified"

    def test_upload_too_large(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        big = s["raw"] / "figures" / "big.png"
        big.parent.mkdir()
        with open(big, "wb") as f:
            f.truncate(worker.MAX_FILE_BYTES + 1)
        with pytest.raises(worker.PreflightError) as exc:
            worker.preflight(conn, s["run_id"])
        assert exc.value.code == "upload_too_large"

    def test_missing_inputs(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE runs SET inputs = %s WHERE id = %s",
                (psycopg.types.json.Jsonb({"topic": "x"}), s["run_id"]),
            )
        conn.commit()
        with pytest.raises(worker.PreflightError) as exc:
            worker.preflight(conn, s["run_id"])
        assert exc.value.code == "missing_inputs"


class TestCompletion:
    def test_success_requires_pdf_and_registers_artifacts(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "success")
        )
        assert outcome == "succeeded"

        row = run_row(conn, s["run_id"])
        assert row["status"] == "succeeded"
        assert row["failure_class"] is None

        with conn.cursor() as cur:
            cur.execute(
                "SELECT kind, storage_path, size_bytes, sha256 FROM artifacts WHERE run_id = %s",
                (s["run_id"],),
            )
            arts = cur.fetchall()
        print("artifacts:", arts)
        pdfs = [a for a in arts if a["kind"] == "pdf"]
        assert pdfs, "no pdf artifact registered"
        assert pdfs[0]["size_bytes"] > 0
        assert len(pdfs[0]["sha256"]) == 64

    def test_nonzero_exit_fails(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "exit1")
        )
        assert outcome == "failed"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "failed"
        assert row["failure_class"] == "platform"
        assert row["outputs"]["failure"]["code"] == "pipeline_failed"

    def test_zero_exit_without_pdf_fails(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "missing_pdf")
        )
        assert outcome == "failed"
        row = run_row(conn, s["run_id"])
        assert row["outputs"]["failure"]["code"] == "missing_pdf"

    def test_finished_at_reflects_real_end_not_preflight(self, conn, tmp_path):
        # Regression: preflight's read transaction must be closed before the run,
        # otherwise now() is frozen and finished_at collapses onto started_at.
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn,
            job,
            config=cfg(heartbeat_seconds=0.5, stall_seconds=60),
            command=command_for(s["output_dir"], "heartbeat", duration=3.0, tick=0.5),
        )
        assert outcome == "succeeded"
        with conn.cursor() as cur:
            cur.execute(
                "select extract(epoch from (finished_at - started_at)) as secs "
                "from runs where id = %s",
                (s["run_id"],),
            )
            secs = float(cur.fetchone()["secs"])
        assert secs >= 2.0, f"finished_at frozen at preflight time (delta {secs:.1f}s)"


class TestGuards:
    def test_stalled_double_is_killed(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        started = time.monotonic()
        outcome = worker.process_job(
            conn,
            job,
            config=cfg(stall_seconds=0.6, heartbeat_seconds=0.2),
            command=command_for(s["output_dir"], "stall"),
        )
        assert outcome == "failed"
        assert time.monotonic() - started < 10
        row = run_row(conn, s["run_id"])
        assert row["failure_class"] == "platform"
        assert row["outputs"]["failure"]["code"] == "run_stalled"

    def test_max_run_hours_is_enforced(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn,
            job,
            config=cfg(max_run_seconds=0.8, stall_seconds=60, heartbeat_seconds=0.2),
            command=command_for(s["output_dir"], "heartbeat", duration=10),
        )
        assert outcome == "failed"
        row = run_row(conn, s["run_id"])
        assert row["outputs"]["failure"]["code"] == "run_timeout"

    def test_heartbeat_keeps_a_long_run_alive(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)

        result: dict[str, str] = {}

        def run() -> None:
            c = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
            try:
                result["outcome"] = worker.process_job(
                    c,
                    job,
                    config=cfg(lease_seconds=1.0, heartbeat_seconds=0.3, stall_seconds=60),
                    command=command_for(s["output_dir"], "heartbeat", duration=2.4, tick=0.2),
                )
            finally:
                c.close()

        t = threading.Thread(target=run)
        t.start()
        time.sleep(1.2)

        # A rival at this instant must NOT be able to reclaim the job: the lease
        # is being renewed while the child runs.
        other = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
        try:
            stolen = worker.claim_job(other, datetime.now(timezone.utc), lease_ms=1000)
        finally:
            other.close()
        assert stolen is None, "lease was not renewed; rival stole the job"

        t.join(timeout=20)
        assert result["outcome"] == "succeeded"
        assert run_row(conn, s["run_id"])["status"] == "succeeded"

    def test_lease_lost_worker_kills_its_child(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        result: dict[str, str] = {}

        def run() -> None:
            c = psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row)
            try:
                result["outcome"] = worker.process_job(
                    c,
                    job,
                    config=cfg(lease_seconds=30, heartbeat_seconds=0.2, stall_seconds=60),
                    command=command_for(s["output_dir"], "heartbeat", duration=30, tick=0.2),
                )
            finally:
                c.close()

        t = threading.Thread(target=run)
        started = time.monotonic()
        t.start()
        time.sleep(0.7)

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jobs SET locked_by = 'thief', locked_at = now() WHERE id = %s",
                (job["job_id"],),
            )
        conn.commit()

        t.join(timeout=10)
        assert result["outcome"] == "lost"
        assert time.monotonic() - started < 10, "child was not killed promptly"
        # The stale worker never overwrote the run.
        assert run_row(conn, s["run_id"])["status"] == "running"


class TestReclaimAndFencing:
    def test_reclaimed_job_rejects_stale_writes(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        # Simulate worker A holding an expired lease.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jobs SET status='running', locked_by='A', locked_at=now() - interval '5 seconds' "
                "WHERE id = %s",
                (s["job_id"],),
            )
        conn.commit()

        # Worker B (WORKER_ID) reclaims it.
        job = worker.claim_job(conn, datetime.now(timezone.utc), lease_ms=1000)
        assert job is not None and job["job_id"] == s["job_id"]

        # A's write is rejected by the fencing predicate.
        worker.finish_failure(
            conn, s["run_id"], s["job_id"], "A", worker.PipelineFailed("stale")
        )
        assert run_row(conn, s["run_id"])["status"] == "running"

        # B's write is accepted.
        worker.finish_failure(
            conn, s["run_id"], s["job_id"], worker.WORKER_ID, worker.PipelineFailed("owned")
        )
        assert run_row(conn, s["run_id"])["status"] == "failed"


class TestKeyHandling:
    def test_key_absent_from_argv_and_logs(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        sentinel = "sk-sentinel-DO-NOT-LEAK-42"

        prepared = worker.PreparedRun(
            run_id=s["run_id"],
            user_id=s["user_id"],
            provider="nvidia",
            model="nvidia/nemotron-3-ultra-550b-a55b",
            base_url="https://integrate.api.nvidia.com/v1",
            api_key=sentinel,
            raw_dir=str(s["raw"]),
            template_dir=str(s["tpl"]),
            idea_filename="idea_sparse.md",
            experimental_log_filename="experimental_log.md",
        )
        argv = worker.build_command(prepared, s["output_dir"])
        assert sentinel not in " ".join(argv), "BYOK key leaked onto the command line"

        worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "success")
        )

        log_path = os.path.join(worker.REPO_ROOT, "runs", s["run_id"], "logs", "pipeline.log")
        assert os.path.exists(log_path)
        with open(log_path, "r", encoding="utf-8") as f:
            assert sentinel not in f.read(), "BYOK key leaked into the technical log"

        row = run_row(conn, s["run_id"])
        assert sentinel not in json.dumps(row["outputs"]), "BYOK key leaked into run outputs"

    def test_redaction_replaces_key_in_child_output(self, conn, tmp_path):
        # The supervisor must redact the key even if a child prints it.
        s = seed(conn, tmp_path)
        job = claimed(conn)
        sentinel = "sk-redact-me-please"
        # Put the sentinel in the stored key so the redactor sees it.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE byok_keys SET cipher_text = %s WHERE user_id = %s",
                (encrypt(sentinel), s["user_id"]),
            )
        conn.commit()

        cmd = [sys.executable, "-c", "import os;print('key=' + os.environ['PAPER_LLM_API_KEY'])"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)
        # No PDF -> failed, but the log must be redacted.
        assert outcome == "failed"
        log_path = os.path.join(worker.REPO_ROOT, "runs", s["run_id"], "logs", "pipeline.log")
        with open(log_path, "r", encoding="utf-8") as f:
            text = f.read()
        assert sentinel not in text
        assert "[REDACTED]" in text


class TestSaasKeyIsolation:
    def test_saas_mode_refuses_server_key(self, monkeypatch):
        monkeypatch.setenv("PAPER_SAAS_MODE", "1")
        monkeypatch.setenv("NVIDIA_API_KEY", "server-owned-key")
        monkeypatch.delenv("PAPER_LLM_API_KEY", raising=False)
        if worker.REPO_ROOT not in sys.path:
            sys.path.insert(0, worker.REPO_ROOT)
        from utils.llm_env import LlmConfigError, api_key

        with pytest.raises(LlmConfigError):
            api_key("NVIDIA_API_KEY")

    def test_saas_mode_uses_injected_key_only(self, monkeypatch):
        monkeypatch.setenv("PAPER_SAAS_MODE", "1")
        monkeypatch.setenv("NVIDIA_API_KEY", "server-owned-key")
        monkeypatch.setenv("PAPER_LLM_API_KEY", "per-job-key")
        if worker.REPO_ROOT not in sys.path:
            sys.path.insert(0, worker.REPO_ROOT)
        from utils.llm_env import api_key

        assert api_key("NVIDIA_API_KEY") == "per-job-key"

    def test_saas_mode_does_not_load_repo_env(self, monkeypatch):
        monkeypatch.setenv("PAPER_SAAS_MODE", "1")
        monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
        if worker.REPO_ROOT not in sys.path:
            sys.path.insert(0, worker.REPO_ROOT)
        from utils.llm_env import load_env_file

        load_env_file(os.path.join(worker.REPO_ROOT, ".env"))
        assert "NVIDIA_API_KEY" not in os.environ


class TestKillTree:
    def test_windows_tree_is_killed(self):
        parent = (
            "import subprocess,sys,time;"
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(p.pid,flush=True);time.sleep(60)"
        )
        proc = worker.spawn([sys.executable, "-c", parent], worker.REPO_ROOT, dict(os.environ))
        assert proc.stdout is not None
        grandchild = int(proc.stdout.readline().strip())
        worker.kill_tree(proc)
        assert proc.poll() is not None
        assert _pid_dead(grandchild)

    def test_posix_branch_uses_killpg(self, monkeypatch):
        import types

        calls = {}

        class FakeProc:
            pid = 4321

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

        monkeypatch.setattr(worker.os, "name", "posix")
        monkeypatch.setattr(worker.os, "getpgid", lambda pid: 99, raising=False)
        monkeypatch.setattr(
            worker.os, "killpg", lambda pgid, sig: calls.update(pgid=pgid, sig=sig), raising=False
        )
        monkeypatch.setattr(worker, "signal", types.SimpleNamespace(SIGKILL=9))
        worker.kill_tree(FakeProc())
        assert calls == {"pgid": 99, "sig": 9}


GATE_REPORT_FILES_FOR_TESTS = {
    "boilerplate": "boilerplate_report.json",
    "references": "references_report.json",
    "pdf_audit": "audit_report.json",
    "plagiarism": "plagiarism_report.json",
    "number_consistency": "number_consistency_report.json",
    "number_provenance": "number_provenance_report.json",
    "fact_check": "fact_check_report.json",
}


def _write_gates(out: str, job_id: str | None = None, attempt: int | None = None) -> None:
    """Write the gate reports the worker requires (all passing), stamped with
    the artifacts it should describe."""
    import hashlib

    os.makedirs(out, exist_ok=True)
    workdir = os.path.join(out, "content_refinement_workdir")
    os.makedirs(workdir, exist_ok=True)
    tex_path = os.path.join(workdir, "final_refined_paper.tex")
    with open(tex_path, "w", encoding="utf-8") as f:
        f.write(
            "\\documentclass{article}\n\\begin{document}\n\\section{Intro} See \\cite{k}.\n"
            "\\begin{thebibliography}{1}\n"
            "\\bibitem{k} A. Author. \\newblock T. \\newblock \\emph{V}, 2020.\n"
            "\\end{thebibliography}\n\\end{document}\n"
        )
    pdf_path = os.path.join(out, "final_paper.pdf")
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(pdf_path, "wb") as f:
        writer.write(f)

    def sha(path: str) -> str:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    stamp = {
        "job_id": job_id,
        "attempt": attempt,
        "tex_sha256": sha(tex_path),
        "pdf_sha256": sha(pdf_path),
        "code_version": "test",
    }
    for gate, filename in GATE_REPORT_FILES_FOR_TESTS.items():
        with open(os.path.join(out, filename), "w", encoding="utf-8") as f:
            json.dump({"gate": gate, "ok": True, "artifact": stamp, "issues": []}, f)
    with open(os.path.join(out, "gates_summary.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"ok": True, "gates": {g: True for g in GATE_REPORT_FILES_FOR_TESTS}, "artifact": stamp},
            f,
        )


def _pid_dead(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return True
    # On Windows os.kill(pid, 0) can still succeed briefly; double-check tasklist.
    import subprocess

    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True
    ).stdout
    return str(pid) not in out

class TestResume:
    """A re-claimed run must continue from its checkpoint, not restart."""

    def _fake_spawn(self, s, captured, pid=4242):
        class FakeProc:
            stdout = io.StringIO("")

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        FakeProc.pid = pid

        def fake_spawn(argv, cwd, env):
            captured["argv"] = argv
            os.makedirs(s["output_dir"], exist_ok=True)
            with open(os.path.join(s["output_dir"], "final_paper.pdf"), "wb") as f:
                f.write(b"%PDF-1.4\n")
            _write_gates(
                s["output_dir"],
                env.get("PAPER_JOB_ID"),
                int(env["PAPER_ATTEMPT"]) if env.get("PAPER_ATTEMPT") else None,
            )
            return FakeProc()

        return fake_spawn

    def test_resume_passes_checkpoint_and_module(self, conn, tmp_path, monkeypatch):
        s = seed(conn, tmp_path)
        os.makedirs(s["output_dir"], exist_ok=True)
        with open(
            os.path.join(s["output_dir"], "checkpoint.json"), "w", encoding="utf-8"
        ) as f:
            json.dump(
                {
                    "sid": "output",
                    "s": 1.0,
                    "u": 1.0,
                    "steps": {"outline": {"ok": 1, "t": 1.0, "out": []}},
                },
                f,
            )

        captured = {}
        monkeypatch.setattr(worker, "spawn", self._fake_spawn(s, captured))
        job = claimed(conn)
        outcome = worker.process_job(conn, job, config=cfg())

        assert outcome == "succeeded"
        argv = captured["argv"]
        assert "--resume-session" in argv, argv
        assert argv[argv.index("--resume-session") + 1] == s["run_id"]
        # The pipeline module is selected explicitly, so resume runs the same
        # code path that wrote the checkpoint.
        assert "--use_plotting" in argv, argv
        assert argv[argv.index("--use_plotting") + 1] == "false"

    def test_fresh_run_does_not_resume(self, conn, tmp_path, monkeypatch):
        s = seed(conn, tmp_path)
        captured = {}
        monkeypatch.setattr(worker, "spawn", self._fake_spawn(s, captured, pid=4243))
        job = claimed(conn)
        outcome = worker.process_job(conn, job, config=cfg())
        assert outcome == "succeeded"
        assert "--resume-session" not in captured["argv"]

    def test_build_command_forwards_plotting_flag(self, tmp_path):
        prepared = worker.PreparedRun(
            run_id="r",
            user_id="u",
            provider="nvidia",
            model="m",
            base_url="https://example.test",
            api_key="k",
            raw_dir=str(tmp_path),
            template_dir=str(tmp_path),
            idea_filename="idea_sparse.md",
            experimental_log_filename="experimental_log.md",
            use_plotting=True,
        )
        argv = worker.build_command(prepared, str(tmp_path))
        assert argv[argv.index("--use_plotting") + 1] == "true"


class TestProviderAuth:
    def test_child_env_carries_provider_auth(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        with conn.cursor() as cur:
            cur.execute("UPDATE providers SET auth = 'x-goog-api-key' WHERE id = 'nvidia'")
        conn.commit()

        prepared = worker.preflight(conn, s["run_id"])
        assert prepared.auth == "x-goog-api-key"

        env = worker.build_child_env(prepared)
        assert env["PAPER_LLM_PROVIDER"] == "nvidia"
        assert env["PAPER_LLM_BASE_URL"] == prepared.base_url
        assert env["PAPER_LLM_AUTH"] == "x-goog-api-key"


class TestGates:
    """A run may only be marked succeeded when every gate ran and passed."""

    def test_missing_gate_report_fails_with_gate_not_run(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        cmd = command_for(s["output_dir"], "success") + ["--skip-gate", "references"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)

        assert outcome == "failed"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "failed"
        assert row["failure_class"] == "platform"
        assert row["outputs"]["failure"]["code"] == "gate_not_run"
        assert "references_report.json" in row["outputs"]["failure"]["user_message"]

    def test_failed_gate_blocks_success(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        cmd = command_for(s["output_dir"], "success") + ["--fail-gate", "fact_check"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)

        assert outcome == "needs_review"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "needs_review"
        assert row["failure_class"] is None  # not a failure: no refund
        assert row["outputs"]["gate_error"] == "gate_failed"
        assert row["outputs"]["draft"] is True

    def test_success_emits_one_run_event_per_gate(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "success")
        )
        assert outcome == "succeeded"

        with conn.cursor() as cur:
            cur.execute(
                "SELECT seq, kind, message, payload FROM run_events WHERE run_id = %s ORDER BY seq",
                (s["run_id"],),
            )
            rows = cur.fetchall()
        # Seven gate events, then one run event — a gapless per-run sequence.
        assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
        gates = [r for r in rows if r["kind"] == "gate"]
        assert len(gates) == 7
        assert {r["payload"]["gate"] for r in gates} == {
            "boilerplate",
            "references",
            "pdf_audit",
            "plagiarism",
            "number_consistency",
            "number_provenance",
            "fact_check",
        }
        assert all(r["message"] and r["message"].endswith("passed") for r in gates)
        final = rows[-1]
        assert final["kind"] == "run"
        assert final["message"] == "Paper ready: every quality check passed."

    def test_failure_emits_gate_events_and_the_reason(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        cmd = command_for(s["output_dir"], "success") + ["--fail-gate", "fact_check"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)
        assert outcome == "needs_review"

        with conn.cursor() as cur:
            cur.execute(
                "SELECT seq, kind, message, payload FROM run_events WHERE run_id = %s ORDER BY seq",
                (s["run_id"],),
            )
            rows = cur.fetchall()
        assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
        failed = [r for r in rows if r["kind"] == "gate" and not r["payload"]["ok"]]
        assert len(failed) == 1
        assert failed[0]["payload"]["gate"] == "fact_check"
        assert failed[0]["message"].startswith("Fact check:")
        final = rows[-1]
        assert final["kind"] == "run"
        assert final["payload"]["status"] == "needs_review"
        assert "quality gates failed" in final["message"]
        assert final["payload"]["draft"] is True

    def test_recheck_promotes_to_succeeded(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        # First pass: gate fails -> needs_review (draft).
        cmd = command_for(s["output_dir"], "heartbeat") + ["--fail-gate", "fact_check"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)
        assert outcome == "needs_review"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "needs_review"
        assert row["recheck_used"] is False

        # The re-check endpoint marks recheck_used and passes recheck_gates
        # through inputs before queueing the job.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE runs SET recheck_used = TRUE, inputs = inputs || %s::jsonb WHERE id = %s",
                (json.dumps({"recheck_gates": True}), s["run_id"]),
            )
            cur.execute(
                "UPDATE jobs SET status = 'running', locked_by = 'test-worker', locked_at = now(), finished_at = NULL WHERE id = %s",
                (job["job_id"],),
            )
        conn.commit()
        # Second pass: re-check with all gates passing -> promoted to succeeded.
        recheck_cmd = command_for(s["output_dir"], "heartbeat") + ["--recheck-gates"]
        outcome = worker.process_job(
            conn, job, config=cfg(heartbeat_seconds=60.0), command=recheck_cmd
        )
        assert outcome == "succeeded"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "succeeded"
        assert row["recheck_used"] is True

    def test_recheck_stays_needs_review(self, conn, tmp_path):
        s = seed(conn, tmp_path)
        job = claimed(conn)
        # First pass: gate fails -> needs_review (draft).
        cmd = command_for(s["output_dir"], "heartbeat") + ["--fail-gate", "fact_check"]
        outcome = worker.process_job(conn, job, config=cfg(), command=cmd)
        assert outcome == "needs_review"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "needs_review"
        assert row["recheck_used"] is False

        # The re-check endpoint marks recheck_used and passes recheck_gates
        # through inputs before queueing the job.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE runs SET recheck_used = TRUE, inputs = inputs || %s::jsonb WHERE id = %s",
                (json.dumps({"recheck_gates": True}), s["run_id"]),
            )
            cur.execute(
                "UPDATE jobs SET status = 'running', locked_by = 'test-worker', locked_at = now(), finished_at = NULL WHERE id = %s",
                (job["job_id"],),
            )
        conn.commit()
        # Second pass: re-check with a gate still failing -> stays needs_review.
        recheck_cmd = command_for(s["output_dir"], "heartbeat") + [
            "--recheck-gates",
            "--fail-gate",
            "references",
        ]
        outcome = worker.process_job(
            conn, job, config=cfg(heartbeat_seconds=60.0), command=recheck_cmd
        )
        assert outcome == "needs_review"
        row = run_row(conn, s["run_id"])
        assert row["status"] == "needs_review"
        assert row["recheck_used"] is True


def _run_double(out: str, job_id: str, attempt: int, *extra: str) -> None:
    import subprocess

    env = dict(os.environ)
    env["PAPER_JOB_ID"] = job_id
    env["PAPER_ATTEMPT"] = str(attempt)
    subprocess.run(
        [sys.executable, DOUBLE, "--output-dir", out, *extra],
        check=True,
        env=env,
        capture_output=True,
    )


def _restamp(out: str, job_id: str, attempt: int) -> None:
    """Re-bind every report to the current artifacts (simulates a liar that
    stamps correctly but reports the wrong verdict)."""
    import hashlib

    workdir = os.path.join(out, "content_refinement_workdir")

    def sha(path: str) -> str:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    stamp = {
        "job_id": job_id,
        "attempt": attempt,
        "tex_sha256": sha(os.path.join(workdir, "final_refined_paper.tex")),
        "pdf_sha256": sha(os.path.join(out, "final_paper.pdf")),
        "code_version": "double",
    }
    reports = [f for f in os.listdir(out) if f.endswith("_report.json")]
    for name in reports + ["gates_summary.json"]:
        path = os.path.join(out, name)
        with open(path, encoding="utf-8") as f:
            body = json.load(f)
        body["artifact"] = stamp
        with open(path, "w", encoding="utf-8") as f:
            json.dump(body, f)


class TestGateProvenance:
    JOB = "0b7f9d3e-6a8f-4a51-9b7c-2f4c1d5e8a90"

    def test_stale_reports_fail_when_artifacts_change(self, tmp_path):
        out = str(tmp_path / "out")
        _run_double(out, self.JOB, 1)
        worker.verify_gates(out, self.JOB, 1)  # sanity: fresh reports pass

        with open(os.path.join(out, "final_paper.pdf"), "ab") as f:
            f.write(b"\n% retouched\n")
        with pytest.raises(worker.GateStale) as exc:
            worker.verify_gates(out, self.JOB, 1)
        assert "pdf_sha256" in str(exc.value)

    def test_reports_from_another_attempt_are_rejected(self, tmp_path):
        out = str(tmp_path / "out")
        _run_double(out, self.JOB, 1)
        with pytest.raises(worker.GateStale) as exc:
            worker.verify_gates(out, self.JOB, 2)
        assert "attempt" in str(exc.value)

    def test_worker_reruns_deterministic_gates_and_catches_a_liar(self, tmp_path):
        out = str(tmp_path / "out")
        _run_double(out, self.JOB, 1)
        # The subprocess said "all pass". Insert a numbered heading (a real audit
        # defect) and re-stamp so provenance still matches.
        tex_path = os.path.join(out, "content_refinement_workdir", "final_refined_paper.tex")
        with open(tex_path, encoding="utf-8") as f:
            tex = f.read()
        with open(tex_path, "w", encoding="utf-8") as f:
            f.write(tex.replace("\\section{Intro}", "\\section{1 Intro}"))
        _restamp(out, self.JOB, 1)
        with pytest.raises(worker.GateFailed) as exc:
            worker.verify_gates(out, self.JOB, 1)
        assert "pdf_audit" in str(exc.value)

    @pytest.mark.parametrize(
        "mutate, needle",
        [
            (lambda s: s.pop("gates"), "summary.gates"),
            (lambda s: s["gates"].pop("references"), "missing="),
            (lambda s: s["gates"].update({"extra_gate": True}), "extra="),
            (lambda s: s["gates"].update({"boilerplate": "yes"}), "not a boolean"),
            (lambda s: s.update({"ok": False}), "contradicts"),
        ],
    )
    def test_summary_must_hold_exactly_seven_booleans(self, tmp_path, mutate, needle):
        out = str(tmp_path / "out")
        _run_double(out, self.JOB, 1)
        path = os.path.join(out, "gates_summary.json")
        with open(path, encoding="utf-8") as f:
            summary = json.load(f)
        mutate(summary)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f)
        with pytest.raises(worker.GateSummaryInvalid) as exc:
            worker.verify_gates(out, self.JOB, 1)
        assert needle in str(exc.value)

    def test_empty_summary_is_rejected(self, tmp_path):
        out = str(tmp_path / "out")
        _run_double(out, self.JOB, 1)
        with open(os.path.join(out, "gates_summary.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with pytest.raises(worker.GateSummaryInvalid):
            worker.verify_gates(out, self.JOB, 1)

    def test_a_gate_that_crashed_is_recorded_failed(self, tmp_path):
        """A gate raising inside the stage yields ok=false, never a pass."""
        from methods import gates as gates_mod

        base = tmp_path / "run"
        (base / "fig").mkdir(parents=True)
        pdf = base / "final_paper.pdf"
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        with open(pdf, "wb") as f:
            writer.write(f)
        (base / "content_refinement_workdir").mkdir()
        tex = "\\documentclass{article}\\begin{document}See \\cite{k}.\\begin{thebibliography}{1}\\bibitem{k} A. Author. \\newblock T. \\newblock \\emph{V}, 2020.\\end{thebibliography}\\end{document}"
        (base / "content_refinement_workdir" / "final_refined_paper.tex").write_text(tex)

        original = gates_mod.gate_plagiarism
        gates_mod.gate_plagiarism = lambda *a, **k: 1 / 0
        try:
            summary = gates_mod.run_quality_gates(
                base_dir=str(base),
                tex=tex,
                sources=[("x", "y")],
                user_idea="i",
                user_log="l",
                model_name="m",
            )
        finally:
            gates_mod.gate_plagiarism = original
        assert summary["gates"]["plagiarism"] is False
        assert summary["ok"] is False
        report = json.loads((base / "plagiarism_report.json").read_text())
        assert report["issues"][0]["type"] == "gate_error"


# ---------------------------------------------------------------------------
# Phase 4: credit refund rules
# ---------------------------------------------------------------------------


def ledger_rows(conn, run_id: str) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT delta, reason FROM usage_ledger WHERE run_id = %s ORDER BY created_at",
            (run_id,),
        )
        return cur.fetchall()


class TestRefund:
    def _seed_with_credit(self, conn, tmp_path, **seed_kwargs):
        """Seed a run and write the -1 consume row that startRun normally writes."""
        s = seed(conn, tmp_path, **seed_kwargs)
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO usage_ledger (user_id, run_id, delta, reason) "
                "VALUES (%s, %s, -1, 'run')",
                (s["user_id"], s["run_id"]),
            )
        conn.commit()
        return s

    def test_platform_failure_refunds(self, conn, tmp_path):
        """Worker crash / pipeline bug (failure_class=platform) refunds once."""
        s = self._seed_with_credit(conn, tmp_path)
        job = claimed(conn)
        outcome = worker.process_job(
            conn, job, config=cfg(), command=command_for(s["output_dir"], "exit1")
        )
        assert outcome == "failed"

        row = run_row(conn, s["run_id"])
        assert row["failure_class"] == "platform"
        assert row["outputs"]["credit_refunded"] is True

        rows = ledger_rows(conn, s["run_id"])
        deltas = [r["delta"] for r in rows]
        assert deltas == [-1, 1], f"expected [-1, 1], got {deltas}"
        refund = [r for r in rows if r["delta"] == 1][0]
        assert "refund" in refund["reason"]

    def test_user_byok_no_refund(self, conn, tmp_path):
        """AuthInvalid (failure_class=user_byok) never refunds."""
        s = self._seed_with_credit(conn, tmp_path, with_byok=False)
        job = claimed(conn)
        outcome = worker.process_job(conn, job, config=cfg())
        assert outcome == "failed"

        row = run_row(conn, s["run_id"])
        assert row["failure_class"] == "user_byok"
        assert row["outputs"]["credit_refunded"] is False

        rows = ledger_rows(conn, s["run_id"])
        deltas = [r["delta"] for r in rows]
        assert deltas == [-1], f"expected [-1], got {deltas}"

    def test_user_input_no_refund(self, conn, tmp_path):
        """User-input invalid (failure_class=user_input) never refunds."""
        s = self._seed_with_credit(conn, tmp_path)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE runs SET inputs = %s WHERE id = %s",
                (json.dumps({"topic": "x"}), s["run_id"]),
            )
        conn.commit()
        job = claimed(conn)
        outcome = worker.process_job(conn, job, config=cfg())
        assert outcome == "failed"

        row = run_row(conn, s["run_id"])
        assert row["failure_class"] == "user_input"
        assert row["outputs"]["credit_refunded"] is False

        rows = ledger_rows(conn, s["run_id"])
        deltas = [r["delta"] for r in rows]
        assert deltas == [-1], f"expected [-1], got {deltas}"

    def test_double_refund_is_noop(self, conn, tmp_path):
        """refund_run is idempotent: a second call inserts no extra +1 row."""
        s = seed(conn, tmp_path)

        # Insert the -1 consume row that startRun normally writes.
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO usage_ledger (user_id, run_id, delta, reason) "
                "VALUES (%s, %s, -1, 'run')",
                (s["user_id"], s["run_id"]),
            )
        conn.commit()

        # Claim the job so it is 'running' and owned by this worker.
        job = claimed(conn)
        assert job is not None

        # First refund: succeeds.
        assert worker.refund_run(
            conn,
            s["run_id"],
            s["user_id"],
            job["job_id"],
            "test-worker",
            "refund: platform",
        ) is True

        rows = ledger_rows(conn, s["run_id"])
        assert [r["delta"] for r in rows] == [-1, 1]

        # Second refund: idempotent no-op (already refunded).
        assert worker.refund_run(
            conn,
            s["run_id"],
            s["user_id"],
            job["job_id"],
            "test-worker",
            "refund: double",
        ) is False

        rows = ledger_rows(conn, s["run_id"])
        assert [r["delta"] for r in rows] == [-1, 1]

    def test_reclaimed_run_consumes_exactly_one_credit(self, conn, tmp_path):
        """Worker killed mid-run: another worker reclaims after lease expiry and
        the run consumes exactly one credit (no refund, no double spend)."""
        s = self._seed_with_credit(conn, tmp_path)
        job = claimed(conn)  # test-worker owns it, status='running'

        # Simulate the first worker dying: expire its lease far in the past.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id = %s",
                (job["job_id"],),
            )
        conn.commit()

        # A rival worker claims the expired lease and finishes the run.
        rival_job = worker.claim_job(conn, datetime.now(timezone.utc), worker_id="rival")
        assert rival_job is not None
        assert rival_job["job_id"] == job["job_id"]

        outcome = worker.process_job(
            conn,
            rival_job,
            config=cfg(worker_id="rival"),
            command=command_for(s["output_dir"], "success"),
        )
        assert outcome == "succeeded"

        # Exactly one credit consumed: the original -1, no refund (succeeded).
        rows = ledger_rows(conn, s["run_id"])
        assert [r["delta"] for r in rows] == [-1], (
            f"expected [-1], got {[r['delta'] for r in rows]}"
        )
