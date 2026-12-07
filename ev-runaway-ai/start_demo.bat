@echo off
REM EV Thermal Runaway Monitor - DEMO mode (built-in simulator, no hardware needed).
setlocal
cd /d "%~dp0"
if not exist frontend\node_modules (
  echo Installing dashboard packages (first run only^)...
  pushd frontend & call npm install & popd
)
start "EV backend (simulator)" cmd /k "cd backend && ..\.venv\Scripts\python.exe -m api.main --sim normal"
start "EV dashboard" cmd /k "cd frontend && npm run dev -- --port 5173 --strictPort --host 127.0.0.1"
echo Waiting for the dashboard to start...
timeout /t 6 /nobreak >nul
start "" "http://127.0.0.1:5173/"
echo.
echo Backend:   http://127.0.0.1:8000/docs   (simulator: use the Normal / Warming / Hot / Critical pills)
echo Dashboard: http://127.0.0.1:5173/
echo Close the two windows that opened to stop everything.
