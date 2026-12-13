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

"""Paper Orchestra — single-page web interface.

All inputs (topic, idea, experimental log, figures) live here. Runs the
paper-writing pipeline on NVIDIA models and streams every process step live.
Run:  streamlit run frontend/app.py   (or ./run.bat / ./run.sh)
"""

import streamlit as st
import os
import json
import sys
import time
import threading
import datetime
import shutil
import tempfile
import zipfile
import io
import subprocess
import signal
import ctypes
from streamlit.runtime.scriptrunner import add_script_run_ctx
from dotenv import load_dotenv
from frontend_utils import send_notification_email

load_dotenv()

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

st.set_page_config(
    page_title="Paper Orchestra — AI Paper Writer",
    page_icon="🎻",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================================
# CSS — depth UI: elevated layers, shadows, responsive compact layout
# ============================================================================
st.markdown(
    """
<style>
:root {
  --ink: #0f172a; --muted: #475569; --line: #cbd5e1; --card: #ffffff;
  --accent: #2563eb; --accent-bg: #eff6ff; --ok: #10b981; --ok-bg: #ecfdf5;
  --warn: #b45309; --warn-bg: #fef3c7; --bg: #ffffff;
  --shadow-sm: 0 1px 2px 0 rgb(0 0 0 / 0.05);
  --shadow: 0 4px 6px -1px rgb(0 0 0 / 0.1), 0 2px 4px -2px rgb(0 0 0 / 0.1);
  --shadow-lg: 0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1);
}.stApp { background: var(--bg); color: var(--ink); }
[data-testid="stSidebar"] { background: #f8fafc; border-right: 1px solid var(--line); }
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3,
[data-testid="stSidebar"] label, [data-testid="stSidebar"] p,
[data-testid="stSidebar"] div[data-testid="stMarkdownContainer"] p,
[data-testid="stSidebar"] .stSelectbox > div > div,
[data-testid="stSidebar"] .stTextInput > div > div {
  color: var(--ink) !important;
}
h1, h2, h3 { color: var(--ink); letter-spacing: -0.01em; }
.process-header {
  background: linear-gradient(135deg, #0f172a 0%, #2563eb 100%);
  color: white; border-radius: 16px; padding: 1.75rem 2rem; margin-bottom: 1.25rem;
  box-shadow: var(--shadow-lg);
}
.process-header h1 { margin: 0; font-size: 1.5rem; font-weight: 800; }
.process-header p { margin: 0.25rem 0 0; color: #f1f5f9; font-size: 1rem; opacity: 0.95; }
.section-title {
  font-size: 0.75rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.08em;
  color: var(--muted); margin: 0 0 0.75rem 0; display: flex; align-items: center; gap: 0.5rem;
}
.ribbon { display: flex; gap: 0.5rem; margin-bottom: 1rem; overflow-x: auto; padding-bottom: 0.4rem; }
.ribbon-step { flex: 0 0 auto; display: flex; flex-direction: column; align-items: center; min-width: 120px; }
.ribbon-badge {
  width: 30px; height: 30px; border-radius: 50%; display: flex; align-items: center;
  justify-content: center; font-weight: 800; font-size: 0.75rem; margin-bottom: 0.3rem;
  box-shadow: var(--shadow-sm);
}
.ribbon-badge.pending { background: #f1f5f9; color: var(--muted); border: 1px dashed var(--line); }
.ribbon-badge.active { background: var(--warn); color: white; border: 1px solid #f59e0b; animation: pulse 2s infinite; box-shadow: var(--shadow); }
.ribbon-badge.done { background: var(--ok); color: white; border: 1px solid var(--ok); box-shadow: var(--shadow-sm); }
.ribbon-label { font-size: 0.68rem; font-weight: 700; text-align: center; color: var(--muted); line-height: 1.1; }
.ribbon-label.done { color: var(--ok); }
.ribbon-connector { flex: 1 1 auto; align-self: center; height: 2px; background: var(--line); margin: 0 6px; }
.ribbon-connector.done { background: var(--ok); }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.5} }
.card {
  background: var(--card); border: 1px solid var(--line); border-radius: 12px;
  padding: 1.1rem 1.3rem; margin-bottom: 0.9rem; box-shadow: var(--shadow-sm);
}
.card.elevated { box-shadow: var(--shadow); }
.log-box {
  background: #0b0f19; color: #cbd5e1; border-radius: 10px; padding: 0.9rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.72rem;
  max-height: 330px; overflow-y: auto; border: 1px solid #1e293b; box-shadow: var(--shadow-sm);
}
.status-chip {
  display: inline-flex; align-items: center; gap: 0.3rem; padding: 0.1rem 0.5rem;
  border-radius: 999px; font-size: 0.68rem; font-weight: 700;
}
.chip-pending { background: #f1f5f9; color: var(--muted); border: 1px solid var(--line); }
.chip-active { background: var(--warn-bg); color: var(--warn); border: 1px solid #f59e0b; }
.chip-done { background: var(--ok-bg); color: var(--ok); border: 1px solid var(--ok); }
.gallery-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 0.7rem; }
.gallery-card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 0.6rem; text-align: center; box-shadow: var(--shadow-sm); }
.download-row { display: flex; gap: 0.7rem; margin-top: 1rem; flex-wrap: wrap; }
.small { color: var(--muted); font-size: 0.8rem; }
div.stButton > button[kind="primary"] {
  background-color: var(--accent) !important; color: white !important; border: none !important;
  padding: 0.8rem 1.6rem !important; border-radius: 10px !important; font-weight: 700 !important;
  font-size: 0.9rem !important; width: 100%; box-shadow: var(--shadow-sm) !important;
}
div.stButton > button[kind="primary"]:hover { background-color: #1d4ed8 !important; box-shadow: var(--shadow) !important; }
.stTextArea > div > div > textarea { background: white !important; color: var(--ink) !important; border: 1px solid var(--line) !important; border-radius: 10px !important; }
.stTextInput > div > div > input { background: white !important; color: var(--ink) !important; border: 1px solid var(--line) !important; border-radius: 10px !important; }
.stSelectbox > div > div { background: white !important; border: 1px solid var(--line) !important; border-radius: 10px !important; }
.stRadio > div { background: transparent !important; }
.stMarkdown, .stCaption, p, li { color: var(--ink) !important; }
.block-container { padding-top: 0.75rem; max-width: 1080px; }
</style>
""",
    unsafe_allow_html=True,
)

# ============================================================================
# Session management (ChatGPT-style: new / open / resume existing runs)
# ============================================================================
SESSIONS_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "demo_logs")


def _list_sessions():
    """Scan demo_logs for session directories, newest first, with metadata.
    Session ID = directory name (e.g. "run_atp_fr"). Used to resume a run.
    """
    if not os.path.isdir(SESSIONS_ROOT):
        return []
    sessions = []
    for name in os.listdir(SESSIONS_ROOT):
        sess_dir = os.path.join(SESSIONS_ROOT, name)
        if not os.path.isdir(sess_dir):
            continue
        ckpt_path = os.path.join(sess_dir, "checkpoint.json")
        pdf_path = os.path.join(sess_dir, "final_paper.pdf")
        ckpt = {}
        if os.path.exists(ckpt_path):
            try:
                with open(ckpt_path, "r", encoding="utf-8") as f:
                    ckpt = json.load(f)
            except (json.JSONDecodeError, OSError):
                ckpt = {}
        # New format: steps dict. Old format: completed_steps list (backward compat).
        steps = ckpt.get("steps", {})
        done = [k for k, v in steps.items() if v.get("ok")] if steps else ckpt.get("completed_steps", [])
        sid = ckpt.get("sid", name)
        idea_path = os.path.join(sess_dir, "raw_materials", "idea_sparse.md")
        log_path = os.path.join(sess_dir, "raw_materials", "experimental_log.md")
        idea = log = ""
        if os.path.exists(idea_path):
            try:
                with open(idea_path, "r", encoding="utf-8") as f:
                    idea = f.read()
            except OSError:
                pass
        if os.path.exists(log_path):
            try:
                with open(log_path, "r", encoding="utf-8") as f:
                    log = f.read()
            except OSError:
                pass
        try:
            mtime = os.path.getmtime(sess_dir)
        except OSError:
            mtime = 0
        sessions.append({
            "name": name,
            "sid": sid,
            "path": sess_dir,
            "mtime": mtime,
            "done": done,
            "has_pdf": os.path.exists(pdf_path),
            "idea": idea,
            "log": log,
        })
    sessions.sort(key=lambda s: s["mtime"], reverse=True)
    return sessions


def _init_state():
    defaults = {
        "locked": False, "running": False, "thread_started": False,
        "hide_inputs": False, "run_directory": None,
        "current_step": 0,
        "steps": ["Outline Generation", "Literature Review", "Section Writing", "Plagiarism Check", "Fact Check", "Content Refinement"],
        "logs": {s: "" for s in ["Outline Generation", "Literature Review", "Figure Generation", "Section Writing", "Plagiarism Check", "Fact Check", "Content Refinement"]},
        "figures": [], "generated_figures": [], "error_message": "",
        "saved_topic": "", "saved_idea": "", "saved_log": "",
        "email_confirmed": False, "plotting": True,
        "theme": "dark",
        "model": "nvidia/nemotron-3-ultra-550b-a55b", "template": "cvpr2025", "email": "",
        "sessions": [], "selected_session": None, "session_mode": "new",
        "plagiarism_threshold": 0.25,
        "fact_check_threshold": 0.5,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


_init_state()

# ============================================================================
# Sidebar config
# ============================================================================
st.sidebar.title("⚙️ Configuration")
st.sidebar.caption("NVIDIA API key loaded from `.env` (NVIDIA_API_KEY).")
if os.environ.get("NVIDIA_API_KEY"):
    st.sidebar.success("✅ NVIDIA API key set")
else:
    st.sidebar.error("❌ NVIDIA_API_KEY not set — add it to `.env`")

st.sidebar.divider()
# ---- Sessions (ChatGPT-style) ----
st.sidebar.markdown('<div class="section-title">📚 Sessions</div>', unsafe_allow_html=True)
if st.sidebar.button("+ New Session", disabled=st.session_state.locked, use_container_width=True, key="btn_new_session"):
    for k in ("run_directory", "current_step", "running", "thread_started", "hide_inputs", "error_message"):
        st.session_state[k] = False if k in ("running", "thread_started", "hide_inputs") else None if k == "run_directory" else 0
    st.session_state["selected_session"] = None
    st.session_state["session_mode"] = "new"
    st.session_state["sessions"] = _list_sessions()
    st.rerun()

sessions = _list_sessions()
st.session_state["sessions"] = sessions
if sessions:
    session_labels = []
    for s in sessions:
        label = s["sid"]
        if s["sid"] != s["name"]:
            label = f"{s['sid']} ({s['name']})"
        label += " ✅" if s["has_pdf"] else ""
        session_labels.append(label)
    default_idx = 0
    if st.session_state["selected_session"] in [s["sid"] for s in sessions]:
        default_idx = [s["sid"] for s in sessions].index(st.session_state["selected_session"])
    chosen = st.sidebar.selectbox(
        "Open existing session (session ID)", session_labels, index=default_idx,
        disabled=st.session_state.locked, key="session_select",
    )
    chosen_sid = sessions[session_labels.index(chosen)]["sid"]
    st.session_state["selected_session"] = chosen_sid
    sel = next(s for s in sessions if s["sid"] == chosen_sid)
    st.sidebar.caption(f"Session: {sel['sid']}  ·  Steps done: {', '.join(sel['done']) if sel['done'] else 'none'}")
    if st.sidebar.button("Open Session", disabled=st.session_state.locked, use_container_width=True, key="btn_open_session"):
        st.session_state["run_directory"] = sel["path"]
        st.session_state["saved_idea"] = sel["idea"]
        st.session_state["saved_log"] = sel["log"]
        st.session_state["session_mode"] = "existing"
        st.session_state["hide_inputs"] = False
        st.session_state["running"] = False
        st.session_state["thread_started"] = False
        st.rerun()
else:
    st.sidebar.caption("No past sessions found.")
st.sidebar.markdown('<div class="section-title">Model & Output</div>', unsafe_allow_html=True)
models = ["nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-lightning-30b-a3b", "gemini-3.1-pro-preview", "gemini-3-flash-preview"]
st.session_state["model"] = st.sidebar.selectbox(
    "LLM Model", models,
    index=models.index(st.session_state["model"]) if st.session_state["model"] in models else 0,
    disabled=st.session_state.locked,
)
st.session_state["template"] = st.sidebar.selectbox(
    "LaTeX Template", ["cvpr2025", "iclr2025", "ieeetransactions2025"],
    index=["cvpr2025", "iclr2025", "ieeetransactions2025"].index(st.session_state["template"]),
    disabled=st.session_state.locked,
)
st.session_state["plotting"] = st.sidebar.selectbox(
    "Generate Figures", ["Yes", "No"],
    index=0 if st.session_state["plotting"] else 1,
    disabled=st.session_state.locked,
)
st.session_state["plagiarism_threshold"] = st.sidebar.number_input(
    "Plagiarism threshold", min_value=0.05, max_value=0.6,
    value=float(st.session_state["plagiarism_threshold"]),
    step=0.05, disabled=st.session_state.locked,
    help="Similarity threshold above which a paragraph is flagged.",
)
st.session_state["fact_check_threshold"] = st.sidebar.number_input(
    "Fact-check threshold", min_value=0.05, max_value=0.95,
    value=float(st.session_state["fact_check_threshold"]),
    step=0.05, disabled=st.session_state.locked,
    help="Confidence threshold below which a claim/citation is flagged.",
)

st.sidebar.divider()
st.sidebar.markdown('<div class="section-title">Example data</div>', unsafe_allow_html=True)
if st.sidebar.button("Load CVPR Example (TSAM)", disabled=st.session_state.locked, type="secondary"):
    ex_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "examples")
    ex_path = os.path.join(ex_dir, "cvpr_example.json")
    try:
        with open(ex_path, "r", encoding="utf-8") as f:
            ex = json.load(f)
        st.session_state["saved_topic"] = "Referring Audio-Visual Segmentation (TSAM)"
        st.session_state["saved_idea"] = ex.get("idea", "")
        st.session_state["saved_log"] = ex.get("log", "")
        st.sidebar.success("Example loaded — check the Inputs tab.")
        time.sleep(1); st.rerun()
    except Exception as e:
        st.sidebar.error(f"Failed to load example: {e}")

st.sidebar.divider()
st.sidebar.markdown('<div class="section-title">Email notification (optional)</div>', unsafe_allow_html=True)
st.session_state["email"] = st.sidebar.text_input(
    "Email", value=st.session_state["email"],
    disabled=st.session_state.locked, key="sidebar_email",
)

# ============================================================================
# Header
# ============================================================================
st.markdown(
    """
<div class="process-header">
  <h1>🎻 Paper Orchestra</h1>
  <p>Multi-agent AI research paper writing · NVIDIA nemotron models · LaTeX output · Code-generated figures</p>
</div>
""",
    unsafe_allow_html=True,
)

# ============================================================================
# Phase 1: inputs
# ============================================================================
if not st.session_state.hide_inputs:
    if st.session_state.error_message:
        st.error(st.session_state.error_message)
        st.session_state.error_message = ""

    st.markdown('<div class="section-title">📝 Input Materials</div>', unsafe_allow_html=True)

    # Paper topic — full width
    st.markdown('<div class="card">', unsafe_allow_html=True)
    st.markdown("**🎯 Paper Topic**")
    st.session_state["saved_topic"] = st.text_input(
        "Paper topic", value=st.session_state["saved_topic"],
        placeholder="e.g. Temporal Segment Anything Model for Referring Audio-Visual Segmentation",
        disabled=st.session_state.locked, key="topic_text",
    )
    st.markdown('</div>', unsafe_allow_html=True)

    # Research idea + experimental log — equal-height text areas in two columns
    c1, c2 = st.columns(2)
    with c1:
        st.markdown('<div class="card">', unsafe_allow_html=True)
        st.markdown("**💡 Research Idea**")
        idea_mode = st.segmented_control("Input as", ["Text", "Upload File"], key="idea_mode")
        if idea_mode in (None, "Text"):
            st.session_state["saved_idea"] = st.text_area(
                "Idea (markdown)", value=st.session_state["saved_idea"],
                placeholder="Describe your research idea, problem statement, and approach...",
                height=260, disabled=st.session_state.locked, key="idea_text",
            )
        else:
            up = st.file_uploader("Upload idea (.md/.txt)", type=["md", "txt"],
                                  disabled=st.session_state.locked, key="idea_file")
            if up:
                st.session_state["saved_idea"] = up.read().decode("utf-8")
        st.markdown('</div>', unsafe_allow_html=True)
    with c2:
        st.markdown('<div class="card">', unsafe_allow_html=True)
        st.markdown("**📊 Experimental Log**")
        log_mode = st.segmented_control("Input as", ["Text", "Upload File"], key="log_mode")
        if log_mode in (None, "Text"):
            st.session_state["saved_log"] = st.text_area(
                "Log (markdown)", value=st.session_state["saved_log"],
                placeholder="Describe your experiments, datasets, metrics, and results...",
                height=260, disabled=st.session_state.locked, key="log_text",
            )
        else:
            up = st.file_uploader("Upload log (.md/.txt)", type=["md", "txt"],
                                  disabled=st.session_state.locked, key="log_file")
            if up:
                st.session_state["saved_log"] = up.read().decode("utf-8")
        st.markdown('</div>', unsafe_allow_html=True)

    # Figures (optional)
    st.markdown('<div class="card elevated">', unsafe_allow_html=True)
    st.markdown("**🖼️ Figures (optional — used as starting visuals)**")
    fc1, fc2 = st.columns([1, 2])
    with fc1:
        fig_file = st.file_uploader("Add figure", type=["png", "jpg", "jpeg", "pdf"],
                                    disabled=st.session_state.locked, key="fig_file")
    with fc2:
        fig_cap = st.text_input("Caption", disabled=st.session_state.locked, key="fig_cap")
        if st.button("Add Figure", disabled=st.session_state.locked or not fig_file or not fig_cap):
            st.session_state.figures.append({"file": fig_file, "name": fig_file.name, "caption": fig_cap})
            st.rerun()
    if st.session_state.figures:
        st.markdown("**Added figures:**")
        for i, fg in enumerate(st.session_state.figures):
            cc1, cc2 = st.columns([5, 1])
            with cc1:
                st.caption(f"• {fg['name']} — {fg['caption']}")
            with cc2:
                if st.button("✕", key=f"del_fig_{i}", disabled=st.session_state.locked):
                    st.session_state.figures.pop(i); st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)

    st.divider()
    # Start / Resume — one prominent primary button
    if st.session_state["session_mode"] == "existing" and st.session_state.get("run_directory"):
        # Resume an existing session — backend checkpoint logic skips done steps.
        col_btn, _ = st.columns([1, 5])
        with col_btn:
            if st.button("▶️ Resume from Checkpoint", type="primary",
                         disabled=st.session_state.locked or st.session_state.running):
                st.session_state.locked = True
                st.session_state.running = True
                st.session_state.hide_inputs = True
                st.rerun()
        st.caption("Resuming skips already-completed steps (fewer NVIDIA API calls).")
    else:
        # New session — disabled until topic + idea are filled
        missing = []
        if not st.session_state["saved_idea"]:
            missing.append("Research Idea")
        if not st.session_state["saved_log"]:
            missing.append("Experimental Log")
        if missing:
            st.caption(f"⚠️ Provide: {', '.join(missing)} to start writing.")
        col_btn, _ = st.columns([1, 5])
        with col_btn:
            if st.button("🚀 Start Writing Paper", type="primary",
                         disabled=st.session_state.locked or st.session_state.running or bool(missing)):
                st.session_state.locked = True
                st.session_state.running = True
                st.session_state.hide_inputs = True
                st.session_state.run_directory = None  # force fresh run_dir in _run_pipeline
                st.rerun()

# ============================================================================
# Phase 2: process view
# ============================================================================
else:
    if st.session_state.running:
        st.info("🚀 Paper generation in progress — this may take several minutes. Keep this tab open.", icon="⏳")

    st.markdown('<div class="section-title">📋 Process Status</div>', unsafe_allow_html=True)
    step_names = st.session_state["steps"]
    ribbon_cols = st.columns(len(step_names) * 2 - 1)
    for i, name in enumerate(step_names):
        idx = i * 2
        with ribbon_cols[idx]:
            if i < st.session_state.current_step:
                chip = '<span class="status-chip chip-done">✓ Done</span>'
            elif i == st.session_state.current_step and st.session_state.running:
                chip = '<span class="status-chip chip-active">⏳ Active</span>'
            else:
                chip = '<span class="status-chip chip-pending">○ Pending</span>'
            st.markdown(
                f'<div class="ribbon-step">'
                f'<div class="ribbon-badge {"done" if i<st.session_state.current_step else ("active" if i==st.session_state.current_step and st.session_state.running else "pending")}">'
                f'{i+1 if i<st.session_state.current_step or (i==st.session_state.current_step and st.session_state.running) else ""}</div>'
                f'<div class="ribbon-label {"done" if i<st.session_state.current_step else ""}">{name}</div>'
                f'</div>', unsafe_allow_html=True
            )
        if i < len(step_names) - 1:
            with ribbon_cols[idx + 1]:
                st.markdown(
                    f'<div class="ribbon-connector {"done" if i<st.session_state.current_step else ""}"></div>',
                    unsafe_allow_html=True,
                )

    st.divider()

    tabs = st.tabs(["📊 Live Timeline", "📥 Inputs", "🖼️ Figures", "📝 Outline", "⚖️ Plagiarism", "✅ Fact Check", "📄 Results"])

    # ---- Timeline tab ----
    with tabs[0]:
        for i, name in enumerate(step_names):
            active = (i == st.session_state.current_step and st.session_state.running)
            done = i < st.session_state.current_step
            st.markdown(
                f'<div class="card {"elevated" if active else ""}">'
                f'<div style="display:flex;align-items:center;gap:0.75rem;margin-bottom:0.5rem;">'
                f'<div class="ribbon-badge {"done" if done else ("active" if active else "pending")}">'
                f'{"✓" if done else ("⏳" if active else "○")}</div>'
                f'<div class="step-title" style="font-size:1rem;{"color:var(--ok)" if done else ""}">{name}</div>'
                f'</div>', unsafe_allow_html=True
            )
            with st.expander(f"Live log — {name}", expanded=active or (done and not st.session_state.running and i == st.session_state.current_step)):
                log = st.session_state.logs.get(name, "")
                if log:
                    st.code(log, language="text")
                else:
                    st.caption("No output yet.")
            st.markdown("</div>", unsafe_allow_html=True)

    # ---- Inputs tab ----
    with tabs[1]:
        st.markdown('<div class="section-title">📥 Inputs</div>', unsafe_allow_html=True)
        st.markdown("**Paper Topic**")
        st.markdown(st.session_state.get("saved_topic") or "*none*")
        st.markdown("**Research Idea**")
        st.markdown(st.session_state.get("saved_idea") or "*none*")
        st.markdown("**Experimental Log**")
        st.markdown(st.session_state.get("saved_log") or "*none*")
        st.markdown("**Configuration**")
        st.json({
            "model": st.session_state["model"],
            "template": st.session_state["template"],
            "plotting": st.session_state["plotting"] == "Yes",
            "figures": len(st.session_state.figures),
            "email": st.session_state["email"] or "none",
        })

    # ---- Figures tab ----
    with tabs[2]:
        st.markdown('<div class="section-title">🖼️ Generated Figures</div>', unsafe_allow_html=True)
        run_dir = st.session_state.get("run_directory")
        if run_dir:
            res_path = os.path.join(run_dir, "plotting_results.json")
            if os.path.exists(res_path):
                try:
                    with open(res_path, "r", encoding="utf-8") as f:
                        st.session_state["generated_figures"] = json.load(f)
                except Exception:
                    pass
        if st.session_state.get("generated_figures"):
            for fg in st.session_state["generated_figures"]:
                img_path = os.path.join(run_dir, fg.get("image_path", "")) if run_dir else ""
                st.markdown(f"**{fg.get('title', 'Figure')}**")
                if img_path and os.path.exists(img_path):
                    st.image(img_path, caption=fg.get("caption", ""), use_container_width=True)
                else:
                    st.caption("Image not found.")
                st.divider()
        else:
            st.caption("Figures will appear here as they are generated.")

    # ---- Outline tab ----
    with tabs[3]:
        st.markdown('<div class="section-title">📝 Paper Outline</div>', unsafe_allow_html=True)
        run_dir = st.session_state.get("run_directory")
        if run_dir:
            op = os.path.join(run_dir, "outline.json")
            if os.path.exists(op):
                with open(op, "r", encoding="utf-8") as f:
                    st.json(json.load(f))
            else:
                st.caption("Outline not generated yet.")
        else:
            st.caption("No run directory yet.")

    # ---- Plagiarism tab ----
    with tabs[4]:
        st.markdown('<div class="section-title">⚖️ Plagiarism Report</div>', unsafe_allow_html=True)
        run_dir = st.session_state.get("run_directory")
        if not run_dir:
            st.caption("No run directory yet.")
        else:
            report_path = os.path.join(run_dir, "plagiarism_report.json")
            if not os.path.exists(report_path):
                st.caption("Plagiarism report not generated yet.")
            else:
                try:
                    with open(report_path, "r", encoding="utf-8") as f:
                        report = json.load(f)
                except Exception as e:
                    st.error(f"Failed to load report: {e}")
                    report = None
                if report:
                    # Before/After metrics
                    m1, m2, m3 = st.columns(3)
                    with m1:
                        st.metric("Similarity Before", f"{report['overall_similarity_before']:.3f}")
                    with m2:
                        st.metric("Similarity After", f"{report['overall_similarity_after']:.3f}")
                    with m3:
                        st.metric("Rounds Used", report["rounds_used"])
                    st.caption(f"Threshold: {report['threshold']}")

                    # Table of flagged paragraphs
                    st.markdown("**Paragraph Details**")
                    for para in report["paragraphs"]:
                        with st.expander(
                            f"{para['id']} — score: {para['score_after']:.3f} "
                            f"(before: {para['score_before']:.3f}) "
                            f"[{para['trigger']}] {'✏️ Rewritten' if para['rewritten'] else '➖ Kept'}",
                            expanded=False,
                        ):
                            c1, c2 = st.columns(2)
                            with c1:
                                st.markdown("**Before**")
                                st.write(para.get("text_before", "*not available*"))
                            with c2:
                                st.markdown("**After**")
                                st.write(para.get("text_after", "*not available*"))
                            st.markdown(
                                f"**Matched source:** {para.get('matched_source', '—')}  |  "
                                f"**Signal:** {para['trigger']}  |  "
                                f"**Verbatim:** {para.get('signals', {}).get('verbatim', 0):.3f}  "
                                f"**Near-copy:** {para.get('signals', {}).get('near_copy', 0):.3f}  "
                                f"**Semantic:** {para.get('signals', {}).get('semantic', 0):.3f}"
                            )

                    # Download buttons
                    st.divider()
                    d1, d2, d3 = st.columns(3)
                    with d1:
                        clean_tex_path = os.path.join(run_dir, "latex_writeup", "raw_draft_paper.tex")
                        if os.path.exists(clean_tex_path):
                            with open(clean_tex_path, "rb") as f:
                                st.download_button("📄 Download Clean .tex", f.read(),
                                                   "clean_paper.tex", "text/x-tex", key="dl_clean_tex")
                    with d2:
                        pdf_path = os.path.join(run_dir, "final_paper.pdf")
                        if os.path.exists(pdf_path):
                            with open(pdf_path, "rb") as f:
                                st.download_button("📄 Download Final PDF", f.read(),
                                                   "final_paper.pdf", "application/pdf", key="dl_pdf2")
                    with d3:
                        with open(report_path, "rb") as f:
                            st.download_button("📊 Download Report JSON", f.read(),
                                               "plagiarism_report.json", "application/json", key="dl_report")

                    if report.get("still_above_threshold"):
                        st.error(
                            f"{len(report['still_above_threshold'])} paragraph(s) still above threshold "
                            f"after {report['rounds_used']} rounds — not shipped silently."
                        )
                    else:
                        st.success("✅ All paragraphs below threshold.")
                else:
                    st.info("Plagiarism report not available yet.")

    # ---- Fact Check tab ----
    with tabs[5]:
        st.markdown('<div class="section-title">✅ Fact Check Report</div>', unsafe_allow_html=True)
        run_dir = st.session_state.get("run_directory")
        if not run_dir:
            st.caption("No run directory yet.")
        else:
            report_path = os.path.join(run_dir, "fact_check_report.json")
            if not os.path.exists(report_path):
                st.caption("Fact-check report not generated yet.")
            else:
                try:
                    with open(report_path, "r", encoding="utf-8") as f:
                        report = json.load(f)
                except Exception as e:
                    st.error(f"Failed to load report: {e}")
                    report = None
                if report:
                    # Before/After metrics
                    m1, m2, m3 = st.columns(3)
                    with m1:
                        st.metric("Fact Score Before", f"{report.get('overall_similarity_before', 0):.3f}")
                    with m2:
                        st.metric("Fact Score After", f"{report.get('overall_similarity_after', 0):.3f}")
                    with m3:
                        st.metric("Issues Found", report.get("total_issues", 0))
                    st.caption(f"Threshold: {report.get('threshold', 0.5)}")

                    # Issues table
                    st.markdown("**Flagged Issues**")
                    issues = report.get("issues", [])
                    if issues:
                        for issue in issues:
                            with st.expander(
                                f"{issue.get('id', 'unknown')} — {issue.get('type', 'unknown')} "
                                f"[{issue.get('severity', 'high')}]",
                                expanded=False,
                            ):
                                st.markdown(f"**Detail:** {issue.get('detail', '—')}")
                                if issue.get("suggested_fix") and issue.get("suggested_fix") != "NONE":
                                    st.markdown(f"**Suggested fix:** {issue.get('suggested_fix')}")
                                if issue.get("claim"):
                                    st.markdown(f"**Claim:** {issue.get('claim')}")
                    else:
                        st.success("✅ No fact-check issues found!")

                    # Download button
                    st.divider()
                    with open(report_path, "rb") as f:
                        st.download_button("📊 Download Fact-Check Report", f.read(),
                                           "fact_check_report.json", "application/json", key="dl_fact_check")
                else:
                    st.info("Fact-check report not available yet.")

    # ---- Results tab ----
    with tabs[6]:
        st.markdown('<div class="section-title">📄 Results</div>', unsafe_allow_html=True)
        run_dir = st.session_state.get("run_directory")
        if not run_dir:
            st.caption("No results yet.")
        else:
            pdf_path = os.path.join(run_dir, "final_paper.pdf")
            latex_dir = os.path.join(run_dir, "latex_writeup")
            if os.path.exists(pdf_path) or os.path.exists(latex_dir):
                st.success("✅ Paper generation complete!")
                dc1, dc2 = st.columns(2)
                if os.path.exists(pdf_path):
                    with dc1:
                        with open(pdf_path, "rb") as f:
                            st.download_button("📄 Download Final PDF", f.read(),
                                               "final_paper.pdf", "application/pdf", key="dl_pdf")
                if os.path.exists(latex_dir):
                    zbuf = io.BytesIO()
                    with zipfile.ZipFile(zbuf, "a", zipfile.ZIP_DEFLATED) as zf:
                        for root, _, files in os.walk(latex_dir):
                            for fn in files:
                                fp = os.path.join(root, fn)
                                zf.write(fp, os.path.relpath(fp, latex_dir))
                    with dc2:
                        st.download_button("📦 Download LaTeX Source", zbuf.getvalue(),
                                           "latex_source.zip", "application/zip", key="dl_latex")
            else:
                st.info("Results will appear here when the run finishes.")

    # ---- background execution ----
    def _run_pipeline():
        try:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            parent_dir = os.path.dirname(base_dir)

            # Resume mode: reuse existing run_directory; new mode: create fresh.
            run_directory = st.session_state.get("run_directory")
            is_resume = bool(run_directory and os.path.isdir(run_directory))
            if is_resume:
                run_dir = run_directory
            else:
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                run_dir = os.path.join(parent_dir, "demo_logs", f"run_{ts}")
                st.session_state.run_directory = run_dir

            raw_dir = os.path.join(run_dir, "raw_materials")
            fig_dir = os.path.join(raw_dir, "figures")

            if not is_resume:
                os.makedirs(raw_dir, exist_ok=True); os.makedirs(fig_dir, exist_ok=True)
                with open(os.path.join(raw_dir, "idea_sparse.md"), "w", encoding="utf-8") as f:
                    f.write(st.session_state["saved_idea"])
                with open(os.path.join(raw_dir, "experimental_log.md"), "w", encoding="utf-8") as f:
                    f.write(st.session_state["saved_log"])
                for fg in st.session_state.figures:
                    dst = os.path.join(fig_dir, fg["name"])
                    if isinstance(fg["file"], str):
                        shutil.copy(fg["file"], dst)
                    else:
                        with open(dst, "wb") as f:
                            f.write(fg["file"].getvalue())

            cmd = [
                sys.executable, "-u", os.path.join(base_dir, "paper_writing_cli.py"),
                "--raw_materials_dir", raw_dir,
                "--output_dir", run_dir,
                "--latex_template_dir", os.path.join(base_dir, "templates", st.session_state["template"]),
                "--writer_model_name", st.session_state["model"],
                "--reflection_model_name", st.session_state["model"],
                "--idea_filename", "idea_sparse.md",
                "--experimental_log_filename", "experimental_log.md",
            ]
            if st.session_state["plotting"] == "Yes":
                cmd += ["--use_plotting", "True",
                        "--plotting_model_name", st.session_state["model"],
                        "--image_model_name", "gemini-3-pro-image-preview"]
            cmd += ["--plagiarism_threshold",
                    str(st.session_state["plagiarism_threshold"])]
            cmd += ["--fact_check_threshold",
                    str(st.session_state["fact_check_threshold"])]

            steps_list = st.session_state["steps"]
            st.session_state.current_step = 0

            def set_death():
                libc = ctypes.CDLL(None)
                libc.prctl(1, signal.SIGKILL)

            preexec = set_death if (sys.platform != "win32") else None
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, cwd=base_dir,
                                 preexec_fn=preexec, env=env)

            current = steps_list[0]
            while True:
                line = p.stdout.readline()
                if not line and p.poll() is not None:
                    break
                if line:
                    line = line.rstrip("\n")
                    if "Starting Fast Hybrid Literature Agent" in line:
                        st.session_state.current_step = 1; current = steps_list[1]
                    elif "Agent SectionWritingAgent starting" in line:
                        st.session_state.current_step = 2; current = steps_list[2]
                    elif "Plagiarism check done:" in line:
                        st.session_state.current_step = 3; current = steps_list[3]
                    elif "Fact Check done:" in line:
                        st.session_state.current_step = 4; current = steps_list[4]
                    elif "=== Initial Baseline Review ==" in line:
                        st.session_state.current_step = 5; current = steps_list[5]
                    if "Processing figure:" in line or "[DEBUG] Starting run_plotting_agent" in line:
                        st.session_state.logs["Figure Generation"] += line + "\n"
                    else:
                        st.session_state.logs[current] += line + "\n"

            if p.poll() == 0:
                st.session_state.current_step = len(steps_list)
                if st.session_state["email"]:
                    att = []
                    fp = os.path.join(run_dir, "final_paper.pdf")
                    if os.path.exists(fp): att.append(fp)
                    send_notification_email(st.session_state["email"], "Generated Paper", attachments=att)
        except Exception as e:
            st.session_state.logs["Content Refinement"] += f"\n❌ Error: {e}"
        finally:
            st.session_state.running = False
            st.session_state.thread_started = False

    if st.session_state.running and not st.session_state.thread_started:
        st.session_state.thread_started = True
        t = threading.Thread(target=_run_pipeline, daemon=True)
        add_script_run_ctx(t)
        t.start()
        st.rerun()
    elif st.session_state.running:
        time.sleep(2)
        st.rerun()
