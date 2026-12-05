@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
.venv\Scripts\python.exe scripts\voice_regress.py --update > voice_regress_log.txt 2>&1
echo exit %ERRORLEVEL% >> voice_regress_log.txt
