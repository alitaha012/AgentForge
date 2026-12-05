@echo off
set PYTHONIOENCODING=utf-8
cd /d "%~dp0.."
echo === rating > diag_log.txt
node tests\frontend_rating.mjs >> diag_log.txt 2>&1
echo === teammap >> diag_log.txt
node tests\frontend_teammap.mjs >> diag_log.txt 2>&1
echo === awareness >> diag_log.txt
.venv\Scripts\python.exe tests\awareness_context_test.py >> diag_log.txt 2>&1
echo === versioned >> diag_log.txt
.venv\Scripts\python.exe tests\versioned_assets_test.py >> diag_log.txt 2>&1
echo === done >> diag_log.txt
