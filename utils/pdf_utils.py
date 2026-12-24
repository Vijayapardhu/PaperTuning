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

import os
import re
import subprocess
import json
import shutil
import rich
import traceback
import subprocess
import os.path as osp

import pymupdf4llm  # type: ignore
import pymupdf  # type: ignore
import numpy as np
import cv2
from pypdf import PdfReader  # type: ignore


def load_paper(pdf_path, num_pages=None, min_size=100):
    try:
        doc = pymupdf.open(pdf_path)
        if num_pages:
            doc = doc[:num_pages]
        text = ""
        for page in doc:
            text += page.get_text()
        if len(text) < min_size:
            raise Exception("Text too short")
    except Exception as e:
        print(f"Error with pymupdf, falling back to pypdf: {e}")
        reader = PdfReader(pdf_path)
        if num_pages is None:
            pages = reader.pages
        else:
            pages = reader.pages[:num_pages]
        text = "".join(page.extract_text() for page in pages)
        if len(text) < min_size:
            raise Exception("Text too short")
    return text


def has_blacklist_words(text: str):
    blacklists = ["corresponding author"]
    for word in blacklists:
        if word in text.lower():
            return True
    return False


def parse_sections(json_data, output_folder=""):
    if not output_folder:
        output_folder = os.path.dirname(json_data)

    output_path = os.path.join(output_folder, "paper_sections.json")
    section_results = []

    if "abstractText" in json_data:
        abstract_data = json_data["abstractText"]["text"]
        if abstract_data.startswith("Abstract"):
            abstract_data = abstract_data[len("Abstract") :]
        section_results.append({"title": "Abstract", "content": abstract_data})

    section_data = json_data["sections"]
    for section in section_data:
        title = section["title"]["text"] if "title" in section else None

        content = ""
        for para in section["paragraphs"]:
            if has_blacklist_words(para["text"]):
                continue
            content += para["text"]

        if title:
            section_results.append({"title": title, "content": content})
        else:
            section_results[-1]["content"] += content

    with open(output_path, "w") as f:
        json.dump(section_results, f, indent=4)
        print(f"Dumped paper sections to {output_path}.")

    return section_results


papaer_text_to_reference_text_prompt_template = """
You are a specialized academic data extraction engine. Your task is to extract the "References" or "Bibliography" section from the raw text of a research paper and return it in a specific single-line string format.

### INPUT DATA
You will receive raw text extracted from a PDF. This text may contain:
- Noise (headers, footers, page numbers).
- Arbitrary line breaks (sentences broken across lines).
- The body of the paper followed by the references.

### INSTRUCTIONS
1. **Locate:** Find the start of the "References" or "Bibliography" section. Ignore all text preceding this section.
2. **Extract:** Identify individual reference entries. These typically start with bracketed numbers (e.g., [1], [2]) or bare numbers (1., 2.).
3. **Clean:** - Merge multi-line citations into a single line. 
   - Remove any page numbers or running headers that interrupt a citation.
4. **Format:** Output the citations as a single continuous string. Ensure every citation starts with its bracketed ID (e.g., `[1]`). If the source text uses `1.` format, convert it to `[1]`.

### OUTPUT FORMAT
Your output must be a single string containing ONLY the references, formatted exactly as follows:
"[1] First citation text [2] Second citation text [3] Third citation text [4] ... "

### CONSTRAINTS
- Do NOT output JSON, Markdown lists, or XML.
- Do NOT output the word "References" or "Bibliography" at the start.
- Do NOT output any conversational text (e.g., "Here are the references").
- Do NOT change the content/wording of the citation titles or authors, only clean up the whitespace.

Here is the paper text:
[PAPER CONTENT]
{paper_text}
[END PAPER CONTENT]
"""


def extract_reference_from_pdf_text(
    paper_text: str, model_name: str = "nvidia/nemotron-3-ultra-550b-a55b"
) -> str:
    from utils.llm_backend_utils import call_llm_with_text_prompt

    instructions = papaer_text_to_reference_text_prompt_template.format(
        paper_text=paper_text
    )
    response_dict = call_llm_with_text_prompt(
        prompt=instructions,
        model_name=model_name,
        check_parsed_response_not_none=False,
        return_json=False,
    )
    return response_dict["raw_response"].strip()


def get_paper_references_from_pdf(
    pdf_path: str, model_name: str = "nvidia/nemotron-3-ultra-550b-a55b"
):
    try:
        paper_text = load_paper(pdf_path)
        reference_text = extract_reference_from_pdf_text(
            paper_text, model_name=model_name
        )
        if reference_text:
            return reference_text
        else:
            print(
                f"Method 2: Failed to extract references from {pdf_path}.\nReturn None for refernces."
            )
    except Exception as e:
        print(
            f"Method 2: Failed to extract references from {pdf_path} due to {str(e)}.\nReturn None for refernces."
        )

    return None


def compile_latex(cwd, pdf_file, texfile_name="template", timeout=30):
    import os, shutil, subprocess, traceback, rich

    source_pdf = os.path.join(cwd, f"{texfile_name}.pdf")
    if os.path.exists(source_pdf):
        os.remove(source_pdf)

    env = dict(os.environ)
    for var in ["TEXINPUTS", "TEXMFHOME", "TEXMF", "TEXMFVAR", "TEXMFCONFIG"]:
        env.pop(var, None)

    commands = [
        ["pdflatex", "-interaction=nonstopmode", f"{texfile_name}.tex"],
        ["bibtex", texfile_name],
        ["pdflatex", "-interaction=nonstopmode", f"{texfile_name}.tex"],
        ["pdflatex", "-interaction=nonstopmode", f"{texfile_name}.tex"],
    ]

    execution_logs = []

    for command in commands:
        cmd_str = " ".join(command)
        try:
            result = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,  # Captures stdout/stderr silently
                text=True,
                timeout=timeout,
                env=env,
            )

            execution_logs.append(
                {
                    "cmd": cmd_str,
                    "returncode": result.returncode,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }
            )

        except subprocess.TimeoutExpired:
            execution_logs.append(
                {"cmd": cmd_str, "error": f"TIMEOUT after {timeout}s"}
            )
        except Exception as e:
            execution_logs.append({"cmd": cmd_str, "error": str(e)})

    has_timeout = any(
        "error" in log and "TIMEOUT" in log["error"] for log in execution_logs
    )

    if os.path.exists(source_pdf) and not has_timeout:
        try:
            shutil.move(source_pdf, pdf_file)
        except Exception:
            rich.print(f"[bold red]Error moving generated PDF to {pdf_file}[/bold red]")
            print(traceback.format_exc())
            return False
        return True
    else:
        rich.print(
            f"\n[bold red]❌ PDF Generation Failed (No PDF file produced)[/bold red]"
        )

        for log in execution_logs:
            if "error" in log:
                header_color = "red"
            elif log["returncode"] == 0:
                header_color = "green"
            else:
                header_color = "yellow"  # Warning/Error

            rich.print(
                f"\n[bold {header_color}]---> Ran: {log['cmd']}[/bold {header_color}]"
            )

            if "error" in log:
                rich.print(f"[bold red]SYSTEM ERROR: {log['error']}[/bold red]")
            else:
                if log["stdout"].strip():
                    rich.print(f"[dim]{log['stdout'].strip()}[/dim]")
                if log["stderr"].strip():
                    rich.print(f"[red]{log['stderr'].strip()}[/red]")

        return False


def pdf_to_grid_images(pdf_path, output_dir, scale=2.0):
    """Converts a PDF to 2x2 grid images of its pages.
    Returns a list of paths to the generated grid images.
    """
    doc = pymupdf.open(pdf_path)
    os.makedirs(output_dir, exist_ok=True)

    mat = pymupdf.Matrix(scale, scale)
    pixmaps = []
    for page in doc:
        pix = page.get_pixmap(matrix=mat)
        pixmaps.append(pix)

    grid_image_paths = []

    for i in range(0, len(pixmaps), 4):
        chunk = pixmaps[i : i + 4]

        img_list = []
        for pix in chunk:
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.h, pix.w, pix.n
            )
            img_list.append(img)

        while len(img_list) < 4:
            ref_img = img_list[0]
            white_img = np.ones_like(ref_img) * 255
            img_list.append(white_img)

        row1 = np.hstack((img_list[0], img_list[1]))
        row2 = np.hstack((img_list[2], img_list[3]))
        grid = np.vstack((row1, row2))

        grid_path = os.path.join(output_dir, f"grid_{i//4 + 1}.png")
        grid_bgr = cv2.cvtColor(grid, cv2.COLOR_RGB2BGR)
        cv2.imwrite(grid_path, grid_bgr)

        grid_image_paths.append(grid_path)

    return grid_image_paths


_MD_FENCE_OPEN = re.compile(r"\A\s*```[A-Za-z0-9_+.-]*[ \t]*\r?\n")
_MD_FENCE_CLOSE = re.compile(r"\r?\n```\s*\Z")


class LatexSourceIncomplete(RuntimeError):
    """Raised when an LLM-produced LaTeX source is not a complete document."""


class PdfArtifactInvalid(RuntimeError):
    """Raised when a file that should be a rendered PDF is not one."""


def strip_markdown_fence(text: str) -> str:
    """Strip a surrounding markdown code fence from LLM output.

    A generation cut off mid-stream commonly reaches callers with an opening
    ```latex fence and no closing fence; both cases are removed here so the
    fence never lands in a .tex file.
    """
    if not text:
        return text
    cleaned = _MD_FENCE_OPEN.sub("", text, count=1)
    cleaned = _MD_FENCE_CLOSE.sub("", cleaned, count=1)
    return cleaned


def assert_complete_latex(tex: str, where: str) -> str:
    """Return `tex` without a markdown fence, raising if it is truncated.

    A partial generation is not a paper: LaTeX fails on a source that has no
    \\begin{document}/\\end{document}, and anything downstream (PDF copy, gates,
    artifact registration) then works on garbage. Fail here instead.
    """
    cleaned = strip_markdown_fence(tex)
    if not cleaned.strip():
        raise LatexSourceIncomplete(f"{where}: LaTeX source is empty")
    missing = [
        marker
        for marker in ("\\documentclass", "\\begin{document}", "\\end{document}")
        if marker not in cleaned
    ]
    if missing:
        raise LatexSourceIncomplete(
            f"{where}: LaTeX source is incomplete (missing {', '.join(missing)}); "
            f"the generation was truncated. Length={len(cleaned)} chars, "
            f"tail={cleaned[-120:]!r}"
        )
    return cleaned


def assert_pdf_artifact(pdf_path: str, where: str) -> str:
    """Return `pdf_path`, raising if it is missing, empty or not a PDF."""
    if not osp.exists(pdf_path):
        raise PdfArtifactInvalid(f"{where}: PDF not found at {pdf_path}")
    size = osp.getsize(pdf_path)
    if size == 0:
        raise PdfArtifactInvalid(f"{where}: PDF is empty at {pdf_path}")
    with open(pdf_path, "rb") as f:
        header = f.read(5)
    if header != b"%PDF-":
        raise PdfArtifactInvalid(
            f"{where}: {pdf_path} is not a PDF (size={size} bytes, "
            f"header={header!r}). A .tex source was copied or compilation "
            f"never produced output."
        )
    return pdf_path


def _strip_fence(text: str) -> str:
    """Remove a surrounding markdown code fence from LLM-produced tex."""
    cleaned = re.sub(r"^```(?:latex|tex)?\s*", "", text, count=1, flags=re.I | re.M)
    cleaned = re.sub(r"\s*```$", "", cleaned, count=1, flags=re.M)
    return cleaned


def _extract_braced(text: str, start: int) -> tuple[str, int]:
    """Extract a balanced {...} group starting at `start` (the '{' index).

    Returns (inner_text, index_after_closing_brace).
    """
    depth = 0
    i = start
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
        i += 1
    return "", len(text)


def _add_formatted_runs(p, text: str):
    """Add text to a python-docx paragraph. Commands have already been stripped
    by _strip_layout, so this just adds plain text runs."""
    p.add_run(text)


def _strip_layout(text: str) -> str:
    """Remove LaTeX layout-only commands while keeping argument text.

    cite/ref are converted to bracketed tokens; inline math is kept as plain
    text. Other commands are stripped but their braced arguments are kept.
    """
    # Cite and ref become bracketed tokens before the generic command strip.
    text = re.sub(r"\\cite\{([^}]*)\}", r"[\1]", text)
    text = re.sub(r"\\ref\{([^}]*)\}", r"[\1]", text)
    text = re.sub(r"\\label\{([^}]*)\}", "", text)
    # Inline math $...$ -> keep the inner text.
    text = re.sub(r"\$([^$]+)\$", r"\1", text)
    # Custom IEEEtran author macros: keep the chunk arguments.
    text = re.sub(r"\\Authors(One|Two|Three|Four|Five|Six)\*?\{", "", text)
    # \parbox[t]{width}{content} -> content
    text = re.sub(r"\\parbox(?:\[[^\]]*\])?\{[^}]*\}\{", "", text)
    # \textbf / \textit / \emph / \underline: keep inner text.
    for cmd in ("textbf", "textit", "emph", "underline", "textnormal", "textrm"):
        text = re.sub(r"\\" + cmd + r"\{([^}]*)\}", r"\1", text)
    # \textsuperscript{...} -> keep text (superscript handled at run level).
    text = re.sub(r"\\textsuperscript\{([^}]*)\}", r"\1", text)
    # Drop remaining braced commands but keep their argument text.
    text = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?\{([^}]*)\}", r"\1", text)
    # Drop bare commands.
    text = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", text)
    text = re.sub(r"[{}]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def tex_to_docx(tex_path: str, docx_path: str, base_dir: str | None = None) -> str:
    """Convert a LaTeX paper to a Word document (.docx).

    Converts section/subsection headings, body text, bold/italic emphasis,
    citation markers, inline math, the bibliography, custom IEEEtran author
    macros, abstract/keywords environments, and embedded figures (when the
    image file exists) into a .docx alongside the PDF.

    Raises ValueError if the input tex is missing or empty, and lets
    doc.save() propagate any write error — never ships silently.
    """
    from docx import Document
    from docx.shared import Inches, Pt

    if not osp.exists(tex_path):
        raise ValueError(f"tex_to_docx: source tex not found: {tex_path}")
    tex = _strip_fence(open(tex_path, encoding="utf-8").read())
    if not tex.strip():
        raise ValueError(f"tex_to_docx: source tex is empty: {tex_path}")

    doc = Document()

    # Base style: 11pt Times New Roman, like a typical conference paper.
    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(11)

    # Strip comment lines (% at start of line) for preamble processing.
    tex_no_comments = re.sub(r"(?m)^\s*%.*$", "", tex)

    # ---- Title from preamble ----
    title_match = re.search(r"\\title\{([^}]*)\}", tex_no_comments)
    if title_match:
        doc.add_heading(_strip_layout(title_match.group(1)), level=0)

    # ---- Authors from \\author{\\AuthorsThree{A}{B}{C}} ----
    author_match = re.search(r"\\author\{", tex_no_comments)
    if author_match:
        start = author_match.end() - 1  # position of the opening '{'
        author_block, _ = _extract_braced(tex_no_comments, start)
        # Extract all braced arguments after the \AuthorsN macro name.
        for m in re.finditer(
            r"\\Authors(One|Two|Three|Four|Five|Six)\*?\{", author_block
        ):
            pos = m.end() - 1  # position of the opening '{' of the first arg
            while pos < len(author_block):
                inner, pos = _extract_braced(author_block, pos)
                clean = _strip_layout(inner)
                if clean:
                    p = doc.add_paragraph()
                    p.alignment = 1  # centered
                    r = p.add_run(clean)
                    r.bold = True

    # ---- Work on the document body ----
    doc_start = tex.find("\\begin{document}")
    doc_end = tex.find("\\end{document}")
    body = tex[doc_start + len("\\begin{document}") : doc_end] if doc_start != -1 else tex

    # Strip comment lines (% at start of line).
    body = re.sub(r"(?m)^\s*%.*$", "", body)

    # Split into paragraphs on blank lines / \par.
    paragraphs = re.split(r"\n\s*\n|\\par", body)

    for raw in paragraphs:
        raw = raw.strip()
        if not raw:
            continue

        # Skip preamble-only commands that appear inside the body.
        if raw.startswith("\\title{") or raw.startswith("\\author{") or raw == "\\maketitle":
            continue

        # ---- Abstract environment ----
        abs_start = raw.find("\\begin{abstract}")
        if abs_start != -1:
            abs_end = raw.find("\\end{abstract}")
            abs_body = (
                raw[abs_start + len("\\begin{abstract}") : abs_end]
                if abs_end != -1
                else raw[abs_start + len("\\begin{abstract}") :]
            )
            doc.add_heading("Abstract", level=1)
            p = doc.add_paragraph()
            _add_formatted_runs(p, _strip_layout(abs_body))
            continue

        # ---- IEEEkeywords environment ----
        if raw.startswith("\\begin{IEEEkeywords}"):
            kw_end = raw.find("\\end{IEEEkeywords}")
            kw_body = (
                raw[len("\\begin{IEEEkeywords}") : kw_end]
                if kw_end != -1
                else raw[len("\\begin{IEEEkeywords}") :]
            )
            doc.add_heading("Keywords", level=2)
            p = doc.add_paragraph()
            _add_formatted_runs(p, _strip_layout(kw_body))
            continue

        # ---- Bibliography block ----
        if raw.startswith("\\begin{thebibliography}"):
            doc.add_heading("References", level=1)
            end_marker = raw.find("\\end{thebibliography}")
            bib_body = (
                raw[len("\\begin{thebibliography}") : end_marker]
                if end_marker != -1
                else raw[len("\\begin{thebibliography}") :]
            )
            for chunk in re.split(r"\\bibitem(?:\[[^\]]*\])?\{", bib_body)[1:]:
                key, _, entry_text = chunk.partition("}")
                entry_text = _strip_layout(entry_text).strip()
                if entry_text:
                    p = doc.add_paragraph(style="List Number")
                    p.add_run(f"[{key}] ").bold = True
                    _add_formatted_runs(p, entry_text)
            continue

        # ---- Figure inclusion ----
        fig_match = re.search(
            r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", raw
        )
        if fig_match:
            target = fig_match.group(1).strip()
            img_path = (
                target
                if osp.isabs(target)
                else (osp.join(base_dir, target) if base_dir else target)
            )
            if osp.exists(img_path):
                try:
                    doc.add_picture(img_path, width=Inches(6.0))
                    doc.paragraphs[-1].alignment = 1  # center
                except Exception:
                    doc.add_paragraph(
                        f"[Figure: {target} (image could not be embedded)]"
                    )
            else:
                doc.add_paragraph(f"[Figure: {target} (file not found)]")
            raw = raw.replace(fig_match.group(0), "").strip()
            if not raw:
                continue

        # ---- Section headings ----
        sec_match = re.match(
            r"\\(section|subsection|subsubsection|paragraph)\*?\{([^}]*)\}", raw
        )
        if sec_match:
            level = {"section": 1, "subsection": 2, "subsubsection": 3,
                     "paragraph": 4}[sec_match.group(1)]
            doc.add_heading(
                _strip_layout(sec_match.group(2)), level=level
            )
            raw = raw[sec_match.end() :].strip()

        # ---- Body paragraph ----
        text = _strip_layout(raw)
        if text:
            p = doc.add_paragraph()
            _add_formatted_runs(p, text)

    doc.save(docx_path)
    return docx_path
