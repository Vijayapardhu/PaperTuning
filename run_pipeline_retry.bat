@echo off
set OUTDIR=../demo_logs/run_retry_%date:~-4,4%%date:~-10,2%%date:~-7,2%_%time:~0,2%%time:~3,2%%time:~6,2%
mkdir "%OUTDIR%"
cd /d C:\Users\PARDHU\fun\paper\paper-orchestra
start /B python -u paper_writing_cli.py --raw_materials_dir ../demo_logs/run_20261213_161503/raw_materials --output_dir "%OUTDIR%" --latex_template_dir templates/cvpr2025 --use_plotting True --plotting_model_name nvidia/nemotron-3.5-lightning-30b-a3b --plotting_max_critic_rounds 1 > "%OUTDIR%\pipeline.log" 2>&1
echo OUTDIR=%OUTDIR%
