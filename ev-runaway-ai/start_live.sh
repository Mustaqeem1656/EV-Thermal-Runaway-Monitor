#!/usr/bin/env bash
# EV Thermal Runaway Monitor - LIVE mode on macOS (real ESP32 on USB serial).
# Close the Arduino IDE Serial Monitor first: only one program can open the port.
#   ./start_live.sh                         # first /dev/cu.usbserial* or /dev/cu.SLAB* port
#   ./start_live.sh /dev/cu.usbserial-0001  # a specific port
# Ctrl+C stops the backend and the dashboard.
set -e
cd "$(dirname "$0")"
PORT="${1:-$(ls /dev/cu.usbserial* /dev/cu.SLAB* 2>/dev/null | head -n 1)}"
if [ -z "$PORT" ]; then
  echo "No ESP32 found (/dev/cu.usbserial* or /dev/cu.SLAB*). Plug it in, or pass the port: ./start_live.sh /dev/cu.xxx"
  exit 1
fi
[ -d frontend/node_modules ] || (echo "Installing dashboard packages (first run only)..." && cd frontend && npm install)
trap 'kill 0' EXIT
(cd backend && ../.venv/bin/python -m api.main --port "$PORT") &
(cd frontend && npm run dev -- --port 5173 --strictPort --host 127.0.0.1) &
sleep 6
open "http://127.0.0.1:5173/"
echo
echo "Backend:   http://127.0.0.1:8000/docs   (reading ESP32 on $PORT)"
echo "Dashboard: http://127.0.0.1:5173/"
echo "Press Ctrl+C to stop everything."
wait
