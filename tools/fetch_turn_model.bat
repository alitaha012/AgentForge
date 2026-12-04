@echo off
cd /d "%~dp0.."
.venv\Scripts\python.exe scripts\fetch_turn_model.py > turn_fetch_log.txt 2>&1
echo done >> turn_fetch_log.txt
