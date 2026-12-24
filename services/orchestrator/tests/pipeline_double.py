"""A controllable stand-in for paper_writing_cli.py, used only by tests.

Production code never references this file; the worker is given it through the
`command=` dependency-injection seam.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

# Mirrors methods/gates.py: report file per gate, plus the summary the worker
# requires before it will mark a run succeeded.
GATES = (
    "boilerplate",
    "references",
    "pdf_audit",
    "plagiarism",
    "number_consistency",
    "number_provenance",
    "fact_check",
)
REPORTS = {
    "boilerplate": "boilerplate_report.json",
    "references": "references_report.json",
    "pdf_audit": "audit_report.json",
    "plagiarism": "plagiarism_report.json",
    "number_consistency": "number_consistency_report.json",
    "number_provenance": "number_provenance_report.json",
    "fact_check": "fact_check_report.json",
}


def write_gates(out: str, fail: str | None = None, skip: str | None = None) -> None:
    import hashlib

    os.makedirs(out, exist_ok=True)
    workdir = os.path.join(out, "content_refinement_workdir")
    os.makedirs(workdir, exist_ok=True)
    tex_path = os.path.join(workdir, "final_refined_paper.tex")
    if not os.path.exists(tex_path):
        with open(tex_path, "w", encoding="utf-8") as f:
            f.write(
                "\\documentclass{article}\n"
                "\\begin{document}\n"
                "\\section{Intro} See \\cite{k}.\n"
                "\\begin{thebibliography}{1}\n"
                "\\bibitem{k} A. Author. \\newblock T. \\newblock \\emph{V}, 2020.\n"
                "\\end{thebibliography}\n"
                "\\end{document}\n"
            )
    pdf_path = os.path.join(out, "final_paper.pdf")
    if not os.path.exists(pdf_path):
        from pypdf import PdfWriter

        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        with open(pdf_path, "wb") as f:
            writer.write(f)

    def sha(path: str) -> str | None:
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    from_env = os.environ.get("PAPER_ATTEMPT")
    stamp = {
        "job_id": os.environ.get("PAPER_JOB_ID"),
        "attempt": int(from_env) if from_env else None,
        "tex_sha256": sha(tex_path),
        "pdf_sha256": sha(pdf_path),
        "code_version": "double",
    }

    summary_gates = {}
    for gate in GATES:
        passed = gate != fail
        summary_gates[gate] = passed
        if gate == skip:
            continue  # simulate the gate stage not having run this gate
        with open(os.path.join(out, REPORTS[gate]), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "gate": gate,
                    "ok": passed,
                    "artifact": stamp,
                    "issues": [] if passed else [{"type": "double_gate_failure"}],
                },
                f,
            )
    with open(os.path.join(out, "gates_summary.json"), "w", encoding="utf-8") as f:
        json.dump({"ok": all(summary_gates.values()), "gates": summary_gates, "artifact": stamp}, f)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--mode",
        default="success",
        choices=["success", "heartbeat", "stall", "exit1", "missing_pdf"],
    )
    parser.add_argument("--tick-seconds", type=float, default=0.2)
    parser.add_argument("--duration", type=float, default=1.0)
    parser.add_argument("--fail-gate", default=None)
    parser.add_argument("--skip-gate", default=None)
    parser.add_argument(
        "--recheck-gates",
        action="store_true",
        default=False,
        help="Simulate a gates-only re-check: no writer, exit 3 if --fail-gate is set, else 0.",
    )
    args = parser.parse_args()

    out = args.output_dir
    os.makedirs(out, exist_ok=True)

    def touch(step: str, i: int = 0) -> None:
        with open(os.path.join(out, "checkpoint.json"), "w", encoding="utf-8") as f:
            json.dump(
                {"sid": "double", "s": time.time(), "u": time.time(), "last": step, "steps": {}, "i": i},
                f,
            )

    if args.mode == "exit1":
        print("double: exiting 1", flush=True)
        return 1

    if args.mode == "stall":
        touch("started")
        print("double: stalling with no progress", flush=True)
        while True:
            time.sleep(1)

    if args.recheck_gates:
        # Gates-only re-check: no writer, no new output. Exit 3 if --fail-gate
        # is set (gates still fail), else 0 (all gates pass).
        if args.fail_gate:
            print("double: re-check gates still fail", flush=True)
            return 3
        print("double: re-check gates pass", flush=True)
        return 0

    if args.mode == "missing_pdf":
        touch("started")
        touch("done")
        print("double: finished without a PDF", flush=True)
        return 0

    if args.mode == "heartbeat":
        ticks = max(1, int(args.duration / max(args.tick_seconds, 0.05)))
        for i in range(ticks):
            touch("tick", i)
            print(f"double: tick {i}", flush=True)
            time.sleep(args.tick_seconds)
        write_gates(out, fail=args.fail_gate, skip=args.skip_gate)
        return 0

    touch("started")
    time.sleep(0.1)
    touch("done")
    write_gates(out, fail=args.fail_gate, skip=args.skip_gate)
    print("double: success", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())