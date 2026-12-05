@echo off
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
cd /d "%~dp0.."
.venv\Scripts\python.exe -u tests\full_test.py > full_test_log.txt 2>&1
echo exit %ERRORLEVEL% >> full_test_log.txt
