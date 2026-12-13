#!/usr/bin/env bash
# EV Thermal Runaway Monitor - DEMO mode on macOS (built-in simulator, no hardware needed).
# Ctrl+C stops the backend and the dashboard.
set -e
cd "$(dirname "$0")"
[ -d frontend/node_modules ] || (echo "Installing dashboard packages (first run only)..." && cd frontend && npm install)
trap 'kill 0' EXIT
(cd backend && ../.venv/bin/python -m api.main --sim normal) &
(cd frontend && npm run dev -- --port 5173 --strictPort --host 127.0.0.1) &
sleep 6
open "http://127.0.0.1:5173/"
echo
echo "Backend:   http://127.0.0.1:8000/docs   (simulator: use the Normal / Warming / Hot / Critical pills)"
echo "Dashboard: http://127.0.0.1:5173/"
echo "Press Ctrl+C to stop everything."
wait
