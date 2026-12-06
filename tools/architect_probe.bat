@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
.venv\Scripts\python.exe -u scripts\architect_probe.py > architect_probe_log.txt 2>&1
echo finished >> architect_probe_log.txt
