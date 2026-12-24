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

"""Quality gates: plagiarism, number consistency, fact check + the deterministic three.

Every gate writes ``<base_dir>/<report>.json`` stamped with the artifacts' hashes
(see methods/artifacts.py) and a strict ``gates_summary.json``. Gates verify; they
never rewrite text. The orchestrator re-runs the deterministic gates itself.
"""

from __future__ import annotations

import json
import os
import os.path as osp
import traceback
from typing import Any

from methods.artifacts import final_pdf_path, final_tex_path, provenance
from methods.deterministic_gates import (  # noqa: F401 - re-exported for callers
    gate_boilerplate,
    gate_completeness,
    gate_pdf_audit,
    gate_references,
)
from utils.fact_check import check_number_consistency, check_number_provenance, run_fact_check
from utils.plagiarism import SourceIndex, extract_prose, find_flagged

SUMMARY_GATES = (
    "boilerplate",
    "references",
    "pdf_audit",
    "plagiarism",
    "number_consistency",
    "number_provenance",
    "fact_check",
    "completeness",
)

REPORT_FILES = {
    "boilerplate": "boilerplate_report.json",
    "references": "references_report.json",
    "pdf_audit": "audit_report.json",
    "plagiarism": "plagiarism_report.json",
    "number_consistency": "number_consistency_report.json",
    "number_provenance": "number_provenance_report.json",
    "fact_check": "fact_check_report.json",
    "completeness": "completeness_report.json",
}

REQUIRED_REPORTS = tuple(
    REPORT_FILES[name]
    for name in ("plagiarism", "fact_check", "number_consistency", "number_provenance", "references", "pdf_audit")
)


class SummaryInvalid(ValueError):
    """gates_summary.json does not contain exactly the gates in SUMMARY_GATES with booleans."""


def validate_summary(summary: object) -> dict[str, bool]:
    if not isinstance(summary, dict):
        raise SummaryInvalid("summary is not an object")
    gates = summary.get("gates")
    if not isinstance(gates, dict):
        raise SummaryInvalid("summary.gates is not an object")
    if set(gates) != set(SUMMARY_GATES):
        missing = sorted(set(SUMMARY_GATES) - set(gates))
        extra = sorted(set(gates) - set(SUMMARY_GATES))
        raise SummaryInvalid(f"gate names differ: missing={missing} extra={extra}")
    for name, value in gates.items():
        if not isinstance(value, bool):
            raise SummaryInvalid(f"gate {name!r} is not a boolean: {value!r}")
    if not isinstance(summary.get("ok"), bool):
        raise SummaryInvalid("summary.ok is not a boolean")
    if summary["ok"] != all(gates.values()):
        raise SummaryInvalid("summary.ok contradicts the per-gate results")
    return gates


# ---------------------------------------------------------------------------
# Plagiarism (verify-only)
# ---------------------------------------------------------------------------
def gate_plagiarism(tex: str, sources: list[tuple[str, str]], threshold: float) -> dict:
    if not sources:
        return {
            "gate": "plagiarism",
            "ok": False,
            "issues": [
                {
                    "type": "missing_sources",
                    "detail": "no literature abstracts available to compare against",
                }
            ],
        }
    prose = extract_prose(tex)
    index = SourceIndex()
    for source_id, text in sources:
        index.add(source_id, text)
    index.build()
    flagged = find_flagged(prose, index, threshold)
    issues = [
        {
            "type": "similar_paragraph",
            "score": item["score"],
            "source_id": item["source_id"],
            "trigger": item["trigger"],
            "threshold_applied": item["threshold_applied"],
            "detail": item["paragraph"]["text"][:160],
        }
        for item in flagged
    ]
    return {
        "gate": "plagiarism",
        "ok": not issues,
        "paragraphs": len(prose),
        "threshold": threshold,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# Number consistency / fact check (LLM-backed)
# ---------------------------------------------------------------------------
def gate_number_consistency(tex: str, model_name: str) -> dict:
    issues = check_number_consistency(tex=tex, model_name=model_name)
    return {"gate": "number_consistency", "ok": not issues, "issues": issues}


def gate_number_provenance(
    tex: str,
    user_idea: str,
    user_log: str,
    sources: list[tuple[str, str]] | None = None,
) -> dict:
    issues = check_number_provenance(
        tex=tex, user_idea_text=user_idea, user_log_text=user_log, sources=sources
    )
    return {"gate": "number_provenance", "ok": not issues, "issues": issues}


def gate_fact_check(
    tex: str,
    sources: list[tuple[str, str]],
    user_idea: str,
    user_log: str,
    threshold: float,
    model_name: str,
    paper_title: str | None = None,
) -> dict:
    _, report = run_fact_check(
        tex=tex,
        sources=sources,
        user_idea_text=user_idea,
        user_log_text=user_log,
        threshold=threshold,
        model_name=model_name,
        paper_title=paper_title,
    )
    issues = report.get("issues", [])
    return {"gate": "fact_check", "ok": not issues, "issues": issues}


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def run_quality_gates(
    *,
    base_dir: str,
    tex: str,
    sources: list[tuple[str, str]],
    user_idea: str,
    user_log: str,
    model_name: str,
    job_id: str | None = None,
    attempt: int | None = None,
    plagiarism_threshold: float = 0.25,
    fact_check_threshold: float = 0.5,
    compile_log_path: str | None = None,
    paper_title: str | None = None,
) -> dict:
    stamp = provenance(base_dir, job_id, attempt)
    results: dict[str, dict] = {}

    def run(name: str, fn) -> None:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing gate is a failed gate
            result = {
                "gate": name,
                "ok": False,
                "issues": [
                    {
                        "type": "gate_error",
                        "detail": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc()[-2000:],
                    }
                ],
            }
        result["artifact"] = stamp
        with open(osp.join(base_dir, REPORT_FILES[name]), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        results[name] = result

    run("boilerplate", lambda: gate_boilerplate(tex))
    run("references", lambda: gate_references(tex, base_dir))
    run(
        "pdf_audit",
        lambda: gate_pdf_audit(
            base_dir, tex, pdf_path=final_pdf_path(base_dir), compile_log_path=compile_log_path
        ),
    )
    run("plagiarism", lambda: gate_plagiarism(tex, sources, plagiarism_threshold))
    run("number_consistency", lambda: gate_number_consistency(tex, model_name))
    run(
        "number_provenance",
        lambda: gate_number_provenance(tex, user_idea, user_log, sources),
    )
    run(
        "fact_check",
        lambda: gate_fact_check(
            tex,
            sources,
            user_idea,
            user_log,
            fact_check_threshold,
            model_name,
            paper_title=paper_title,
        ),
    )
    run("completeness", lambda: gate_completeness(tex, base_dir))

    summary = {
        "ok": all(result["ok"] for result in results.values()),
        "gates": {name: bool(result["ok"]) for name, result in results.items()},
        "issue_counts": {name: len(result.get("issues", [])) for name, result in results.items()},
        "artifact": stamp,
        "tex": osp.relpath(final_tex_path(base_dir), base_dir).replace(os.sep, "/"),
    }
    validate_summary(summary)
    with open(osp.join(base_dir, "gates_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    return summary


# ---------------------------------------------------------------------------
# Unverified-claims extraction (for the unverified-claims table)
# ---------------------------------------------------------------------------

UNVERIFIED_ISSUE_TYPES = {
    "unsupported_claim",
    "unsupported_detail",
    "unexplained_number",
    "unsupported_citation",
    "llm_error",
}


def extract_unverified_claims(
    base_dir: str, tex: str
) -> list[dict[str, Any]]:
    """Extract unverified claims from gate report files.

    Reads fact_check_report.json and number_provenance_report.json and
    returns a list of unverified claims with location info (section, paragraph
    text, issue type, reason). These are the claims that block run completion
    until resolved (confirm / remove / generalize).
    """
    claims: list[dict[str, Any]] = []

    for report_name in ("fact_check_report.json", "number_provenance_report.json"):
        path = osp.join(base_dir, report_name)
        if not osp.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                report = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue

        for issue in report.get("issues", []):
            if issue.get("type") not in UNVERIFIED_ISSUE_TYPES:
                continue
            claims.append(
                {
                    "location": issue.get("claim", issue.get("detail", ""))[:200],
                    "section": issue.get("section", ""),
                    "text": issue.get("claim", issue.get("detail", ""))[:500],
                    "reason": issue.get("detail", ""),
                    "status": "unresolved",
                }
            )

    return claims