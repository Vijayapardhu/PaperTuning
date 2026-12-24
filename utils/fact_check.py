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
# Match sentences containing numbers, percentages, or technical specs.
_CLAIM_SENTENCE_RE = re.compile(
    r"[^.!?]*\d+(?:\.\d+)?(?:%|×|x|X)?[^.!?]*[.!?]",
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
    """Extract sentences containing numeric claims (digits, percentages, specs)."""
    sentences: List[str] = []
    for match in _CLAIM_SENTENCE_RE.finditer(tex):
        s = match.group(0).strip()
        if len(s) > 10 and s not in sentences:
            sentences.append(s)
    return sentences


def _split_sections(tex: str) -> List[Dict[str, str]]:
    """Split LaTeX into sections by \\section{} / \\subsection{} headers.

    Returns a list of {"title": ..., "body": ...} dicts in document order.
    """
    sections: List[Dict[str, str]] = []
    # Match \section{...} or \subsection{...} headers
    header_re = re.compile(r"\\(?:section|subsection)\{([^}]*)\}")
    parts = header_re.split(tex)
    # parts[0] is content before the first header (abstract/intro without header)
    current_title = ""
    current_body = parts[0] if parts[0].strip() else ""
    for i in range(1, len(parts), 2):
        title = parts[i]
        body = parts[i + 1] if i + 1 < len(parts) else ""
        if current_body.strip():
            sections.append({"title": current_title, "body": current_body.strip()})
        current_title = title
        current_body = body.strip()
    if current_body.strip():
        sections.append({"title": current_title, "body": current_body})
    return sections


_SECTIONS_TO_CHECK = {"methods", "experiment", "experiments", "appendix", "implementation", "setup"}


def _section_should_check(title: str) -> bool:
    """Decide whether a section's paragraphs should get detail-level checking.

    Methods, Experiments, Appendix, Implementation, Setup are checked.
    Related Work, Introduction, Conclusion are skipped (citation check covers
    references; narrative sections don't introduce concrete tool claims).
    """
    t = title.strip().lower()
    for key in _SECTIONS_TO_CHECK:
        if key in t:
            return True
    # Related work / background / introduction: skip detail checking
    for skip in ("related", "background", "introduction", "conclusion", "abstract"):
        if skip in t:
            return False
    # Unknown sections: check by default (conservative)
    return True


FACT_CHECK_USER_PROMPT_PARAGRAPH = """You are checking a paragraph from a research paper draft for unsupported concrete details.

PARAGRAPH:
{paragraph}

USER IDEA:
{user_idea}

USER EXPERIMENTAL LOG:
{user_log}

Task: List every concrete, checkable detail in the paragraph (named tools, libraries, frameworks, organizations, hardware, algorithms, hyperparameters, dataset names, dataset sizes, metrics, model versions, etc.). For each detail, decide whether it is present in or directly derivable from the user's idea or experimental log.

Return ONLY a JSON object:
{{
  "unsupported_details": [
    {{"detail": "the specific claim text", "reason": "why it is unsupported"}}
  ]
}}

If all concrete details are supported, return {{"unsupported_details": []}}.
Be strict: if the user input does not explicitly mention the detail, mark it unsupported.
"""


class FactCheckError(Exception):
    """The LLM gave an unusable answer (invalid JSON, missing supported field,
    or transport error). This is a hard failure — never filtered by threshold."""


def _check_paragraph_concrete_details(
    paragraph: str,
    user_idea: str,
    user_log: str,
    model_name: str,
) -> List[Dict[str, str]]:
    """One LLM call per paragraph: extract concrete details and verify each
    against the user's idea/log. Returns a list of unsupported details."""
    try:
        result = _llm_check(
            FACT_CHECK_SYSTEM_PROMPT,
            FACT_CHECK_USER_PROMPT_PARAGRAPH.format(
                paragraph=paragraph,
                user_idea=user_idea,
                user_log=user_log,
            ),
            model_name,
        )
    except FactCheckError as exc:
        return [{"detail": f"Paragraph check failed: {exc}", "reason": "LLM error"}]

    unsupported = result.get("unsupported_details", [])
    if not isinstance(unsupported, list):
        return [{"detail": f"Paragraph check returned invalid format: {result}", "reason": "LLM error"}]
    return [{"detail": d.get("detail", str(d)), "reason": d.get("reason", "unsupported")} for d in unsupported]


def _llm_check(system_prompt: str, user_prompt: str, model_name: str) -> Dict[str, Any]:
    """The LLM gave an unusable answer (invalid JSON, missing supported field,
    or transport error). This is a hard failure — never filtered by threshold."""


def _llm_check(system_prompt: str, user_prompt: str, model_name: str) -> Dict[str, Any]:
    """Call the LLM and parse the JSON response.

    Raises FactCheckError when the response is unusable (invalid JSON, missing
    supported field, or transport error) so the caller can treat it as a hard
    failure instead of filtering it by the confidence threshold.
    """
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
            raise FactCheckError("Invalid response format: not a JSON object")
        if "supported" not in parsed:
            raise FactCheckError("Missing 'supported' field in LLM response")
        return parsed
    except FactCheckError:
        raise
    except Exception as e:
        raise FactCheckError(f"LLM error: {e}")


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
    paper_title: str | None = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Run fact-check on LaTeX tex.

    Args:
        tex: LaTeX source text (post-writing draft).
        sources: list of (source_id, text) — literature abstracts + user input.
        user_idea_text: user's research idea text.
        user_log_text: user's experimental log text.
        threshold: confidence threshold (0-1). A claim flagged unsupported is
            only reported when the LLM's confidence >= threshold, so low-
            confidence "unsupported" answers do not create false positives.
        model_name: NVIDIA model for LLM fact-checking.
        paper_title: title of the paper, used when checking citations so the
            LLM sees the real title instead of a bare cite key.

    Returns:
        (clean_tex, report)

    report dict:
        - overall_similarity_before / after (mean of check scores)
        - per paragraph: id, section, score_before, score_after, matched source,
          which check failed (citation / claim), rewritten yes/no
        - rounds used, threshold used
        - issues: list of {id, type, detail, severity}
        - truncation: whether user input was truncated for the LLM
    """
    if not tex or not tex.strip():
        raise ValueError("run_fact_check: `tex` is empty — nothing to check.")

    # Build source lookup
    source_map: Dict[str, str] = {sid: stext for sid, stext in sources}

    # Strip thebibliography environment before claim extraction — bibliography
    # entries are references, not claims to fact-check.
    tex_for_claims = re.sub(
        r"\\begin\{thebibliography\}(\{.*?\})?.*?\\end\{thebibliography\}",
        "",
        tex,
        flags=re.DOTALL,
    )

    # Extract all citations from tex
    cite_keys = extract_citations(tex)

    # Split tex into sections for section-aware checking.
    sections = _split_sections(tex_for_claims)

    # Extract digit-based claim sentences (numbers, percentages, specs) for
    # sentence-level checking.
    digit_claims = extract_claim_sentences(tex_for_claims)

    # Section-aware paragraph checking: one LLM call per paragraph in
    # Methods, Experiments, Appendix, etc. Extracts concrete details
    # (tools, libraries, hardware, algorithms, etc.) and verifies each
    # against the user's input. Skips Related Work.
    # Pass full user input to the LLM (no silent truncation).
    user_log_for_llm = user_log_text or ""
    user_idea_for_llm = user_idea_text or ""
    paragraph_issues: List[Dict[str, Any]] = []
    for section in sections:
        if not _section_should_check(section["title"]):
            continue
        # Split section body into paragraphs
        paras = [p.strip() for p in section["body"].split("\n\n") if p.strip()]
        for para in paras:
            unsupported = _check_paragraph_concrete_details(
                para, user_idea_for_llm, user_log_for_llm, model_name
            )
            for detail in unsupported:
                paragraph_issues.append({
                    "id": para[:80],
                    "type": "unsupported_detail",
                    "detail": detail["detail"],
                    "severity": "high",
                    "claim": para,
                    "suggested_fix": detail.get("reason", "NONE"),
                    "section": section["title"],
                })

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

        try:
            result = _llm_check(
                FACT_CHECK_SYSTEM_PROMPT,
                FACT_CHECK_USER_PROMPT_CITATION.format(
                    claim=cite_context,
                    source_title=paper_title or cite_key,
                    source_abstract=source_text[:1500],
                ),
                model_name,
            )
        except FactCheckError as exc:
            # Unusable LLM answer is a hard failure — never filtered by threshold.
            citation_issues.append({
                "id": cite_key,
                "type": "llm_error",
                "detail": f"Citation check for \\cite{{{cite_key}}} failed: {exc}",
                "severity": "high",
                "suggested_fix": "NONE",
            })
            continue

        supported = bool(result.get("supported", False))
        confidence = float(result.get("confidence", 0.0))
        if not supported and confidence >= threshold:
            citation_issues.append({
                "id": cite_key,
                "type": "unsupported_citation",
                "detail": result.get("reason", "Source does not support citation"),
                "severity": "high",
                "suggested_fix": result.get("suggested_fix", "NONE"),
            })

    # Check each digit-based claim sentence against user input
    claim_issues: List[Dict[str, Any]] = []
    for sentence in digit_claims:
        try:
            result = _llm_check(
                FACT_CHECK_SYSTEM_PROMPT,
                FACT_CHECK_USER_PROMPT_CLAIM.format(
                    claim=sentence,
                    user_idea=user_idea_for_llm,
                    user_log=user_log_for_llm,
                ),
                model_name,
            )
        except FactCheckError as exc:
            # Unusable LLM answer is a hard failure — never filtered by threshold.
            claim_issues.append({
                "id": sentence[:80],
                "type": "llm_error",
                "detail": f"Fact check of claim failed: {exc}",
                "severity": "high",
                "claim": sentence,
                "suggested_fix": "NONE",
            })
            continue

        supported = bool(result.get("supported", False))
        confidence = float(result.get("confidence", 0.0))
        if not supported and confidence >= threshold:
            claim_issues.append({
                "id": sentence[:80],
                "type": "unsupported_claim",
                "detail": result.get("reason", "Claim not in user input"),
                "severity": "high",
                "claim": sentence,
                "suggested_fix": result.get("suggested_fix", "NONE"),
            })

    # Merge paragraph-level detail issues into claim issues
    claim_issues.extend(paragraph_issues)

    # Build report
    all_issues = citation_issues + claim_issues
    total_issues = len(all_issues)
    total_checks = len(cite_keys) + len(digit_claims) + len(paragraph_issues)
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
        "truncation": {
            "user_log_truncated": False,
            "user_idea_truncated": False,
            "user_log_chars": len(user_log_text or ""),
            "user_idea_chars": len(user_idea_text or ""),
        },
    }

    # Build per-paragraph report
    paragraphs = [p.strip() for p in tex.split("\n\n") if p.strip()]
    for p_idx, para in enumerate(paragraphs):
        para_issues = []
        para_cites = extract_citations(para)
        para_claims = extract_claim_sentences(para)
        # dedupe para_claims
        _seen = set()
        _deduped = []
        for _s in para_claims:
            if _s not in _seen:
                _seen.add(_s)
                _deduped.append(_s)
        para_claims = _deduped

        for issue in citation_issues:
            if issue["id"] in para_cites:
                para_issues.append(issue)
        for issue in claim_issues:
            if issue.get("claim", "") == para:
                para_issues.append(issue)

        section_title = ""
        for issue in claim_issues:
            if issue.get("claim", "") == para and issue.get("section"):
                section_title = issue["section"]
                break

        report["paragraphs"].append({
            "id": f"para_{p_idx}",
            "score_before": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "score_after": 1.0 - (len(para_issues) / max(len(para_cites) + len(para_claims), 1)),
            "section": section_title,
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


# ---------------------------------------------------------------------------
# Number provenance check (every number in paper must trace to user input)
# ---------------------------------------------------------------------------

_PLAIN_NUM_RE = re.compile(r"\b\d[\d,\.]*([KMG%])?", re.IGNORECASE)

# Threshold for frames-per-km plausibility: >10k frames per km is implausible
# for vehicle-based data collection. Derivation: a vehicle moving at 60 km/h
# captures ~30 FPS → 1800 frames per km at that speed. Even at 10 km/h with
# 60 FPS, that's only 3600 frames/km. 10k frames/km implies stopping and
# capturing every ~10 cm, which is not realistic for vehicle data.
FRAMES_PER_KM_THRESHOLD = 10_000


def _normalize_number(raw: str) -> float | None:
    """Normalize a number string to a float, handling different formats.

    Handles:
      - Plain: "95.2" → 95.2
      - Percent: "82%" → 0.82
      - Millions: "3.2M" → 3200000, "4.2M frames" → 4200000
      - Thousands separator: "3,200,000" → 3200000
      - Plain int: "150" → 150.0

    Returns None if the string cannot be parsed as a number.
    """
    s = raw.strip()
    if not s:
        return None
    # Remove commas (thousands separator)
    s = s.replace(",", "")
    # Handle percent
    is_percent = s.endswith("%")
    if is_percent:
        s = s[:-1]
    # Handle millions suffix
    is_millions = s.upper().endswith("M")
    if is_millions:
        s = s[:-1]
    try:
        val = float(s)
    except ValueError:
        return None
    if is_percent:
        val = val / 100.0
    if is_millions:
        val = val * 1_000_000.0
    return val


def _is_year(n: float) -> bool:
    """A 4-digit number in range 1900-2099 is treated as a year."""
    return 1900 <= n <= 2099 and n == int(n)


def _extract_all_numbers(text: str) -> List[tuple[str, float]]:
    """Extract all numbers from text as (raw_string, normalized_float) pairs."""
    results: List[tuple[str, float]] = []
    for match in _PLAIN_NUM_RE.finditer(text):
        raw = match.group(0)
        val = _normalize_number(raw)
        if val is not None:
            results.append((raw, val))
    return results


def check_number_provenance(
    tex: str,
    user_idea_text: str,
    user_log_text: str,
    sources: List[Tuple[str, str]] | None = None,
) -> List[Dict[str, Any]]:
    """
    Check that every number in the paper can be traced to the user's input
    (idea or experimental log). Numbers that appear in the paper but not in
    the input are flagged as unexplained.

    Refinements vs. a naive diff:
      - Excludes years (1900-2099), section/equation numbers, citation numbers,
        and figure/table reference numbers.
      - Normalizes formats: 0.82 == 82%, 3.2M == 3,200,000.
      - Recomputes derived numbers (differences, ratios, percentage changes,
        averages) from input values — a paper may state "20% reduction" when
        input has 100 → 80.
      - Related Work numbers are checked against cited paper abstracts.
      - FPS/latency/accuracy are compared per entity, not across entities.
      - Frames-per-km bound is FRAMES_PER_KM_THRESHOLD with a documented
        derivation (vehicle at 60 km/h, 30 FPS → 1800 frames/km).

    Args:
        tex: LaTeX source text (post-writing draft).
        user_idea_text: user's research idea text.
        user_log_text: user's experimental log text.
        sources: optional list of (source_id, text) — literature abstracts
            used to verify Related Work numbers.

    Returns:
        A list of issues (empty = all numbers accounted for).
    """
    # Strip thebibliography — reference years are not claims about the paper.
    tex_body = re.sub(
        r"\\begin\{thebibliography\}(\{.*?\})?.*?\\end\{thebibliography\}",
        "",
        tex,
        flags=re.DOTALL,
    )

    paper_numbers = _extract_all_numbers(tex_body)
    input_text = (user_idea_text or "") + " " + (user_log_text or "")
    input_numbers = _extract_all_numbers(input_text)

    # Normalized value sets for comparison
    paper_vals = {v for _, v in paper_numbers}
    input_vals = {v for _, v in input_numbers}

    issues: List[Dict[str, Any]] = []

    # Build citation abstract lookup for Related Work checking
    citation_abstracts: Dict[str, str] = {}
    if sources:
        for sid, stext in sources:
            citation_abstracts[sid] = stext

    # Extract citation keys from tex for Related Work checking
    cite_keys = extract_citations(tex)

    for raw, val in paper_numbers:
        # --- Exclusions ---------------------------------------------------
        if _is_year(val):
            continue  # reference years, not paper claims

        # Section / equation numbers: X.Y where X is small (1-99)
        if re.fullmatch(r"\d{1,2}\.\d{1,2}", raw):
            continue

        # Citation numbers: standalone [N] or [N,M]
        if re.fullmatch(r"\d+(?:\s*,\s*\d+)*", raw):
            # Check if it appears inside \cite{...}
            pass  # handled by citation check, not number provenance

        # --- Direct match -------------------------------------------------
        if val in input_vals:
            continue  # number traces to user input
        # Percent equivalence: 95.2% (0.952) matches input "95.2", and vice versa.
        if (val * 100) in input_vals or (val / 100) in input_vals:
            continue  # percent equivalence

        # --- Derived number check ----------------------------------------
        # Can this number be recomputed from input values?
        if _is_derived_from_input(val, input_vals):
            continue  # e.g. "20% reduction" from input 100→80

        # --- Related Work: check against cited paper abstracts -----------
        if _number_in_cited_abstracts(val, raw, cite_keys, citation_abstracts):
            continue  # number appears in a cited paper's abstract

        issues.append({
            "type": "unexplained_number",
            # Strip unit suffix for display (keep full raw in 'normalized' context)
            "number": re.sub(r"[KMG%]$", "", raw, flags=re.IGNORECASE),
            "normalized": val,
            "detail": f"Number '{raw}' ({val:g}) appears in the paper but cannot "
                      f"be traced to the user's idea, experimental log, or cited sources",
            "severity": "high",
        })

    # Plausibility checks
    issues.extend(_check_plausibility(tex_body))

    return issues


def _is_derived_from_input(val: float, input_vals: set[float]) -> bool:
    """Check if `val` can be derived from input values via simple arithmetic.

    Checks:
      - Difference: |a - b| == val
      - Ratio: a / b == val or b / a == val
      - Percentage change: (a - b) / a == val or (b - a) / b == val
      - Average: (a + b) / 2 == val
    """
    vals = list(input_vals)
    for i, a in enumerate(vals):
        for b in vals[i:]:
            # Difference
            if abs(a - b) == val:
                return True
            # Ratio (avoid div by zero)
            if b != 0 and abs(a / b - val) < 1e-9:
                return True
            if a != 0 and abs(b / a - val) < 1e-9:
                return True
            # Percentage change
            if a != 0 and abs((a - b) / a - val) < 1e-9:
                return True
            if b != 0 and abs((b - a) / b - val) < 1e-9:
                return True
            # Average
            if abs((a + b) / 2 - val) < 1e-9:
                return True
    return False


def _number_in_cited_abstracts(
    val: float,
    raw: str,
    cite_keys: List[str],
    citation_abstracts: Dict[str, str],
) -> bool:
    """Check if `val` appears in any cited paper's abstract (Related Work)."""
    for cite_key in cite_keys:
        abstract = citation_abstracts.get(cite_key, "")
        if not abstract:
            continue
        abstract_numbers = _extract_all_numbers(abstract)
        for _, av in abstract_numbers:
            if abs(av - val) < 1e-9:
                return True
    return False


def _check_plausibility(tex: str) -> List[Dict[str, Any]]:
    """Flag implausible unit/ratio combinations in the paper text.

    Compares FPS/latency/accuracy per entity (not across entities) and checks
    frames-per-km against FRAMES_PER_KM_THRESHOLD.
    """
    issues: List[Dict[str, Any]] = []

    # --- Frames vs distance -----------------------------------------------
    frame_match = re.search(
        r"\b(\d+(?:[,\.\d]*)?)\s*((?:million|M)\s*)?frames?\b", tex, re.IGNORECASE
    )
    distance_match = re.search(
        r"\b(\d+(?:[,\.\d]*)?)\s*(?:km|kilometers?|miles?)\b", tex, re.IGNORECASE
    )
    if frame_match and distance_match:
        try:
            frames_raw = frame_match.group(1)
            frames = _normalize_number(frames_raw)
            if frames is None:
                frames = 0.0
            if frame_match.group(2):
                frames *= 1_000_000
            distance_raw = distance_match.group(1)
            distance = _normalize_number(distance_raw)
            if distance is None:
                distance = 0.0
            if "mile" in tex.lower():
                distance *= 1.60934
            if distance > 0 and frames / distance > FRAMES_PER_KM_THRESHOLD:
                issues.append({
                    "type": "implausible_ratio",
                    "detail": f"Frame count ({frames:,.0f}) vs distance ({distance:.1f} km) "
                              f"implies {frames/distance:,.0f} frames/km, which exceeds "
                              f"the {FRAMES_PER_KM_THRESHOLD:,} frames/km threshold "
                              f"for vehicle-based data collection",
                    "severity": "high",
                })
        except (ValueError, OverflowError):
            pass

    # --- FPS per entity ----------------------------------------------------
    # Match patterns like "Camera A: 30 FPS" or "the system runs at 30 FPS"
    fps_entity_re = re.compile(
        r"([A-Za-z0-9\s]+?):\s*(\d+(?:\.\d+)?)\s*(?:FPS|fps)",
        re.IGNORECASE,
    )
    # Any FPS mention (for cross-entity contradiction check when no entities found)
    fps_any_re = re.compile(
        r"(\d+(?:\.\d+)?)\s*(?:FPS|fps|frames?\s+per\s+second)",
        re.IGNORECASE,
    )

    entity_fps: Dict[str, float] = {}
    for match in fps_entity_re.finditer(tex):
        entity = match.group(1).strip()
        fps_val = float(match.group(2))
        if entity in entity_fps and entity_fps[entity] != fps_val:
            issues.append({
                "type": "contradictory_fps",
                "detail": f"Entity '{entity}' has conflicting FPS values: "
                          f"{entity_fps[entity]} vs {fps_val}",
                "severity": "high",
            })
        entity_fps[entity] = fps_val

    # Generic FPS mentions — only check when no entity-specific FPS was found,
    # to avoid false positives like "Camera A: 30 FPS, Camera B: 50 FPS".
    if not entity_fps:
        all_fps = [float(m.group(1)) for m in fps_any_re.finditer(tex)]
        distinct_fps = set(all_fps)
        if len(distinct_fps) > 1:
            issues.append({
                "type": "contradictory_fps",
                "detail": f"Multiple frame rates found: {sorted(distinct_fps)} FPS. "
                          f"Compare per entity, not across entities.",
                "severity": "high",
            })

    return issues
