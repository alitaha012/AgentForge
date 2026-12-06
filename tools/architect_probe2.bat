@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
echo === design reasoning MEDIUM === > architect_probe2_log.txt
set HERMES_DESIGN_REASONING=medium
.venv\Scripts\python.exe -u scripts\architect_probe.py >> architect_probe2_log.txt 2>&1
echo === design reasoning LOW === >> architect_probe2_log.txt
set HERMES_DESIGN_REASONING=low
.venv\Scripts\python.exe -u scripts\architect_probe.py >> architect_probe2_log.txt 2>&1
echo finished >> architect_probe2_log.txt
