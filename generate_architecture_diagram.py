"""Generate Paper Orchestra architecture diagram using matplotlib code."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import os

OUT = "architecture_diagram.png"
os.makedirs("diagrams", exist_ok=True)

fig, ax = plt.subplots(figsize=(14, 10))
ax.set_xlim(0, 100)
ax.set_ylim(0, 70)
ax.axis("off")

# Colors
NVIDIA_BLUE = "#2563eb"
PAPER_BLUE = "#3b82f6"
ACCENT = "#1d4ed8"
LIGHT = "#eff6ff"
GREEN = "#10b981"
RED = "#ef4444"
GRAY = "#6b7280"
DARK = "#1f2937"

def box(x, y, w, h, text, facecolor=LIGHT, edgecolor=NVIDIA_BLUE, fontsize=10, textcolor=DARK, bold=False, rounded=True):
    if rounded:
        bbox = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.1,rounding_size=1.5",
                              facecolor=facecolor, edgecolor=edgecolor, linewidth=1.5)
    else:
        bbox = mpatches.Rectangle((x, y), w, h, facecolor=facecolor, edgecolor=edgecolor, linewidth=1.5)
    ax.add_patch(bbox)
    ax.text(x + w/2, y + h/2, text, ha="center", va="center", fontsize=fontsize,
            color=textcolor, weight="bold" if bold else "normal")
    return bbox

def arrow(x1, y1, x2, y2, color=GRAY, lw=1.5, style="-|>", label=None, label_pos=(0.5, 0.5), alpha=1.0):
    arr = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style, mutation_scale=14,
                          color=color, linewidth=lw, shrinkA=2, shrinkB=2, alpha=alpha)
    ax.add_patch(arr)
    if label:
        lx = x1 + (x2 - x1) * label_pos[0]
        ly = y1 + (y2 - y1) * label_pos[1]
        ax.text(lx, ly, label, ha="center", va="center", fontsize=8, color=color,
                backgroundcolor="white", weight="bold")

# Title
ax.text(50, 67, "Paper Orchestra — Pipeline Architecture", ha="center", va="center",
        fontsize=18, fontweight="bold", color=DARK)
ax.text(50, 63.5, "Multi-agent research paper generation — NVIDIA-only routing, code-generated figures, plagiarism & fact checks",
        ha="center", va="center", fontsize=10, color=GRAY)

# --- Left column: Inputs ---
box(2, 52, 14, 10, "Raw Materials\n(Research Idea\n+ Experimental Log)", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(2, 38, 14, 10, "LLM Models\nNVIDIA nemotron-3-ultra-550b-a55b\ndeepseek-v4.1-flash:free\n(Tokenharbour)", facecolor="#dbeafe", edgecolor=NVIDIA_BLUE, fontsize=8.5)

box(2, 24, 14, 10, "Semantic Scholar\nCitation Enrichment\n(1 req/sec)", facecolor="#dcfce7", edgecolor=GREEN, fontsize=8.5)

box(2, 10, 14, 10, "LaTeX Templates\nCVPR 2025 · ICLR 2025\nIEEE Transactions", facecolor="#f3e8ff", edgecolor="#7c3aed", fontsize=8.5)

# --- Center column: Pipeline stages ---
box(22, 52, 20, 10, "Outline Generation", facecolor=LIGHT, edgecolor=NVIDIA_BLUE, fontsize=10, bold=True)

box(22, 38, 20, 10, "Literature Review\n(citation verification)", facecolor=LIGHT, edgecolor=NVIDIA_BLUE, fontsize=10, bold=True)

box(22, 30, 20, 10, "Plotting\n(matplotlib code-generated figures)", facecolor=LIGHT, edgecolor=NVIDIA_BLUE, fontsize=10, bold=True)

box(22, 22, 20, 10, "Section Writing\n(LaTeX draft)", facecolor=LIGHT, edgecolor=NVIDIA_BLUE, fontsize=10, bold=True)

box(22, 14, 20, 10, "Plagiarism Check\n(auto-fix + rewrite)", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(48, 14, 20, 10, "Boilerplate Check\n(pipeline text removal)", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(48, 22, 20, 10, "Bibliography\nDeduplication", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(48, 30, 20, 10, "Number Consistency\n(text vs tables)", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(48, 38, 20, 10, "Fact Check\n(citation→claim verification)", facecolor="#fef3c7", edgecolor="#d97706", fontsize=9, bold=True)

box(22, 6, 20, 10, "Content Refinement\n(LaTeX compile)", facecolor="#dbeafe", edgecolor=NVIDIA_BLUE, fontsize=9, bold=True)

# --- Right column: Output ---
box(74, 52, 20, 10, "Final Output\nPDF + LaTeX Source\n+ Plagiarism Report", facecolor="#dcfce7", edgecolor=GREEN, fontsize=9, bold=True)

box(74, 38, 20, 10, "Streamlit Web UI\n(session management · live timeline\n· plagiarism · fact-check tabs)", facecolor="#dbeafe", edgecolor=NVIDIA_BLUE, fontsize=8.5)

box(74, 24, 20, 10, "Checkpoint / Resume\n(skip completed steps · session ID)", facecolor="#dcfce7", edgecolor=GREEN, fontsize=8.5)

# --- Arrows ---
# Inputs → Outline
arrow(16, 57, 22, 57, color=NVIDIA_BLUE, lw=2)
arrow(16, 43, 22, 43, color=GREEN, lw=1.5)
arrow(16, 29, 22, 30, color=NVIDIA_BLUE, lw=1.5)
arrow(16, 15, 22, 22, color=NVIDIA_BLUE, lw=1.5)

# Pipeline flow
arrow(42, 57, 42, 48, color=NVIDIA_BLUE, lw=2)
arrow(42, 43, 42, 35, color=NVIDIA_BLUE, lw=2)
arrow(42, 32, 42, 27, color=NVIDIA_BLUE, lw=2)
arrow(42, 27, 42, 17, color=NVIDIA_BLUE, lw=2)
arrow(42, 16, 42, 11, color=NVIDIA_BLUE, lw=2)

# Plagiarism → Boilerplate (rightward)
arrow(42, 19, 48, 19, color="#d97706", lw=1.5)
arrow(68, 19, 48, 19, color="#d97706", lw=1.5)  # back from boilerplate? no, just left
# Actually make it a loop: plagiarism -> boilerplate -> dedup -> number -> fact -> back to section writing area? 
# Simpler: plagiarism -> boilerplate -> dedup -> number -> fact -> content refinement
arrow(68, 19, 68, 27, color="#d97706", lw=1.5)  # boilerplate down
arrow(68, 27, 68, 33, color="#d97706", lw=1.5)  # dedup down
arrow(68, 33, 68, 43, color="#d97706", lw=1.5)  # number down... actually fact is at 38
# Let me restructure: checks go leftward then up
arrow(68, 19, 42, 19, color="#d97706", lw=1.5)  # boilerplate -> plagiarism? no

# Let me just draw clean rightward/downward flow for checks
arrow(42, 19, 58, 19, color="#d97706", lw=1.5)  # section writing -> plagiarism
arrow(58, 19, 58, 17, color="#d97706", lw=1.5)
arrow(58, 17, 42, 17, color="#d97706", lw=1.5)  # hmm

# Simpler: just connect section writing to plagiarism block row
arrow(42, 17, 58, 17, color="#d97706", lw=1.5)

# Plagiarism row: plagiarism(22) -> boilerplate(48) -> dedup(48) wait they're at same x=48 different y
# Let me draw: section writing -> plagiarism, then plagiarism -> boilerplate (right), boilerplate -> dedup (down), dedup -> number (down), number -> fact (down), fact -> content refinement (left/up)
arrow(42, 14, 48, 14, color="#d97706", lw=1.5)  # section writing -> plagiarism row (plagiarism at y14)
arrow(48, 14, 68, 14, color="#d97706", lw=1.5)  # plagiarism -> boilerplate
arrow(68, 14, 68, 22, color="#d97706", lw=1.5)  # boilerplate -> dedup
arrow(68, 22, 68, 30, color="#d97706", lw=1.5)  # dedup -> number
arrow(68, 30, 68, 38, color="#d97706", lw=1.5)  # number -> fact
arrow(68, 38, 42, 38, color="#d97706", lw=1.5)  # fact -> back to section writing? no, fact -> content refinement
arrow(48, 38, 42, 6, color=NVIDIA_BLUE, lw=1.5)  # fact -> content refinement (diagonal-ish)

# Content refinement -> output
arrow(42, 6, 42, 11, color=NVIDIA_BLUE, lw=1.5)  # already have
arrow(42, 11, 42, 6, color=NVIDIA_BLUE, lw=1.5)  # refine down... already at 6
arrow(42, 6, 68, 6, color=GREEN, lw=2)  # refinement -> output row? output is at 52. Let me route refinement right then up
arrow(42, 6, 74, 6, color=GREEN, lw=2)
arrow(74, 6, 74, 57, color=GREEN, lw=2)

# Models -> sections (LLM routing)
arrow(16, 33, 22, 48, color=NVIDIA_BLUE, lw=1, alpha=0.5)
arrow(16, 33, 22, 32, color=NVIDIA_BLUE, lw=1, alpha=0.5)
arrow(16, 33, 22, 27, color=NVIDIA_BLUE, lw=1, alpha=0.5)

# Semantic scholar -> literature review
arrow(16, 29, 22, 39, color=GREEN, lw=1.5)

# Templates -> section writing / output
arrow(16, 15, 22, 22, color="#7c3aed", lw=1, alpha=0.6)

# UI box
arrow(74, 38, 42, 57, color=NVIDIA_BLUE, lw=1, alpha=0.4, label="UI drives pipeline", label_pos=(0.7, 0.5))

# Checkpoint note
ax.text(74, 16, "Checkpoint saved after each step — resume skips completed stages", ha="center", va="center",
        fontsize=8, color=GRAY, style="italic")

plt.tight_layout()
plt.savefig(OUT, dpi=150, bbox_inches="tight", facecolor="white")
print(f"Saved {OUT}")
