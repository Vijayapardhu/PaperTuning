@echo off
set OUTDIR=demo_logs/run_atp_fr
cd /d C:\Users\PARDHU\fun\paper\paper-orchestra
start /B python -u paper_writing_cli.py --raw_materials_dir "%OUTDIR%\raw_materials" --output_dir "%OUTDIR%" --latex_template_dir templates/cvpr2025 --use_plotting True --plotting_model_name nvidia/nemotron-3-ultra-550b-a55b --plotting_max_critic_rounds 3 > "%OUTDIR%\pipeline.log" 2>&1
echo Started ATP-FR paper generation. Output dir: %OUTDIR%
