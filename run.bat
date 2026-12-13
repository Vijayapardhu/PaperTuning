@echo off
REM Paper Orchestra — run backend + frontend with one command
REM Prerequisites: pip install -r requirements.txt  (and NVIDIA_API_KEY in .env)

cd /d "%~dp0"

echo ============================================
echo  Paper Orchestra — starting web interface
echo ============================================
echo.

REM Check .env exists
if not exist .env (
    echo [!] .env not found — creating from template with NVIDIA_API_KEY placeholder.
    echo NVIDIA_API_KEY=your_nvidia_api_key_here > .env
    echo NVIDIA_API_BASE=https://integrate.api.nvidia.com/v1 >> .env
    echo [!] Please edit .env and add your NVIDIA_API_KEY, then re-run.
    pause
    exit /b 1
)

echo [OK] .env found
echo [OK] Starting Streamlit frontend on http://localhost:8501
echo     (Backend paper-writing pipeline runs inside the app when you click Start.)
echo.
streamlit run frontend/app.py --server.port 8501 --server.headless true
