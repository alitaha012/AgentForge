@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
.venv\Scripts\python.exe scripts\measure_budget.py > voice_budget_log.txt 2>&1
echo done > voice_budget_done.txt
