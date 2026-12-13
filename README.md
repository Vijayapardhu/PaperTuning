# Paper Orchestra

A multi-agent framework for automated AI research paper writing. Transforms raw research materials (idea + experimental log) into submission-ready LaTeX manuscripts, with end-to-end NVIDIA model routing, code-generated figures, plagiarism checking, fact verification, checkpoint/resume, and a Streamlit web UI.

## Key Features

- **NVIDIA-only LLM routing** — all text/VLM calls route through NVIDIA's integrate API (`integrate.api.nvidia.com/v1`) using `nemotron-3-ultra-550b-a55b` (default). No Google Gemini fallback.
- **Tokenharbour / DeepSeek support** — `deepseek-v4.1-flash:free` via `https://tokenharbor.ai/v1` (text-only, image parts dropped).
- **Code-generated figures** — all plots and diagrams are produced through matplotlib code execution (no AI image generation).
- **Plagiarism check & auto-fix** — verbatim (6-gram), near-copy (word-set Jaccard), and semantic (cosine) similarity detection with LLM rewriting and cite/ref/label/math validation.
- **Fact check** — verifies citations against retrieved sources and flags technical claims not present in user input.
- **Checkpoint & resume** — each pipeline step is checkpointed; resume skips completed steps to avoid duplicate API calls.
- **Session management** — Streamlit UI with multiple named sessions, open/resume existing runs.
- **LaTeX templates** — CVPR 2025, ICLR 2025, and IEEE Transactions templates supported.
- **Semantic Scholar enrichment** — citation verification via Semantic Scholar API (sequential at ≤1 req/sec).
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

## Environment Variables

Create a `.env` file in the project root:

```env
# Required: NVIDIA API (all LLM calls route through NVIDIA)
NVIDIA_API_KEY=your_nvidia_api_key
NVIDIA_API_BASE=https://integrate.api.nvidia.com/v1

# Optional: Tokenharbour / DeepSeek (alternative LLM provider)
TOKENHARBOUR_API_KEY=your_tokenharbour_api_key
TOKENHARBOUR_API_BASE=https://tokenharbor.ai/v1

# Optional: Semantic Scholar (citation enrichment, 1 req/sec)
SEMANTIC_SCHOLAR_API_KEY=your_semantic_scholar_api_key
```

## Usage

### CLI (single run)

```bash
python paper_writing_cli.py \
  --raw_materials_dir demo_logs/run_atp_fr/raw_materials \
  --output_dir demo_logs/run_atp_fr \
  --latex_template_dir templates/cvpr2025 \
  --use_plotting True \
  --plotting_model_name nvidia/nemotron-3-ultra-550b-a55b \
  --plagiarism_threshold 0.25 \
  --fact_check_threshold 0.5
```

### Resume a run

Reuse the same `--output_dir` to resume from checkpoint; completed steps are skipped.

```bash
python paper_writing_cli.py \
  --raw_materials_dir demo_logs/run_atp_fr/raw_materials \
  --output_dir demo_logs/run_atp_fr \
  --latex_template_dir templates/cvpr2025 \
  --use_plotting True
```

### Streamlit web UI

```bash
streamlit run frontend/app.py
# or on Windows: run.bat
# or on Mac/Linux:  run.sh
```

Open http://localhost:8501. The UI provides:
- Paper topic, research idea, experimental log inputs
- CVPR/ICLR/IEEE template selection
- Generate figures toggle, plagiarism & fact-check thresholds
- Session management (new/open/resume runs)
- Live timeline, plagiarism report, fact-check report, results downloads

## Pipeline Stages

1. **Outline Generation** — paper outline with citation hints
2. **Literature Review** — Semantic Scholar enrichment + citation verification
3. **Plotting** — code-generated matplotlib figures (6 figures)
4. **Section Writing** — full LaTeX draft
5. **Plagiarism Check** — verbatim/near-copy/semantic detection + LLM auto-fix
6. **Boilerplate Check** — fails build if pipeline/template boilerplate leaks into output
7. **Bibliography Deduplication** — removes duplicate references, remaps citation keys
8. **Number Consistency** — checks abstract/text numbers against table values
9. **Fact Check** — verifies citations support claims; flags invented details
10. **Content Refinement** — LaTeX compile + reviewer feedback loop
11. **Compile** — final PDF (falls back to .tex if LaTeX packages missing)

## Project Structure

```
PaperTuning/
├── README.md
├── .env                          # API keys (NVIDIA, Tokenharbour, Semantic Scholar)
├── requirements.txt              # Python dependencies
├── run.bat / run.sh              # one-command Streamlit launcher
├── run_atp_fr.bat                # example CLI launcher (ATP-FR paper, NVIDIA)
├── run_atp_fr_deepseek.bat       # example CLI launcher (ATP-FR paper, DeepSeek)
├── paper_writing_cli.py          # pipeline entry point
├── methods/
│   ├── paper_writer.py
│   ├── paper_writer_with_plotting.py   # pipeline with plotting + all checks
│   └── agents/                   # outline, literature, section writing, refinement, plotting
├── utils/
│   ├── llm_backend_utils.py      # NVIDIA / Tokenharbour routing + content normalization
│   ├── openai_utils.py           # NVIDIA / Tokenharbour OpenAI-compatible clients
│   ├── plagiarism.py             # plagiarism detection + auto-fix
│   ├── fact_check.py             # fact verification + boilerplate + dedup + number checks
│   ├── pdf_utils.py              # LaTeX compilation (non-fatal)
│   ├── paper_banana_utils.py     # code-based figure generation (matplotlib)
│   ├── scholar_utils.py          # Semantic Scholar enrichment
│   └── ...
├── templates/
│   ├── cvpr2025/                 # CVPR 2025 LaTeX template
│   ├── iclr2025/                 # ICLR 2025 LaTeX template
│   └── ieeetransactions2025/     # IEEE Transactions LaTeX template
├── frontend/
│   └── app.py                    # Streamlit web UI
├── tests/
│   └── test_plagiarism.py        # plagiarism module tests
└── templates/                    # LaTeX conference templates
```

## Configuration Values

| Setting | Default |
|---------|---------|
| Default text model | `nvidia/nemotron-3-ultra-550b-a55b` |
| DeepSeek model (Tokenharbour) | `deepseek-v4.1-flash:free` |
| Plagiarism threshold | `0.25` (range 0.05–0.6) |
| Fact-check threshold | `0.5` (range 0.05–0.95) |
| Semantic Scholar rate limit | ≤1 req/sec |
| NVIDIA API base | `https://integrate.api.nvidia.com/v1` |
| Tokenharbour API base | `https://tokenharbor.ai/v1` |

## Constraints

- NVIDIA integrate API is chat/completions only — no image generation (`/v1/images/generations` returns 404).
- All figures are code-generated via matplotlib; no AI image generation.
- Semantic Scholar calls are sequential at ≤1 req/sec (~500 requests/day anticipated).
- `NVIDIA_API_KEY` is whitespace-trimmed before use (cmd /c set captures trailing spaces).
- LaTeX compilation is non-fatal; .tex draft is preserved if PDF fails.

## Citation

If you use this work, please cite:

```bibtex
@misc{pardhu2026paperorchestra,
  title={Paper Orchestra: Automated Research Paper Writing with NVIDIA Models, Plagiarism Checking, and Fact Verification},
  author={Pardhu, M Vijaya},
  year={2026},
  note={Extended fork of PaperOrchestra with NVIDIA-only LLM routing, code-generated figures, plagiarism check and auto-fix, fact verification, checkpoint/resume, and Streamlit UI}
}
```

## Disclaimer

This is a modified fork of Google Research's PaperOrchestra. It is not an officially supported Google product.
