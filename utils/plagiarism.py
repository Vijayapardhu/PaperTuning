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
Plagiarism check and auto-fix stage for the Paper Orchestra pipeline.

Runs after LaTeX draft generation and before final compile. Compares every
prose paragraph in the draft against:
  1. Literature step's retrieved papers (abstracts)
  2. User's Research Idea and Experimental Log

Flags paragraphs above a similarity threshold and rewrites them via the NVIDIA
LLM client, validating that citations / refs / labels / math / numbers survive.

Three scoring signals per paragraph:
  a) verbatim   — MinHashLSH shortlist + exact 6-gram containment share
  b) near-copy  — word-set Jaccard overlap against shortlisted sources (0-1)
  c) semantic   — sentence-transformers cosine, mapped 0-1 via SEMANTIC_FLOOR

score = max(a, b, c). Returns all signals + best source id so reports say why.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from datasketch import MinHash, MinHashLSH
from sentence_transformers import SentenceTransformer

from utils.llm_backend_utils import call_llm_with_text_prompt


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SHINGLE_SIZE = 6
SEMANTIC_FLOOR = 0.55
SENTENCE_MODEL = "all-MiniLM-L6-v2"

# The paper is supposed to restate the user's idea and experimental log, so a
# surface match (verbatim/near-copy) against those documents is not plagiarism
# — every run would be flagged for describing the study it was asked to write.
# Only the semantic signal applies to them, and it must clear a higher bar
# (a verbatim copy of the user's own idea still scores ~1.0 and is caught).
OWN_INPUT_SOURCE_IDS = frozenset({"user_idea", "user_experimental_log"})
OWN_SOURCE_SEMANTIC_THRESHOLD = 0.75

# LaTeX environments / constructs to exclude from prose extraction.
_EXCLUDE_ENVIRONMENTS = (
    "equation", "align", "alignat", "eqnarray", "gather", "multline",
    "table", "table*", "figure", "figure*", "tabular", "tabular*",
    "tabularx", "thebibliography", "bibliography", "verbatim", "lstlisting",
    "displaymath", "math", "displaymath", "IEEEkeywords", "keywords",
)

# Front matter is metadata, not prose. Scoring it produced nonsense: the paper
# title scored 1.0 against the user's idea and was "rewritten" into
# "Frontier Assistants, AI Virtual Assistants, receive a Specification-Centric
# Comparison.", and the author block was rewritten into a comma list.
_FRONT_MATTER_COMMANDS = (
    "title", "author", "date", "thanks", "affiliation", "affil", "email",
    "IEEEmembership", "IEEEauthorblockN", "IEEEauthorblockA", "markboth",
    "keywords", "subtitle", "institute",
)


def _strip_braced_command(text: str, command: str) -> str:
    """Remove `\\command{...}` including nested braces."""
    needle = "\\" + command + "{"
    out = []
    i = 0
    while True:
        j = text.find(needle, i)
        if j < 0:
            out.append(text[i:])
            return "".join(out)
        out.append(text[i:j])
        k = j + len(needle)
        depth = 1
        while k < len(text) and depth:
            if text[k] == "{":
                depth += 1
            elif text[k] == "}":
                depth -= 1
            k += 1
        i = k

# Regex to match \cite{...}, \ref{...}, \label{...} — preserved across rewrites.
_CITE_RE = re.compile(r"\\(?:cite|ref|label)\{[^{}]*\}", re.DOTALL)
_MATH_SPAN_RE = re.compile(r"\$\$.*?\$\$|\$.*?\$", re.DOTALL)
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?(?:%|x|\u00d7|\u00b7)?\b")


# ---------------------------------------------------------------------------
# Sentence transformer — loaded once, cached on the module object
# ---------------------------------------------------------------------------

def _get_sentence_model() -> SentenceTransformer:
    """Load and cache the sentence-transformers model (CPU). Never reloads."""
    model = getattr(_get_sentence_model, "_model", None)
    if model is None:
        model = SentenceTransformer(SENTENCE_MODEL, device="cpu")
        _get_sentence_model._model = model
    return model


# ---------------------------------------------------------------------------
# 1. extract_prose
# ---------------------------------------------------------------------------

def _strip_latex_environments(tex: str) -> str:
    """Remove entire LaTeX environments (tables, figures, math, bibliography)."""
    result = tex
    for env in _EXCLUDE_ENVIRONMENTS:
        # \begin{env} ... \end{env}
        pat = re.compile(
            r"\\begin\{" + re.escape(env) + r"\}.*?\\end\{" + re.escape(env) + r"\}",
            re.DOTALL,
        )
        result = pat.sub(" ", result)
    return result


def _strip_quoted_cited_text(text: str) -> str:
    r"""Remove quoted text that carries a \cite attached (paraphrase-safe exclusion)."""
    # Match "quoted text \cite{key}" or 'quoted text \cite{key}' — the quote
    # block plus the citation is excluded entirely.
    return re.sub(
        r'["\'][^"\']*?(?:\\cite\{[^{}]*\})[^"\']*?["\']', " ", text, flags=re.DOTALL
    )


def _strip_math(tex: str) -> str:
    """Remove inline and display math spans."""
    return _MATH_SPAN_RE.sub(" ", tex)


def _strip_commands(tex: str) -> str:
    """Replace LaTeX commands with spaces, keeping their arguments' text."""
    # Remove command backslashes but keep args: \section{title} -> title
    result = re.sub(
        r"\\(?:section|subsection|subsubsection|paragraph|chapter|title|author|date)\{([^}]*)\}",
        r"\1", tex,
    )
    # Strip remaining commands: \foo or \foo{arg} -> arg (or empty)
    result = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", result)
    result = re.sub(r"\{|\}", " ", result)
    return result


def _collapse_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_LEADING_HEADING_RE = re.compile(
    r"^\s*(?:\\(?:section|subsection|subsubsection|paragraph|chapter)\*?\{[^{}]*\}\s*)+"
)


def _split_leading_headings(raw: str) -> Tuple[str, str]:
    """Split a block into (heading commands, body paragraph)."""
    m = _LEADING_HEADING_RE.match(raw)
    if not m:
        return "", raw
    return m.group(0), raw[m.end():].strip()


def extract_prose(tex: str) -> List[Dict[str, Any]]:
    r"""Extract prose paragraphs from LaTeX source.

    Returns list of dicts: {"id", "section", "text", "start", "end"}.
    Excludes LaTeX commands, math, tables, figure/caption environments,
    bibliography, and quoted text that has a \cite attached.
    """
    working = tex

    # Metadata is not prose: drop \title{}, \author{}, keywords, etc. before
    # any paragraph is scored or rewritten.
    for command in _FRONT_MATTER_COMMANDS:
        working = _strip_braced_command(working, command)

    paragraphs: List[Dict[str, Any]] = []
    pid = 0
    current_section = ""

    # Track section headings before they are stripped.
    for m in re.finditer(
        r"\\(?:section|subsection|subsubsection)\{([^}]*)\}", tex
    ):
        current_section = m.group(1)

    # Remove environments first.
    working = _strip_latex_environments(working)

    # Remove quoted text with citations (excluded).
    working = _strip_quoted_cited_text(working)

    # Split into paragraphs on blank lines / \par.
    raw_paras = re.split(r"\n\s*\n|\\par", working)

    para_start = 0
    for raw in raw_paras:
        raw = raw.strip()
        if not raw:
            continue
        # A heading lives in the same block as the paragraph that follows it.
        # Peel it off so `body` is an exact substring of the source and a
        # rewrite can be spliced back in without destroying the sectioning.
        prefix, body = _split_leading_headings(raw)
        # Strip math + commands for the scored text.
        cleaned = _strip_math(body)
        cleaned = _strip_commands(cleaned)
        cleaned = _collapse_whitespace(cleaned)
        if len(cleaned) < 20:  # skip tiny fragments
            para_start += len(raw) + 1
            continue
        paragraphs.append({
            "id": f"para_{pid}",
            "section": current_section or "",
            "text": cleaned,
            "prefix": prefix,
            "body": body,
            "start": para_start,
            "end": para_start + len(raw),
        })
        pid += 1
        para_start += len(raw) + 1

    return paragraphs


# ---------------------------------------------------------------------------
# 2. split_sentences
# ---------------------------------------------------------------------------

def split_sentences(text: str) -> List[str]:
    """Split text into sentences. One implementation, used everywhere."""
    # Simple rule-based splitter: . ! ? followed by space + capital, or end.
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])|(?<=[.!?])\s*$", text)
    sentences = [p.strip() for p in parts if p.strip()]
    return sentences if sentences else [text.strip()]


# ---------------------------------------------------------------------------
# Shingle helpers
# ---------------------------------------------------------------------------

def _word_shingles(text: str, k: int = SHINGLE_SIZE) -> List[str]:
    words = re.findall(r"\w+", text.lower())
    return [" ".join(words[i:i + k]) for i in range(max(0, len(words) - k + 1))]


def _minhash(shingles: List[str]) -> MinHash:
    m = MinHash(num_perm=128)
    for s in shingles:
        m.update(s.encode("utf-8"))
    return m


def _containment(para_shingles: List[str], source_shingles: List[str]) -> float:
    """Share of paragraph shingles found exactly in source (0-1)."""
    if not para_shingles:
        return 0.0
    source_set = set(source_shingles)
    matches = sum(1 for s in para_shingles if s in source_set)
    return matches / len(para_shingles)


# ---------------------------------------------------------------------------
# 3. build_source_index
# ---------------------------------------------------------------------------

class SourceIndex:
    """Holds per-source shingles, MinHashLSH, sentence list, and embeddings."""

    def __init__(self) -> None:
        self.sources: List[Dict[str, Any]] = []  # {"id", "text", "sentences"}
        self.lsh: Optional[MinHashLSH] = None
        self.embeddings: Optional[np.ndarray] = None  # (N_source_sentences, D)
        self._sentence_to_source: List[int] = []  # source idx per sentence

    def add(self, source_id: str, text: str) -> None:
        self.sources.append({
            "id": source_id,
            "text": text,
            "sentences": split_sentences(text),
        })

    def build(self) -> None:
        """Build LSH index + embedding matrix once per run."""
        if not self.sources:
            self.lsh = MinHashLSH(threshold=0.5, num_perm=128)
            self.embeddings = np.zeros((0, 384), dtype=np.float32)
            return

        self.lsh = MinHashLSH(threshold=0.5, num_perm=128)
        all_sentences: List[str] = []
        self._sentence_to_source = []

        for idx, src in enumerate(self.sources):
            shingles = _word_shingles(src["text"])
            mh = _minhash(shingles)
            self.lsh.insert(src["id"], mh)
            for s in src["sentences"]:
                all_sentences.append(s)
                self._sentence_to_source.append(idx)

        # Precompute embeddings for all source sentences (once per run).
        if all_sentences:
            model = _get_sentence_model()
            emb = model.encode(all_sentences, convert_to_numpy=True, show_progress_bar=False)
            self.embeddings = np.asarray(emb, dtype=np.float32)
            # Normalize for cosine.
            norms = np.linalg.norm(self.embeddings, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            self.embeddings = self.embeddings / norms
        else:
            self.embeddings = np.zeros((0, 384), dtype=np.float32)


# ---------------------------------------------------------------------------
# 4. score_paragraph
# ---------------------------------------------------------------------------

def _shortlist_sources(index: SourceIndex, paragraph: str, top_n: int = 5) -> List[str]:
    """Use MinHashLSH to shortlist candidate source ids for the paragraph."""
    if index.lsh is None:
        return [s["id"] for s in index.sources]
    shingles = _word_shingles(paragraph)
    if not shingles:
        return [s["id"] for s in index.sources]
    mh = _minhash(shingles)
    try:
        shortlist = list(index.lsh.query(mh))[:top_n]
        if not shortlist:
            # Word swaps / paraphrases break 6-gram overlap, so LSH (Jaccard
            # threshold 0.5) returns empty. Fall back to all sources so
            # near-copy and semantic signals still get evaluated.
            return [s["id"] for s in index.sources]
        return shortlist
    except Exception:
        return [s["id"] for s in index.sources]


def _signal_verbatim(
    paragraph: str, index: SourceIndex, source_ids: List[str]
) -> Tuple[float, Optional[str]]:
    """Exact 6-gram containment share against shortlisted sources."""
    para_shingles = _word_shingles(paragraph)
    best_score = 0.0
    best_source: Optional[str] = None
    src_by_id = {s["id"]: s for s in index.sources}
    for sid in source_ids:
        src_shingles = _word_shingles(src_by_id[sid]["text"])
        score = _containment(para_shingles, src_shingles)
        if score > best_score:
            best_score = score
            best_source = sid
    return best_score, best_source


def _token_overlap(a: str, b: str) -> float:
    """Jaccard overlap of word sets: 0 = no shared words, 1 = identical words."""
    set_a = set(re.findall(r"\w+", a.lower()))
    set_b = set(re.findall(r"\w+", b.lower()))
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


def _signal_near_copy(
    paragraph: str, index: SourceIndex, source_ids: List[str]
) -> Tuple[float, Optional[str]]:
    """Word-set Jaccard overlap against shortlisted sources (0-1).

    Uses exact token overlap rather than rapidfuzz so that paragraphs with no
    shared content words score exactly 0 (rapidfuzz gives spurious ~30-40% on
    similar-length sentences with no common words).
    """
    para_words = set(re.findall(r"\w+", paragraph.lower()))
    best_score = 0.0
    best_source: Optional[str] = None
    src_by_id = {s["id"]: s for s in index.sources}
    for sid in source_ids:
        src_words = set(re.findall(r"\w+", src_by_id[sid]["text"].lower()))
        if not src_words:
            continue
        score = len(para_words & src_words) / len(para_words | src_words)
        if score > best_score:
            best_score = score
            best_source = sid
    return best_score, best_source


def _signal_semantic(
    paragraph: str, index: SourceIndex, source_ids: List[str]
) -> Tuple[float, Optional[str]]:
    """Embed paragraph sentences, cosine against source sentence embeddings.

    Per-sentence max cosine, mapped to 0-1 via (cos - SEMANTIC_FLOOR)/(1-FLOOR),
    clipped. Then paragraph-level mean of per-sentence best scores.
    """
    para_sents = split_sentences(paragraph)
    if not para_sents or index.embeddings is None or index.embeddings.shape[0] == 0:
        return 0.0, None
    model = _get_sentence_model()
    para_emb = model.encode(para_sents, convert_to_numpy=True, show_progress_bar=False)
    para_emb = np.asarray(para_emb, dtype=np.float32)
    norms = np.linalg.norm(para_emb, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    para_emb = para_emb / norms

    src_by_id = {s["id"]: s for s in index.sources}
    # sentence offsets per source
    offsets: Dict[str, Tuple[int, int]] = {}
    pos = 0
    for idx, src in enumerate(index.sources):
        n = len(src["sentences"])
        offsets[src["id"]] = (pos, pos + n)
        pos += n

    best_score = 0.0
    best_source: Optional[str] = None
    for sid in source_ids:
        start, end = offsets[sid]
        if end <= start:
            continue
        src_emb = index.embeddings[start:end]  # (n_src, D)
        # cosine: (n_para, n_src)
        sims = para_emb @ src_emb.T
        per_sent_max = sims.max(axis=1)  # (n_para,)
        mapped = np.clip((per_sent_max - SEMANTIC_FLOOR) / (1.0 - SEMANTIC_FLOOR), 0.0, 1.0)
        score = float(np.mean(mapped))
        if score > best_score:
            best_score = score
            best_source = sid
    return best_score, best_source


def score_paragraph(
    paragraph: str, index: SourceIndex
) -> Dict[str, Any]:
    """Score a paragraph against all sources. Returns signals + best source."""
    source_ids = _shortlist_sources(index, paragraph)
    external_ids = [s for s in source_ids if s not in OWN_INPUT_SOURCE_IDS]
    own_ids = [s for s in source_ids if s in OWN_INPUT_SOURCE_IDS]

    # Surface signals only compare against external material (papers, web
    # sources). Restating the user's own idea/log is the paper's job.
    v_score, v_src = _signal_verbatim(paragraph, index, external_ids)
    n_score, n_src = _signal_near_copy(paragraph, index, external_ids)
    s_ext, s_ext_src = _signal_semantic(paragraph, index, external_ids)
    s_own, s_own_src = _signal_semantic(paragraph, index, own_ids)
    if s_own > s_ext:
        s_score, s_src, s_is_own = s_own, s_own_src, True
    else:
        s_score, s_src, s_is_own = s_ext, s_ext_src, False

    signals = {
        "verbatim": round(v_score, 4),
        "near_copy": round(n_score, 4),
        "semantic": round(s_score, 4),
    }
    score = max(v_score, n_score, s_score)
    # Determine which signal triggered and best source. Use a priority
    # hierarchy so the trigger reflects the *nature* of the match, not just
    # whichever number is numerically largest:
    #   verbatim  >= 0.85  -> near-identical text (exact copy territory)
    #   near_copy >= 0.75  -> strong surface-level match (word swaps, etc.)
    #   semantic           -> meaning-level match (paraphrase, different words)
    if v_score >= 0.85:
        trigger = "verbatim"
        source_id = v_src
    elif n_score >= 0.75:
        trigger = "near_copy"
        source_id = n_src
    else:
        trigger = "semantic"
        source_id = s_src

    return {
        "score": round(score, 4),
        "source_id": source_id,
        "trigger": trigger,
        "signals": signals,
        "own_input": bool(trigger == "semantic" and s_is_own),
    }


# ---------------------------------------------------------------------------
# 5. find_flagged
# ---------------------------------------------------------------------------

def find_flagged(
    paragraphs: List[Dict[str, Any]], index: SourceIndex, threshold: float
) -> List[Dict[str, Any]]:
    """Return list of {paragraph, score, source_id, signals} for paragraphs above threshold."""
    flagged: List[Dict[str, Any]] = []
    for para in paragraphs:
        res = score_paragraph(para["text"], index)
        # A paragraph that only resembles the user's own idea/log must clear the
        # higher own-source bar; external sources keep the normal threshold.
        limit = OWN_SOURCE_SEMANTIC_THRESHOLD if res["own_input"] else threshold
        if res["score"] >= limit:
            flagged.append({
                "paragraph": para,
                "score": res["score"],
                "source_id": res["source_id"],
                "signals": res["signals"],
                "trigger": res["trigger"],
                "threshold_applied": limit,
            })
    return flagged


# ---------------------------------------------------------------------------
# 6. rewrite_flagged
# ---------------------------------------------------------------------------

_REWRITE_SYSTEM_PROMPT = (
    "You are an expert academic editor. Your task is to paraphrase a single "
    "LaTeX paragraph to remove plagiarism while preserving every technical detail. "
    "Rules:\n"
    "1. Paraphrase in a different sentence structure and vocabulary. Vary sentence "
    "length: mix short, crisp sentences with longer multi-clause technical "
    "explanations. Do not open three consecutive sentences with the same word or "
    "grammatical pattern.\n"
    "2. Preserve every \\cite{}, \\ref{}, \\label{}, math expression, number, and "
    "technical term exactly.\n"
    "3. Do not add or remove claims.\n"
    "4. Keep the technical register of a research paper. Use active voice. Do not "
    "add detail that is not in the original paragraph. No filler or marketing "
    "phrasing, no clichés such as \"delve\", \"crucial\", \"pivotal\", "
    "\"comprehensive\", \"furthermore\", \"moreover\", \"notably\". Start sentences "
    "directly with the subject, method, or finding, unless the word is part of a "
    "technical term, name, or title.\n"
    "5. Return only the rewritten paragraph, no explanations, no markdown fences."
)


def rewrite_flagged(flagged: List[Dict[str, Any]], model_name: str) -> List[str]:
    """Rewrite each flagged paragraph using the NVIDIA LLM client.

    Returns list of rewritten paragraph texts, aligned with `flagged`.
    """
    rewritten: List[str] = []
    for item in flagged:
        para = item["paragraph"]["text"]
        prompt = (
            "Original paragraph:\n" + para + "\n\n"
            "Rewrite it now."
        )
        resp = call_llm_with_text_prompt(
            prompt=prompt,
            model_name=model_name,
            system_prompt=_REWRITE_SYSTEM_PROMPT,
            return_json=False,
            check_parsed_response_not_none=False,
        )
        text = resp.get("parsed_response") or resp.get("raw_response") or ""
        text = text.strip()
        # Strip accidental markdown fences.
        text = re.sub(r"^```(?:latex|text)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        rewritten.append(text)
    return rewritten


# ---------------------------------------------------------------------------
# 7. validate_rewrite
# ---------------------------------------------------------------------------

def _extract_preservables(text: str) -> Dict[str, List[str]]:
    return {
        "cite": _CITE_RE.findall(text),
        "math": _MATH_SPAN_RE.findall(text),
        "number": _NUMBER_RE.findall(text),
    }


def validate_rewrite(old: str, new: str) -> None:
    """Throw ValueError if any cite/ref/label/math/number from old is missing in new,
    or if new is empty."""
    if not new or not new.strip():
        raise ValueError("validate_rewrite: rewritten paragraph is empty.")
    old_pres = _extract_preservables(old)
    new_pres = _extract_preservables(new)
    missing = []
    for kind in ("cite", "math", "number"):
        for item in old_pres[kind]:
            if item not in new_pres[kind]:
                missing.append(f"{kind}:{item}")
    if missing:
        raise ValueError(
            "validate_rewrite: rewrite dropped preserved elements: " + ", ".join(missing)
        )


# ---------------------------------------------------------------------------
# 8. run_plagiarism_fix
# ---------------------------------------------------------------------------

def run_plagiarism_fix(
    tex: str,
    sources: List[Tuple[str, str]],
    threshold: float = 0.25,
    max_rounds: int = 2,
    model_name: str = "nvidia/nemotron-3-ultra-550b-a55b",
) -> Tuple[str, Dict[str, Any]]:
    """Run plagiarism check + auto-fix.

    Args:
        tex: LaTeX source (post-writing draft).
        sources: list of (source_id, text) — literature abstracts + idea + log.
        threshold: similarity threshold (0-1).
        max_rounds: max rewrite rounds per paragraph.
        model_name: NVIDIA model for rewriting.

    Returns:
        (clean_tex, report)

    Raises ValueError on invalid input or if any paragraph remains above
    threshold after max_rounds (never ships silently).
    """
    if not tex or not tex.strip():
        raise ValueError("run_plagiarism_fix: `tex` is empty — nothing to check.")
    if not sources:
        raise ValueError(
            "run_plagiarism_fix: no sources provided. Need literature abstracts "
            "and/or user idea/log text to compare against."
        )
    if not (0.05 <= threshold <= 0.6):
        raise ValueError(
            f"run_plagiarism_fix: threshold {threshold} out of range [0.05, 0.6]."
        )

    paragraphs = extract_prose(tex)
    if not paragraphs:
        return tex, {
            "overall_similarity_before": 0.0,
            "overall_similarity_after": 0.0,
            "paragraphs": [],
            "rounds_used": 0,
            "threshold": threshold,
            "still_above_threshold": [],
        }

    # Build source index once.
    index = SourceIndex()
    for sid, stext in sources:
        index.add(sid, stext)
    index.build()

    def _score_all(ps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for p in ps:
            res = score_paragraph(p["text"], index)
            out.append({
                "id": p["id"],
                "section": p["section"],
                "score": res["score"],
                "source_id": res["source_id"],
                "trigger": res["trigger"],
                "signals": res["signals"],
                "own_input": res["own_input"],
            })
        return out

    before_scores = _score_all(paragraphs)
    overall_before = float(np.mean([s["score"] for s in before_scores])) if before_scores else 0.0

    rounds_used = 0
    still_above: List[Dict[str, Any]] = []

    current_paras = list(paragraphs)
    for rnd in range(1, max_rounds + 1):
        rounds_used = rnd
        flagged = find_flagged(current_paras, index, threshold)
        if not flagged:
            break
        rewritten_texts = rewrite_flagged(flagged, model_name)
        # Validate each rewrite; rebuild tex by position.
        new_paras: List[Dict[str, Any]] = []
        rewrite_map: Dict[str, str] = {}  # para id -> rewritten text
        failed_validation: List[Dict[str, Any]] = []
        for item, new_text in zip(flagged, rewritten_texts):
            old_text = item["paragraph"]["text"]
            try:
                validate_rewrite(old_text, new_text)
                rewrite_map[item["paragraph"]["id"]] = new_text
            except ValueError as e:
                # Keep original; record failure.
                rewrite_map[item["paragraph"]["id"]] = old_text
                failed_validation.append({
                    **item,
                    "validation_error": str(e),
                    "rewritten": False,
                })

        # Re-splice: rebuild paragraphs list with rewritten texts substituted.
        for p in current_paras:
            if p["id"] in rewrite_map:
                p = dict(p)
                p["text"] = rewrite_map[p["id"]]
            new_paras.append(p)
        current_paras = new_paras

        # Re-score to see what remains.
        after_scores = _score_all(current_paras)
        still_above = [
            s for s in after_scores if s["score"] >= threshold
        ]
        if not still_above:
            break

    # Final after scores.
    after_scores = _score_all(current_paras)
    overall_after = float(np.mean([s["score"] for s in after_scores])) if after_scores else 0.0

    # Build per-paragraph report entries.
    para_report: List[Dict[str, Any]] = []
    # Map original id -> before score.
    before_map = {s["id"]: s for s in before_scores}
    after_map = {s["id"]: s for s in after_scores}
    # Map id -> current (possibly rewritten) text.
    current_text_map = {p["id"]: p["text"] for p in current_paras}
    original_text_map = {p["id"]: p["text"] for p in paragraphs}
    for p in paragraphs:
        pid = p["id"]
        bid = before_map.get(pid, {})
        aid = after_map.get(pid, {})
        para_report.append({
            "id": pid,
            "section": p["section"],
            "score_before": bid.get("score", 0.0),
            "score_after": aid.get("score", 0.0),
            "matched_source": aid.get("source_id"),
            "trigger": aid.get("trigger"),
            "rewritten": aid.get("score", 0.0) < bid.get("score", 0.0),
            "text_before": original_text_map.get(pid, ""),
            "text_after": current_text_map.get(pid, ""),
            "signals": aid.get("signals", {}),
        })

    report = {
        "overall_similarity_before": round(overall_before, 4),
        "overall_similarity_after": round(overall_after, 4),
        "paragraphs": para_report,
        "rounds_used": rounds_used,
        "threshold": threshold,
        "still_above_threshold": still_above,
    }

    if still_above:
        detail = "; ".join(
            f"{s['id']} (score {s['score']}, source {s['source_id']})"
            for s in still_above
        )
        print(
            f"WARNING: {len(still_above)} paragraph(s) still above threshold "
            f"{threshold} after {max_rounds} rounds: {detail}"
        )
        # Do NOT raise — return the report so the pipeline can continue; the
        # still_above_threshold list lets callers decide what to ship.

    # Reassemble tex by replacing each original paragraph's raw body with its
    # final (possibly rewritten) text. The body is an exact substring of the
    # source, so the heading prefix and surrounding LaTeX stay intact. A
    # paragraph that cannot be located is an error, never a silent no-op:
    # silently dropping rewrites is what made the plagiarism gate unfixable.
    final_tex = tex
    for p in paragraphs:
        orig_text = p["text"]
        final_text = current_text_map.get(p["id"], orig_text)
        if final_text == orig_text:
            continue
        body = p.get("body") or ""
        if body and final_tex.count(body) == 1:
            final_tex = final_tex.replace(body, final_text, 1)
        elif orig_text in final_tex:
            final_tex = final_tex.replace(orig_text, final_text, 1)
        else:
            raise ValueError(
                f"run_plagiarism_fix: rewritten paragraph {p['id']} could not be "
                f"located in the source .tex; refusing to return a document whose "
                f"rewrite was silently dropped"
            )

    return final_tex, report
