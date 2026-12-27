@echo off
cd /d "%~dp0"
where node >nul 2>&1 || (echo Install Node.js 22.13+ first & pause & exit /b 1)
if not exist node_modules\express\package.json call npm ci --no-audit --no-fund
if not exist node_modules\express\package.json goto end
call npm run build || goto end
echo Open http://127.0.0.1:3210/ once the server starts.
node server.mjs
:end
pause
