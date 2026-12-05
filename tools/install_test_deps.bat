@echo off
cd /d "%~dp0.."
where node > npm_install_log.txt 2>&1
node -v >> npm_install_log.txt 2>&1
npm install --no-audit --no-fund >> npm_install_log.txt 2>&1
echo exit %ERRORLEVEL% >> npm_install_log.txt
