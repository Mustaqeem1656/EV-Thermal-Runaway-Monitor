@echo off
REM EV Thermal Runaway Monitor - LIVE mode (real ESP32 on USB serial).
REM Close the Arduino IDE Serial Monitor first: only one program can open the COM port.
REM Different COM port?  start_live.bat COM7
setlocal
set PORT=%1
if "%PORT%"=="" set PORT=COM5
cd /d "%~dp0"
if not exist frontend\node_modules (
  echo Installing dashboard packages (first run only^)...
  pushd frontend & call npm install & popd
)
start "EV backend (ESP32 %PORT%)" cmd /k "cd backend && ..\.venv\Scripts\python.exe -m api.main --port %PORT%"
start "EV dashboard" cmd /k "cd frontend && npm run dev -- --port 5173 --strictPort --host 127.0.0.1"
echo Waiting for the dashboard to start...
timeout /t 6 /nobreak >nul
start "" "http://127.0.0.1:5173/"
echo.
echo Backend:   http://127.0.0.1:8000/docs   (reading ESP32 on %PORT%)
echo Dashboard: http://127.0.0.1:5173/
echo Close the two windows that opened to stop everything.
