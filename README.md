# Paper Orchestra

A multi-agent framework for automated AI research paper writing. Transforms raw research materials (idea + experimental log) into submission-ready LaTeX manuscripts, with provider-routed LLM calls, code-executed figures, multi-source literature enrichment with a dynamic exploration cache, plagiarism checking, fact verification, checkpoint/resume, an AI pipeline watcher, and Streamlit + Next.js web UIs.

## Key Features

- **Provider-routed LLM calls** — text/VLM calls go through OpenAI-compatible providers chosen by provider (not model name) via `utils/llm_backend_utils.py`; default model `nvidia/nemotron-3-ultra-550b-a55b`. SaaS runs inject a single allowlisted key/base/model (`PAPER_LLM_API_KEY`, `PAPER_LLM_BASE_URL`, `PAPER_LLM_MODEL`, see `utils/llm_env.py`).
- **Code-executed figures (no AI image model)** — plots *and* diagrams are produced by executing LLM-written matplotlib code locally (`utils/paper_banana_utils.py`). A numeric guard verifies every data value named in the figure description appears as a literal in the code; failed generations get repair rounds, and the AI watcher renders a deterministic fallback chart instead of wrong-data figures. `--image_model_name` is deprecated and ignored.
- **Dynamic exploration cache** — literature discovery/enrichment progress is saved to `<output_dir>/literature_agent_output/exploration_cache.json` after *every* completed search task and *every* enriched candidate. A crashed/killed run resumes mid-exploration instead of re-running searches; the cache is deleted automatically after a successful run (disable with `--no-exploration-cache` / `PAPER_EXPLORATION_CACHE=0`).
- **AI pipeline watcher** — supervises `run.log`, records incidents to `watcher_incidents.jsonl`, and repairs plot-data failures with deterministic charts (`methods/pipeline_watcher.py`). Enabled automatically with `--verbose` (or `--watchdog`); `scripts/watch_folder.py` attaches it to an existing run.
- **Multi-source literature enrichment** — Semantic Scholar, arXiv, Crossref, OpenAlex, and PubMed. arXiv uses a polite serialized client (≥3.5 s between calls, `Retry-After` honoured) with a circuit breaker (3 consecutive failures → 300 s cooldown). IEEE Xplore is **off by default** (its endpoint currently returns HTTP 596 for every query); control with `SCHOLAR_DISABLE_SOURCES`.
- **Checkpoint & resume** — each step is checkpointed with content fingerprints (file contents + models + cutoff), so resume skips completed steps and any input change correctly invalidates stale steps.
- **Verbose run logs** — `--verbose` tees all output to `<output_dir>/run.log` (appended on resume) for live progress tracking.
- **LaTeX templates** — CVPR 2025, ICLR 2025, IEEE Transactions, and IEEE Conference 2019 (with 1–6 author layout macros). The web admin can upload a template ZIP, verify it compiles, and enable it. `--target_pages N` budgets the *total* length including references.
- **Plagiarism check & auto-fix** — verbatim (6-gram), near-copy (word-set Jaccard), and semantic (cosine) similarity detection with LLM rewriting and cite/ref/label/math validation.
- **Fact check & quality gates** — verifies citations against retrieved sources, flags unsupported claims, and runs boilerplate, bibliography-dedup, and number-consistency gates.
- **Graceful LaTeX compile** — compilation failures are non-fatal; the .tex draft is preserved as final output.

## Architecture

The pipeline runs end-to-end with checkpoint/resume at every stage:

![Paper Orchestra Architecture](architecture_diagram.png)

## Installation

```bash
git clone https://github.com/Vijayapardhu/PaperTuning.git
cd PaperTuning
conda create -n paper_orchestra python=3.11
conda activate paper_orchestra
pip install -r requirements.txt
```

Diagram-generation scripts optionally need Graphviz on `PATH` (e.g. `C:\Program Files\Graphviz\bin` on Windows).

## Environment Variables

Create a `.env` file in the project root:

```env
# Required (standalone runs): NVIDIA API — default provider
NVIDIA_API_KEY=your_nvidia_api_key
NVIDIA_API_BASE=https://integrate.api.nvidia.com/v1

# Optional: Tokenharbour / DeepSeek (alternative OpenAI-compatible provider)
TOKENHARBOUR_API_KEY=your_tokenharbour_api_key
TOKENHARBOUR_API_BASE=https://tokenharbor.ai/v1

# Optional: Gemini (only when a Gemini model is selected for text/VLM calls)
GEMINI_API_KEY=your_gemini_api_key

# Optional: Semantic Scholar (citation enrichment, 1 req/sec)
SEMANTIC_SCHOLAR_API_KEY=your_semantic_scholar_api_key

# Literature sources: comma-separated exclusions (IEEE Xplore is off by
# default because its API returns HTTP 596; set to "" to re-enable all)
SCHOLAR_DISABLE_SOURCES=ieee

# Optional: disable the literature exploration cache (default on)
# PAPER_EXPLORATION_CACHE=0

# Optional: contact for the polite arXiv client User-Agent
# CONTACT_EMAIL=you@example.com
```

SaaS/worker runs instead inject `PAPER_LLM_PROVIDER`, `PAPER_LLM_API_KEY`, `PAPER_LLM_BASE_URL`, and `PAPER_LLM_MODEL`; the worker passes only allowlisted variables to pipeline children.

## Usage

### CLI (single run)

```bash
python paper_writing_cli.py \
  --raw_materials_dir demo_logs/run_atp_fr/raw_materials \
  --output_dir demo_logs/run_atp_fr \
  --latex_template_dir templates/cvpr2025 \
  --use_plotting True \
  --plotting_model_name nvidia/nemotron-3-ultra-550b-a55b \
  --target_pages 6 \
  --verbose \
  --plagiarism_threshold 0.25 \
  --fact_check_threshold 0.5
```

Useful flags:

| Flag | Effect |
|------|--------|
| `--verbose` | Tee output to `<output_dir>/run.log`; auto-enables the AI watcher |
| `--watchdog` / `--no-watchdog` | Force-enable / disable the AI watcher |
| `--no-exploration-cache` | Disable the dynamic literature exploration cache |
| `--target_pages N` | Total page budget including references (≤ template limit) |
| `--resume-session <dir>` | Resume a previous output directory |
| `--recheck-gates` | Skip the writer; only re-run quality gates on existing output |
| `--image_model_name` | Deprecated, ignored (plotting is code-based) |

### Resume a run

Reuse the same `--output_dir` (add `--resume-session <dir>` when it differs from `--output_dir`) to resume from checkpoint; completed steps are skipped and literature exploration resumes from `exploration_cache.json` if a previous run was interrupted.

```bash
python paper_writing_cli.py \
  --raw_materials_dir demo_logs/run_atp_fr/raw_materials \
  --output_dir demo_logs/run_atp_fr \
  --latex_template_dir templates/cvpr2025 \
  --use_plotting True \
  --verbose \
  --resume-session demo_logs/run_atp_fr
```

### Web UIs

Streamlit:

```bash
streamlit run frontend/app.py
# or on Windows: run.bat
# or on Mac/Linux:  run.sh
```

Open http://localhost:8501. The UI provides paper topic/idea/experimental-log inputs, template selection, plotting toggle, thresholds, session management (new/open/resume), live timeline, plagiarism/fact-check reports, and downloads.

The Next.js app in `web/` provides the run dashboard plus an admin area for LaTeX templates: upload a template ZIP (safely extracted and validated), verify it compiles with pdflatex/bibtex, then enable it for runs — with an optional total `target_pages` budget per run.

## Pipeline Stages

1. **Outline Generation** — paper outline with citation hints and a plotting plan
2. **Literature Review** — multi-source enrichment (Semantic Scholar, arXiv, Crossref, OpenAlex, PubMed; IEEE off by default) with dynamically cached exploration + citation verification
3. **Plotting** — code-executed matplotlib plots and diagrams (provider text model writes code; numeric guard + critic rounds + watcher fallback)
4. **Section Writing** — full LaTeX draft
5. **Plagiarism Check** — verbatim/near-copy/semantic detection + LLM auto-fix
6. **Boilerplate Check** — fails build if pipeline/template boilerplate leaks into output
7. **Bibliography Deduplication** — removes duplicate references, remaps citation keys
8. **Number Consistency** — checks abstract/text numbers against table values
9. **Fact Check** — verifies citations support claims; flags invented details
10. **Content Refinement** — LaTeX compile + reviewer feedback loop
11. **Compile** — final PDF (falls back to .tex if LaTeX packages missing)

The AI watcher supervises all stages when enabled (`--verbose`/`--watchdog`).

## Project Structure

```
paper-orchestra/
├── README.md
├── requirements.txt
├── paper_writing_cli.py            # CLI entry (--verbose, --watchdog, --no-exploration-cache, --target_pages)
├── frontend/
│   └── app.py                      # Streamlit web UI
├── web/                            # Next.js app (run dashboard, admin template upload/verify/enable)
├── methods/
│   ├── pipeline.py                 # generate_paper orchestration + quality gates
│   ├── pipeline_watcher.py         # AI watcher: incidents + deterministic fallback charts
│   ├── checkpoint.py               # checkpoint/resume input fingerprints
│   ├── paper_writer.py
│   ├── paper_writer_with_plotting.py   # pipeline with plotting + all checks
│   ├── llm_image.py                # Mistral image tool (unlisted diagrams only)
│   ├── diagram_generation.py       # deterministic Graphviz/matplotlib diagram registry
│   └── agents/                     # outline, literature review, plotting, section writing, refinement
├── utils/
│   ├── llm_backend_utils.py        # provider routing (OpenAI-compatible clients)
│   ├── openai_utils.py             # OpenAI-compatible client helpers
│   ├── llm_env.py                  # env loading + SaaS key injection
│   ├── gemini_utils.py             # Gemini text/VLM (only for selected Gemini models)
│   ├── paper_banana_utils.py       # code-executed figure generation + numeric guard
│   ├── scholar_utils.py            # multi-source enrichment (arXiv polite client + breaker; IEEE off default)
│   ├── plagiarism.py               # plagiarism detection + auto-fix
│   ├── fact_check.py               # fact verification + boilerplate + dedup + number checks
│   └── pdf_utils.py                # LaTeX compilation (non-fatal)
├── scripts/
│   ├── extract_template_zip.py     # safe LaTeX-template ZIP extraction/validation
│   └── watch_folder.py             # standalone AI watcher for an existing output folder
├── services/orchestrator/
│   └── worker.py                   # SaaS run worker (allowlisted child env)
├── templates/
│   ├── cvpr2025/                   # CVPR 2025 LaTeX template
│   ├── iclr2025/                   # ICLR 2025 LaTeX template
│   ├── ieeetransactions2025/       # IEEE Transactions LaTeX template
│   └── ieee-conference-2019/       # IEEE conference template (1-6 author macros)
└── tests/                          # resume, exploration cache, plotting routing, watcher, plagiarism, gates, provider routing
```

## Configuration Values

| Setting | Default |
|---------|---------|
| Default text model | `nvidia/nemotron-3-ultra-550b-a55b` |
| Plotting model | Provider text model (writes matplotlib code; no image model) |
| Literature sources | Semantic Scholar, arXiv, Crossref, OpenAlex, PubMed (IEEE Xplore off) |
| Exploration cache | On (`exploration_cache.json`, deleted on success) |
| arXiv client | Serialized, ≥3.5 s between calls; breaker: 3 failures → 300 s cooldown |
| Semantic Scholar rate limit | ≤1 req/sec |
| Plagiarism threshold | `0.25` (range 0.05–0.6) |
| Fact-check threshold | `0.5` (range 0.05–0.95) |
| Target pages | Unset (template guidelines only); if set, total incl. references |
| NVIDIA API base | `https://integrate.api.nvidia.com/v1` |
| Tokenharbour API base | `https://tokenharbor.ai/v1` |

## Constraints

- The NVIDIA integrate API is chat/completions only — no image generation (`/v1/images/generations` returns 404). Plotting therefore never calls an AI image model: figures are matplotlib code executed locally, and any directly generated LLM image is reserved for unlisted, label-free diagrams (`methods/llm_image.py`).
- Plot/diagram code must use plain ASCII text (emoji/pictographs render as missing glyphs in headless matplotlib fonts); generated code is sanitized accordingly.
- IEEE Xplore is excluded from enrichment by default (`SCHOLAR_DISABLE_SOURCES=ieee`): its API currently returns HTTP 596 for every query, so each candidate would burn a throttle + backoff + retry for zero records.
- arXiv calls are serialized at ≥3.5 s intervals with jitter and `Retry-After` handling; after 3 consecutive failures the source is circuit-broken for 300 s while other sources continue.
- Semantic Scholar calls are sequential at ≤1 req/sec.
- `NVIDIA_API_KEY` is whitespace-trimmed before use (cmd /c set captures trailing spaces).
- `--target_pages` is a *total* budget (references included) and cannot exceed the template's page limit when one is configured; it is fingerprinted so resume behaves correctly.
- LaTeX compilation is non-fatal; .tex draft is preserved if PDF fails.

## Citation

If you use this work, please cite:

```bibtex
@misc{pardhu2026paperorchestra,
  title={Paper Orchestra: Automated Research Paper Writing with Provider-Routed Models, Code-Executed Figures, and Fact Verification},
  author={Pardhu, M Vijaya},
  year={2026},
  note={Extended fork of PaperOrchestra with provider-routed LLM calls, code-executed figures with numeric guards and AI-watcher fallbacks, dynamic literature exploration caching, plagiarism check and auto-fix, fact verification, checkpoint/resume, and Streamlit + Next.js UIs}
}
```

## Disclaimer

This is a modified fork of Google Research's PaperOrchestra. It is not an officially supported Google product.
