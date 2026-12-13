#!/usr/bin/env bash
# Paper Orchestra — run backend + frontend with one command
# Prerequisites: pip install -r requirements.txt  (and NVIDIA_API_KEY in .env)

cd "$(dirname "$0")"

echo "============================================"
echo " Paper Orchestra — starting web interface"
echo "============================================"
echo

# Check .env exists
if [ ! -f .env ]; then
    echo "[!] .env not found — creating placeholder."
    printf 'NVIDIA_API_KEY=your_nvidia_api_key_here\nNVIDIA_API_BASE=https://integrate.api.nvidia.com/v1\n' > .env
    echo "[!] Please edit .env and add your NVIDIA_API_KEY, then re-run."
    exit 1
fi

echo "[OK] .env found"
echo "[OK] Starting Streamlit frontend on http://localhost:8501"
echo "     (Backend paper-writing pipeline runs inside the app when you click Start.)"
echo

streamlit run frontend/app.py --server.port 8501 --server.headless true
