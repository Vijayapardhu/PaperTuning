@echo off
set OUTDIR=demo_logs/run_atp_fr
cd /d C:\Users\PARDHU\fun\paper\paper-orchestra
start /B python -u paper_writing_cli.py --raw_materials_dir "%OUTDIR%\raw_materials" --output_dir "%OUTDIR%" --latex_template_dir templates/cvpr2025 --use_plotting True --writer_model_name deepseek-v4.1-flash:free --reflection_model_name deepseek-v4.1-flash:free --plotting_model_name deepseek-v4.1-flash:free --plotting_max_critic_rounds 3 --image_model_name gemini-3-pro-image-preview > "%OUTDIR%\pipeline_deepseek.log" 2>&1
echo Started ATP-FR paper generation on deepseek-v4.1-flash:free (tokenharbour). Output dir: %OUTDIR%
