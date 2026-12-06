@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
.venv\Scripts\python.exe -u scripts\hermes_probe.py > hermes_probe_log.txt 2>&1
echo done >> hermes_probe_log.txt
