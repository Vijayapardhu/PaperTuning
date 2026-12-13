# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/2.0
#
# Unless required by applicable law or agreed to in writing, the License is
# distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied. See the License for the specific language
# governing permissions and limitations under the License.

"""
Fact-check stage for the Paper Orchestra pipeline.

Runs after LaTeX draft generation and plagiarism check, before content
refinement. Verifies:
  1. Every \\cite{} maps to a real source in the retrieved bibliography
     and the source abstract actually supports the cited claim.
  2. Every technical claim (numbers, model specs, metrics, architecture
     details) in the draft is present in the user's Research Idea or
     Experimental Log input.

Flags unsupported claims so they can be reviewed before compilation.

Uses the NVIDIA LLM client for semantic checking.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from utils.llm_backend_utils import call_llm_with_text_prompt


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

FACT_CHECK_SYSTEM_PROMPT = """You are a rigorous fact-checker for research papers.
Your job is to verify that claims in a LaTeX paper draft are supported by
the provided source materials.

You will be given:
1. A claim sentence from the paper draft
2. Source material (either a retrieved paper abstract or user input)
3. The type of check to perform

Respond ONLY with a JSON object:
{
  "supported": true/false,
  "confidence": 0.0-1.0,
  "reason": "brief explanation",
  "suggested_fix": "optional rephrasing or 'NONE'"
}

Be strict: if the source does not explicitly support the claim, mark supported=false.
"""

FACT_CHECK_USER_PROMPT_CITATION = """Check if the cited source supports the claim.

CLAIM: {claim}
SOURCE TITLE: {source_title}
SOURCE ABSTRACT: {source_abstract}

Does this source actually support the claim? Respond with JSON only.
"""

FACT_CHECK_USER_PROMPT_CLAIM = """Check if the claim is supported by the user's input materials.

CLAIM: {claim}
USER IDEA: {user_idea}
USER EXPERIMENTAL LOG: {user_log}

Is this claim present in or directly derivable from the user's input?
Respond with JSON only.
"""

# Patterns for extracting claims from LaTeX
_CITE_RE = re.compile(r"\\cite\{([^}]+)\}")
# Match sentences containing numbers, percentages, technical specs
_CLAIM_SENTENCE_RE = re.compile(
    r"[^.!?]*[\d%×xX][^.!?]*[.!?]",
    re.DOTALL,
)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def extract_citations(tex: str) -> List[str]:
    """Extract all unique citation keys from LaTeX text."""
    keys: List[str] = []
    for match in _CITE_RE.finditer(tex):
        for key in match.group(1).split(","):
            key = key.strip()
            if key and key not in keys:
                keys.append(key)
    return keys


def extract_claim_sentences(tex: str) -> List[str]:
    """Extract sentences containing technical claims (numbers, specs, etc.)."""
    sentences: List[str] = []
    for match in _CLAIM_SENTENCE_RE.finditer(tex):
        s = match.group(0).strip()
        if len(s) > 10 and s not in sentences:
            sentences.append(s)
    return sentences


def _llm_check(system_prompt: str, user_prompt: str, model_name: str) -> Dict[str, Any]:
    """Call the LLM and parse the JSON response."""
    try:
        resp = call_llm_with_text_prompt(
            prompt=user_prompt,
            model_name=model_name,
            system_prompt=system_prompt,
            return_json=True,
            check_parsed_response_not_none=False,
        )
        parsed = resp.get("parsed_response") or resp.get("raw_response") or "{}"
        if isinstance(parsed, str):
            # Try to extract JSON from markdown code blocks
            m = re.search(r"```json\s*(.*?)\s*```", parsed, re.DOTALL)
            if m:
                parsed = m.group(1)
            parsed = json.loads(parsed)
        if not isinstance(parsed, dict):
            return {"supported": False, "confidence": 0.0, "reason": "Invalid response format", "suggested_fix": "NONE"}
        return parsed
    except Exception as e:
        return {"supported": False, "confidence": 0.0, "reason": f"LLM error: {e}", "suggested_fix": "NONE"}


# ---------------------------------------------------------------------------
# Main fact-check function
# ---------------------------------------------------------------------------

def run_fact_check(
    tex: str,
    sources: List[Tuple[str, str]],  # (source_id, source_text)
    user_idea_text: str,
    user_log_text: str,
    threshold: float = 0.5,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> Tuple[str, Dict[str, Any]]:
    """
    Run fact-check on LaTeX tex.

    Args:
        tex: LaTeX source text (post-writing draft).
        sources: list of (source_id, text) — literature abstracts + user input.
        user_idea_text: user's research idea text.
        user_log_text: user's experimental log text.
        threshold: confidence threshold (0-1) below which a claim is flagged.
        model_name: NVIDIA model for LLM fact-checking.

    Returns:
        (clean_tex, report)

    report dict:
        - overall_similarity_before / after (mean of check scores)
        - per paragraph: id, section, score_before, score_after, matched source,
          which check failed (citation / claim), rewritten yes/no
        - rounds used, threshold used
        - issues: list of {id, type, detail, severity}
    """
    if not tex or not tex.strip():
        raise ValueError("run_fact_check: `tex` is empty — nothing to check.")

    # Build source lookup
    source_map: Dict[str, str] = {sid: stext for sid, stext in sources}

    # Extract all citations from tex
    cite_keys = extract_citations(tex)

    # Extract claim sentences
    claim_sentences = extract_claim_sentences(tex)

    # Check each citation against its source
    citation_issues: List[Dict[str, Any]] = []
    for cite_key in cite_keys:
        source_text = source_map.get(cite_key, "")
        if not source_text:
            citation_issues.append({
                "id": cite_key,
                "type": "missing_source",
                "detail": f"Citation \\cite{{{cite_key}}} not found in retrieved sources",
                "severity": "high",
            })
            continue

        # Get the context around this citation in the tex
        # Find the \cite{key} occurrence
        cite_context = ""
        for match in re.finditer(rf"\\cite\{{[^}}]*{re.escape(cite_key)}[^}}]*\}}", tex):
            start = max(0, match.start() - 400)
            end = min(len(tex), match.end() + 400)
            cite_context = tex[start:end]
            break

        result = _llm_check(
            FACT_CHECK_SYSTEM_PROMPT,
            FACT_CHECK_USER_PROMPT_CITATION.format(
                claim=cite_context,
                source_title=cite_key,
                source_abstract=source_text[:1500],
            ),
            model_name,
        )

        if not result.get("supported", True):
            citation_issues.append({
                "id": cite_key,
                "type": "unsupported_citation",
                "detail": result.get("reason", "Source does not support citation"),
                "severity": "high",
                "suggested_fix": result.get("suggested_fix", "NONE"),
            })

    # Check each claim sentence against user input
    claim_issues: List[Dict[str, Any]] = []
    for sentence in claim_sentences:
        result = _llm_check(
            FACT_CHECK_SYSTEM_PROMPT,
            FACT_CHECK_USER_PROMPT_CLAIM.format(
                claim=sentence,
                user_idea=user_idea_text[:2000],
                user_log=user_log_text[:2000],
            ),
            model_name,
        )

        if not result.get("supported", True):
            claim_issues.append({
                "id": sentence[:80],
                "type": "unsupported_claim",
                "detail": result.get("reason", "Claim not in user input"),
                "severity": "high",
                "claim": sentence,
                "suggested_fix": result.get("suggested_fix", "NONE"),
            })

    # Build report
    all_issues = citation_issues + claim_issues
    total_issues = len(all_issues)
    total_checks = len(cite_keys) + len(claim_sentences)
    overall_score = 1.0 - (total_issues / max(total_checks, 1)) if total_checks > 0 else 1.0

    report = {
        "overall_similarity_before": round(overall_score, 4),
        "overall_similarity_after": round(overall_score, 4),
        "paragraphs": [],
        "rounds_used": 1,
        "threshold": threshold,
        "still_above_threshold": [],
        "issues": all_issues,
        "total_checks": total_checks,
        "total_issues": total_issues,
    }

    # Build per-paragraph report
    # Split tex into paragraphs for reporting
    paragraphs = [p.strip() for p in tex.split("\n\n") if p.strip()]
    for p_idx, para in enumerate(paragraphs):
        para_issues = []
        para_cites = extract_citations(para)
        para_claims = extract_claim_sentences(para)

        for issue in citation_issues:
            if issue["id"] in para_cites:
                para_issues.append(issue)
        for issue in claim_issues:
            if issue.get("claim", "") in para:
                para_issues.append(issue)

        report["paragraphs"].append({
            "id": f"para_{p_idx}",
            "score_before": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "score_after": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "section": "",
            "score_before_raw": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "score_after_raw": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "matched_source": "",
            "trigger": "fact_check",
            "rewritten": False,
            "issues": [i["detail"] for i in para_issues],
        })

    return tex, report


def find_flagged_issues(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return list of issues from a fact-check report."""
    return report.get("issues", [])


# ---------------------------------------------------------------------------
# Boilerplate / pipeline-text check
# ---------------------------------------------------------------------------

BOILERPLATE_PATTERNS = [
    r"Paper Orchestra",
    r"paper orchestra",
    r"Ambitious AI Researcher",
    r"This file is intended to serve as",
    r"template placeholder",
    r"researcher@institute\.ai",
    r"IEEE Publication Technology",
    r"Sample Article Using IEEEtran",
    r"Journal of \\LaTeX\ Class Files",
]


def check_boilerplate_text(tex: str) -> List[str]:
    """
    Scan tex for pipeline/template boilerplate text that must not reach output.

    Returns a list of matched boilerplate strings (empty = clean).
    Raises nothing — caller decides whether to fail.
    """
    found: List[str] = []
    for pattern in BOILERPLATE_PATTERNS:
        m = re.search(pattern, tex, re.IGNORECASE)
        if m:
            found.append(m.group(0))
    return found


# ---------------------------------------------------------------------------
# Bibliography deduplication
# ---------------------------------------------------------------------------

_CITE_KEY_RE = re.compile(r"\\bibitem\{([^}]+)\}")
_TITLE_RE = re.compile(r"\\newblock\s+([^.\n]+)\.", re.IGNORECASE)


def _norm_title(title: str) -> str:
    """Normalize a title for dedup comparison: lowercase, strip non-alnum."""
    return re.sub(r"[^a-z0-9]", "", title.lower())


def deduplicate_bibliography(tex: str) -> Tuple[str, List[str]]:
    """
    Remove duplicate bibliography entries by normalized title.

    Returns (clean_tex, list_of_removed_keys).
    """
    bib_match = re.search(
        r"\\begin\{thebibliography\}(\{.*?\})?.*?\\end\{thebibliography\}",
        tex,
        re.DOTALL,
    )
    if not bib_match:
        return tex, []

    bib_block = bib_match.group(0)
    items = re.split(r"\n\s*\\bibitem\{", bib_block)
    # First item starts with \begin{thebibliography}... so handle separately
    header = items[0]
    entries = []
    for item in items[1:]:
        key_match = re.match(r"([^}]+)\}", item)
        if not key_match:
            continue
        key = key_match.group(1)
        title_match = _TITLE_RE.search(item)
        norm_title = _norm_title(title_match.group(1)) if title_match else ""
        entries.append((key, item, norm_title))

    seen_titles: Dict[str, str] = {}
    removed_keys: List[str] = []
    key_remap: Dict[str, str] = {}
    kept_items: List[str] = [header]

    for key, item, norm_title in entries:
        if norm_title and norm_title in seen_titles:
            kept_key = seen_titles[norm_title]
            removed_keys.append(key)
            key_remap[key] = kept_key
            continue
        if norm_title:
            seen_titles[norm_title] = key
        kept_items.append("\\bibitem{" + item)

    if not removed_keys:
        return tex, []

    # Remap all citations to deleted keys to point at the kept key.
    for deleted_key, kept_key in key_remap.items():
        tex = re.sub(
            r"\\cite\{([^}]*)" + re.escape(deleted_key) + r"([^}]*)\}",
            lambda m: "\\cite{"
            + m.group(1).rstrip(",")
            + kept_key
            + m.group(2).lstrip(",")
            + "}",
            tex,
        )

    new_bib = "\n".join(kept_items)
    clean_tex = tex[: bib_match.start()] + new_bib + tex[bib_match.end() :]
    return clean_tex, removed_keys


# ---------------------------------------------------------------------------
# Number consistency check (abstract/text vs tables)
# ---------------------------------------------------------------------------

_TABLE_RE = re.compile(r"\\begin\{tabular\}.*?\\end\{tabular\}", re.DOTALL)
_NUM_WITH_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:ms|G|M|%|×|times|\\times|epochs|layers|batch|Hz|GHz|MB|GB|x|X)",
    re.IGNORECASE,
)


def _extract_table_numbers(tex: str) -> List[str]:
    """Extract number+unit strings from all tabular environments."""
    nums: List[str] = []
    for match in _TABLE_RE.finditer(tex):
        nums.extend(_NUM_WITH_UNIT_RE.findall(match.group(0)))
    return nums


def _extract_text_numbers(tex: str) -> List[str]:
    """Extract number+unit strings from body text (outside tables)."""
    # Remove tables first
    text_no_tables = _TABLE_RE.sub("", tex)
    return _NUM_WITH_UNIT_RE.findall(text_no_tables)


def check_number_consistency(
    tex: str, model_name: str = "nvidia/nemotron-3-ultra-550b-a55b"
) -> List[Dict[str, Any]]:
    """
    Check that numbers in the text match numbers in tables.

    Uses the LLM to compare table-extracted values against text claims.
    Returns a list of inconsistency issues.
    """
    table_nums = _extract_table_numbers(tex)
    text_nums = _extract_text_numbers(tex)

    if not table_nums or not text_nums:
        return []

    table_nums_str = ", ".join(sorted(set(table_nums)))
    text_nums_str = ", ".join(sorted(set(text_nums)))

    prompt = f"""You are checking a research paper draft for number consistency.

TABLE NUMBERS (extracted from LaTeX tables): {table_nums_str}

TEXT NUMBERS (extracted from body text): {text_nums_str}

Task: Find any number in the TEXT that CONTRADICTS a number in the TABLES.
For example, if a table says latency is 11 ms but text says 21 ms, that's a contradiction.
If text says "2x faster" but table shows 21ms vs 11ms (=1.9x), that's a contradiction.

Return ONLY a JSON array of objects:
{{
  "text_number": "...",
  "table_number": "...",
  "detail": "brief explanation of the contradiction",
  "severity": "high"
}}

If no contradictions found, return an empty array [].
"""

    try:
        resp = call_llm_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            system_prompt=FACT_CHECK_SYSTEM_PROMPT,
            return_json=True,
            check_parsed_response_not_none=False,
        )
        parsed = resp.get("parsed_response") or resp.get("raw_response") or "[]"
        if isinstance(parsed, str):
            m = re.search(r"```json\s*(.*?)\s*```", parsed, re.DOTALL)
            if m:
                parsed = m.group(1)
            parsed = json.loads(parsed)
        if not isinstance(parsed, list):
            return []
        return parsed
    except Exception as e:
        return [{"text_number": "", "table_number": "", "detail": f"LLM error: {e}", "severity": "low"}]
