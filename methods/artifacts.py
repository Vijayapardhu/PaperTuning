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

"""The completed-artifact paths and the provenance stamp every gate report carries."""

from __future__ import annotations

import hashlib
import os
import os.path as osp


def final_tex_path(base_dir: str) -> str:
    """The completed paper's .tex: the refinement output, validated.

    Gates, provenance hashes and artifact registration must all bind to the
    paper that was actually compiled, never to the pre-refinement draft.
    """
    from utils.pdf_utils import assert_complete_latex

    path = osp.join(base_dir, "content_refinement_workdir", "final_refined_paper.tex")
    if not osp.exists(path):
        raise FileNotFoundError(f"no final .tex at {path}")
    with open(path, encoding="utf-8") as f:
        assert_complete_latex(f.read(), f"final_tex_path({base_dir})")
    return path


def final_pdf_path(base_dir: str) -> str:
    return osp.join(base_dir, "final_paper.pdf")


def compile_log_path(base_dir: str) -> str | None:
    """Newest LaTeX log produced by the content-refinement compile, if any."""
    import glob

    for pattern in (
        osp.join(base_dir, "content_refinement_workdir", "*.log"),
        osp.join(base_dir, "*.log"),
    ):
        found = sorted(glob.glob(pattern), key=osp.getmtime, reverse=True)
        if found:
            return found[0]
    return None


def sha256_file(path: str) -> str | None:
    if not path or not osp.exists(path):
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def provenance(base_dir: str, job_id: str | None, attempt: int | None) -> dict:
    """Bind a gate report to the exact artifacts and attempt that produced it."""
    return {
        "job_id": job_id,
        "attempt": attempt,
        "tex_path": osp.relpath(final_tex_path(base_dir), base_dir).replace(os.sep, "/"),
        "tex_sha256": sha256_file(final_tex_path(base_dir)),
        "pdf_sha256": sha256_file(final_pdf_path(base_dir)),
        "code_version": code_version(),
    }


_CODE_VERSION: str | None = None


def code_version() -> str:
    """Git commit of the running code (falls back to a constant in a sdist)."""
    global _CODE_VERSION
    if _CODE_VERSION is None:
        root = osp.dirname(osp.dirname(osp.abspath(__file__)))
        head = osp.join(root, ".git")
        try:
            with open(osp.join(head, "HEAD"), encoding="utf-8") as f:
                ref = f.read().strip()
            if ref.startswith("ref: "):
                with open(osp.join(head, ref[5:]), encoding="utf-8") as f:
                    _CODE_VERSION = f.read().strip()
            else:
                _CODE_VERSION = ref
        except OSError:
            _CODE_VERSION = "unknown"
    return _CODE_VERSION