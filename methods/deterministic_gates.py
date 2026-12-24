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

"""Deterministic quality gates (no LLM, no network).

These three gates run twice: once in the pipeline stage, and again in the
orchestrator worker on the final artifacts, so a subprocess cannot vouch for
itself. They must stay dependency-light (stdlib + pypdf only).
"""

from __future__ import annotations

import json
import os
import os.path as osp
import re
import time

GATE_NAMES = ("boilerplate", "references", "pdf_audit")

REPORT_FILES = {
    "boilerplate": "boilerplate_report.json",
    "references": "references_report.json",
    "pdf_audit": "audit_report.json",
}

PLACEHOLDER_AUTHOR = "Ambitious AI Researcher"
MAX_OVERFULL_PT = float(os.environ.get("PAPER_MAX_OVERFULL_PT", "20"))


def _write_report(base_dir: str, filename: str, payload: dict) -> str:
    path = osp.join(base_dir, filename)
    body = dict(payload)
    body.setdefault("checked_at", time.time())
    with open(path, "w", encoding="utf-8") as f:
        json.dump(body, f, indent=2)
    return path


# ---------------------------------------------------------------------------
# Boilerplate / pipeline / template text
# ---------------------------------------------------------------------------
BOILERPLATE_MARKERS = (
    PLACEHOLDER_AUTHOR,
    "researcher@institute.ai",
    "Ambitious AI",
    "[..]",
    "Insert your",
)


def gate_boilerplate(tex: str) -> dict:
    found = [marker for marker in BOILERPLATE_MARKERS if marker in tex]
    return {
        "gate": "boilerplate",
        "ok": not found,
        "issues": [{"type": "boilerplate", "detail": marker} for marker in found],
    }


# ---------------------------------------------------------------------------
# Bibliography / references
# ---------------------------------------------------------------------------
_BIB_BLOCK_RE = re.compile(
    r"\\begin\{thebibliography\}(?:\{.*?\})?(.*?)\\end\{thebibliography\}", re.S
)
_BIBITEM_SPLIT = re.compile(r"\\bibitem(?:\[[^\]]*\])?\{")
_BIBFILE_RE = re.compile(r"\\bibliography\{([^}]+)\}")
_BIBENTRY_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)\n\}", re.S)
_CITE_RE = re.compile(r"\\cite\{([^}]+)\}")


def _bib_text(tex: str, base_dir: str | None) -> tuple[str | None, str | None]:
    block = _BIB_BLOCK_RE.search(tex)
    if block:
        return block.group(1), "inline"
    if not base_dir:
        return None, None
    match = _BIBFILE_RE.search(tex)
    name = match.group(1).split(",")[0].strip() if match else None
    candidates = []
    if name:
        candidates.append(osp.join(base_dir, name + ".bbl"))
    # The compile step names its .bbl after the working .tex, not after
    # \bibliography{...}, so prefer the newest .bbl in the directory: that is
    # what the rendered PDF actually contains.
    candidates += sorted(
        (osp.join(base_dir, f) for f in os.listdir(base_dir) if f.endswith(".bbl")),
        key=osp.getmtime,
        reverse=True,
    )
    if name:
        candidates.append(osp.join(base_dir, name + ".bib"))
    for path in candidates:
        if osp.exists(path):
            return open(path, encoding="utf-8", errors="replace").read(), osp.splitext(path)[1]
    return None, None


def parse_bib_entries(tex: str, base_dir: str | None) -> tuple[dict[str, dict], str | None]:
    """key -> {"author": str, "text": str} for whatever bibliography is compiled."""
    raw, origin = _bib_text(tex, base_dir)
    entries: dict[str, dict] = {}
    if raw is None:
        return entries, None
    if origin == ".bib":
        for _kind, key, body in _BIBENTRY_RE.findall(raw):
            fields = dict(
                (k.lower(), re.sub(r"\s+", " ", v).strip())
                for k, v in re.findall(r"(\w+)\s*=\s*\{(.*?)\}", body, re.S)
            )
            entries[key] = {
                "author": fields.get("author", ""),
                "text": " ".join(fields.get(k, "") for k in ("title", "journal", "booktitle", "year")).strip(),
            }
    else:
        for chunk in _BIBITEM_SPLIT.split(raw)[1:]:
            key, _, text = chunk.partition("}")
            text = re.sub(r"\s+", " ", text).strip()
            entries[key] = {"author": text.split("\\newblock")[0].strip(), "text": text}
    return entries, origin


def gate_references(tex: str, base_dir: str | None = None) -> dict:
    issues: list[dict] = []
    entries, origin = parse_bib_entries(tex, base_dir)
    if origin is None:
        return {
            "gate": "references",
            "ok": False,
            "issues": [
                {"type": "missing_bibliography", "detail": "no thebibliography, .bbl or .bib found"}
            ],
        }

    cited: set[str] = set()
    for match in _CITE_RE.finditer(tex):
        for key in match.group(1).split(","):
            if key.strip():
                cited.add(key.strip())

    for key in sorted(cited - set(entries)):
        issues.append(
            {"type": "undefined_citation", "key": key, "detail": f"\\cite{{{key}}} has no entry"}
        )

    for key, entry in entries.items():
        text = entry["text"]
        author = re.sub(r"[{}]", "", entry["author"]).strip()
        if re.fullmatch(r"Unknown\.?", author):
            issues.append({"type": "unknown_author", "key": key, "detail": "author is Unknown"})
        years = sorted(set(re.findall(r"\b(?:19|20)\d{2}\b", text)))
        if len(years) > 1:
            issues.append({"type": "year_conflict", "key": key, "detail": f"years {years}"})
        if re.search(r"In\s*\\emph\{arXiv\}", text, re.I) and not re.search(r"arXiv:\s*\d", text):
            issues.append(
                {"type": "arxiv_missing_id", "key": key, "detail": "In arXiv without an id"}
            )
        if "\ufffd" in text or "Ã" in text or "Â" in text:
            issues.append(
                {"type": "encoding", "key": key, "detail": "mojibake/replacement characters"}
            )

    return {
        "gate": "references",
        "ok": not issues,
        "origin": origin,
        "entries": len(entries),
        "cited": len(cited),
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# Post-compile PDF audit
# ---------------------------------------------------------------------------
def _pdf_text(pdf_path: str | None) -> str:
    if not pdf_path or not osp.exists(pdf_path):
        return ""
    from pypdf import PdfReader  # imported here so a missing dep fails the gate

    reader = PdfReader(pdf_path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def gate_pdf_audit(
    base_dir: str,
    tex: str,
    pdf_path: str | None = None,
    compile_log_path: str | None = None,
) -> dict:
    issues: list[dict] = []

    for match in re.finditer(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", tex):
        target = match.group(1).strip()
        path = target if osp.isabs(target) else osp.join(base_dir, target)
        if not osp.exists(path):
            issues.append({"type": "missing_figure", "detail": target})

    if compile_log_path and osp.exists(compile_log_path):
        log = open(compile_log_path, encoding="utf-8", errors="replace").read()
        for needle in ("not found", "using draft setting"):
            if needle in log:
                issues.append({"type": "compile_error", "detail": f"log contains {needle!r}"})
        if re.search(r"undefined references|Citation .* undefined", log):
            issues.append(
                {
                    "type": "undefined_reference",
                    "detail": "log reports undefined references/citations",
                }
            )
        for match in re.finditer(r"Overfull \\hbox \(([\d.]+)pt too wide\)", log):
            width = float(match.group(1))
            if width > MAX_OVERFULL_PT:
                issues.append({"type": "overfull", "detail": f"{width:.1f}pt"})

    try:
        text = _pdf_text(pdf_path)
    except Exception as exc:  # noqa: BLE001 - an unreadable PDF is a failed gate
        issues.append({"type": "unreadable_pdf", "detail": f"{type(exc).__name__}: {exc}"})
        text = ""
    if text:
        for needle, kind in (
            ("figures/", "figure_path_text"),
            ("\u00bf", "bad_char"),
            ("\u00a1", "bad_char"),
            ("Unknown", "unknown_text"),
            ("[..]", "placeholder"),
            (PLACEHOLDER_AUTHOR, "placeholder_author"),
        ):
            if needle in text:
                issues.append({"type": kind, "detail": needle})
        if re.search("\u2018[^\u2019]{1,80}\u2018", text):
            issues.append({"type": "bad_quotes", "detail": "backtick quotes rendered as quotes"})
        if re.search(r"\b(\d+)\.(\d+)\.\s+\1\.\2\b", text):
            issues.append({"type": "double_numbering", "detail": "N.N. N.N heading"})

    for match in re.finditer(r"\\(?:sub)*section\{\d", tex):
        issues.append({"type": "heading_number", "detail": match.group(0)})

    return {"gate": "pdf_audit", "ok": not issues, "audited_pdf": bool(text), "issues": issues}


# ---------------------------------------------------------------------------
# Completeness (deterministic)
#
# Verifies that the final .tex actually delivers everything the outline
# promises, that every Table/Figure mention resolves to a real environment,
# that the document ends on a proper sentence, and that claims of "official
# documentation" are backed by a web-source bibliography entry. No LLM, no
# network; runs on the tex source alone.
# ---------------------------------------------------------------------------

MIN_SECTION_WORDS = int(os.environ.get("PAPER_MIN_SECTION_WORDS", "50"))
OUTLINE_NAME = "outline.json"

# Outline sections that are delivered as LaTeX environments rather than
# \section{...} headings, with the environment patterns that satisfy them.
_ENV_ALIASES = {
    "Abstract": (r"\\begin\{abstract\}",),
    "References": (r"\\begin\{thebibliography\}", r"\\bibliography\{"),
    "Acknowledgment": (
        r"\\section\{Acknowledgment\}",
        r"\\begin\{acknowledgment\}",
    ),
    "Appendix": (r"\\section\{Appendix\}", r"\\begin\{appendix\}"),
}


def _outline_section_titles(base_dir: str) -> tuple[list[str] | None, str]:
    """Return (titles, outline_path). titles is None when the outline is missing."""
    path = osp.join(base_dir, OUTLINE_NAME)
    if not osp.exists(path):
        return None, path
    try:
        with open(path, encoding="utf-8") as f:
            outline = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None, path
    plan = outline.get("section_plan") or []
    return [it.get("section_title") for it in plan if it.get("section_title")], path


def _section_span(tex: str, title: str) -> tuple[str, bool]:
    """Return (body, found) for \\section{title} up to the next \\section."""
    m = re.search(r"\\section\{" + re.escape(title) + r"\}", tex)
    if not m:
        return "", False
    start = m.end()
    nm = re.search(r"\\section\{", tex[start:])
    end = start + nm.start() if nm else len(tex)
    return tex[start:end], True


def _body_words(body: str) -> list[str]:
    cleaned = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", body)
    cleaned = re.sub(r"[{}]", " ", cleaned)
    return [w for w in re.split(r"\s+", cleaned) if w.strip(".,;:!?()[]")]


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _section_satisfied(tex: str, title: str) -> bool:
    if re.search(r"\\section\{" + re.escape(title) + r"\}", tex):
        return True
    for pat in _ENV_ALIASES.get(title, ()):
        if re.search(pat, tex):
            return True
    return False


def _env_body(tex: str, title: str) -> str:
    """Body of an environment-backed section (e.g. abstract), else \"\"."""
    for pat in _ENV_ALIASES.get(title, ()):
        m = re.search(pat + r"(.*?)" + re.sub(r"\\begin\{(.*?)\}", r"\\end{\1}", pat), tex, re.S)
        if m:
            return m.group(1)
    return ""


def gate_completeness(tex: str, base_dir: str) -> dict:
    issues: list[dict] = []

    titles, outline_path = _outline_section_titles(base_dir)
    if titles is None:
        return {
            "gate": "completeness",
            "ok": False,
            "outline": outline_path,
            "sections_expected": 0,
            "issues": [
                {
                    "type": "missing_outline",
                    "detail": f"outline.json not found at {outline_path}; cannot verify section completeness",
                }
            ],
        }

    # 1. Every outline section must appear in the final .tex with enough words.
    for title in titles:
        if not _section_satisfied(tex, title):
            issues.append({
                "type": "missing_section",
                "section": title,
                "detail": f"outline lists {title!r} but the final .tex has no \\section{{{title}}} (or matching environment)",
            })
            continue
        body = _section_span(tex, title)[0] or _env_body(tex, title)
        n = len(_body_words(body))
        if n < MIN_SECTION_WORDS:
            issues.append({
                "type": "section_too_short",
                "section": title,
                "words": n,
                "detail": f"{title!r} has only {n} body words (< {MIN_SECTION_WORDS}); it may be truncated or empty",
            })

    # 2. Every "Table N" / "Figure N" text mention needs a real environment.
    tables = len(re.findall(r"\\begin\{table", tex))
    figures = len(re.findall(r"\\begin\{figure", tex))
    for m in re.finditer(r"\bTable\s+(\d+)\b", tex):
        n = int(m.group(1))
        if n > tables:
            issues.append({
                "type": "missing_table",
                "table": n,
                "detail": f"Table {n} is mentioned but the document only has {tables} table environment(s)",
            })
    for m in re.finditer(r"\bFigure\s+(\d+)\b", tex):
        n = int(m.group(1))
        if n > figures:
            issues.append({
                "type": "missing_figure",
                "figure": n,
                "detail": f"Figure {n} is mentioned but the document only has {figures} figure environment(s)",
            })

    # 3. Every \\ref must resolve to a \\label.
    labels = set(re.findall(r"\\label\{([^}]+)\}", tex))
    for m in re.finditer(r"\\ref\{([^}]+)\}", tex):
        for key in m.group(1).split(","):
            key = key.strip()
            if key and key not in labels:
                issues.append({
                    "type": "undefined_ref",
                    "ref": key,
                    "detail": f"\\ref{{{key}}} has no matching \\label{{{key}}}",
                })

    # 4. Last body sentence must end with terminal punctuation and not dangle.
    bib_start = tex.find("\\begin{thebibliography}")
    body_end = bib_start if bib_start != -1 else len(tex)
    body = tex[:body_end]
    last_section_positions = [m.end() for m in re.finditer(r"\\section\{", body)]
    tail = body[last_section_positions[-1]:] if last_section_positions else body
    tail_stripped = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", tail)
    tail_stripped = re.sub(r"[{}]", " ", tail_stripped)
    tail_clean = _collapse(tail_stripped)
    if tail_clean:
        sentences = re.split(r"(?<=[.!?])\s+", tail_clean.strip())
        last = sentences[-1] if sentences else tail_clean
        last = _collapse(last)
        if last and not last.endswith((".", "!", "?")):
            issues.append({
                "type": "dangling_ending",
                "detail": f"last body sentence lacks terminal punctuation: {last[-90:]!r}",
            })
        if re.search(r"(and|or|but|however|—|–|,)\s*$", last, re.I):
            issues.append({
                "type": "dangling_clause",
                "detail": f"last body sentence ends with a dangling clause: {last[-90:]!r}",
            })

    # 5. Claims of "official documentation" need a web-source bibliography entry.
    if re.search(r"official\s+documentation|vendor\s+(page|documentation)|official\s+source", tex, re.I):
        has_web = bool(
            re.search(r"@misc[^{]*\{[^}]*,[^}]*url\s*=", tex, re.I | re.S)
            or re.search(r"\\bibitem\{[^}]*\}[^}]*https?://", tex, re.I | re.S)
        )
        if not has_web:
            issues.append({
                "type": "missing_web_source",
                "detail": "paper claims official documentation but no @misc entry with a url (vendor page + access date) was found in the bibliography",
            })

    return {
        "gate": "completeness",
        "ok": not issues,
        "outline": outline_path,
        "sections_expected": len(titles),
        "issues": issues,
    }


def run_deterministic(base_dir: str, tex: str, pdf_path: str | None, compile_log: str | None) -> dict:
    """The deterministic gates, exactly as the worker re-runs them."""
    return {
        "boilerplate": gate_boilerplate(tex),
        "references": gate_references(tex, base_dir),
        "pdf_audit": gate_pdf_audit(base_dir, tex, pdf_path=pdf_path, compile_log_path=compile_log),
        "completeness": gate_completeness(tex, base_dir),
    }