"""Record a labelled run from the real rig into data/real/.

    python -m ingest.recorder --label swelling              # ESP32 on config.SERIAL_PORT (COM5)
    python -m ingest.recorder --label swelling --port COM7
    python -m ingest.recorder --label normal --port COM5 --seconds 300

Press ENTER at the moment you start the fault (e.g. begin bending the flex sensor or switch on
the heater). Rows before that are labelled 'normal', rows after it get --label.
The ESP32 sends JSON lines (old CSV lines also work). info/result/boot lines are printed, not saved.
If the USB cable is unplugged the recorder waits and reconnects every 2 s.
Press Ctrl+C to stop. The file is then usable by: python -m ml.train_classifier --eval-real
"""
from __future__ import annotations

import argparse
import csv
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from ingest.serial_reader import SerialLog, SerialSource, SimSource  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True, choices=C.FAULT_CLASSES)
    ap.add_argument("--port", default=C.SERIAL_PORT)
    ap.add_argument("--sim", action="store_true", help="test the recorder with the simulator")
    ap.add_argument("--seconds", type=int, default=0, help="stop automatically after N seconds")
    a = ap.parse_args()

    C.REAL_DIR.mkdir(parents=True, exist_ok=True)
    out = C.REAL_DIR / f"{a.label}_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    if a.sim:
        src = SimSource(a.label, speed=20)
    else:
        sl = SerialLog()
        sl.listeners.append(lambda e: print("  esp32:", e["line"]) if e["kind"] not in ("data", "csv") else None)
        src = SerialSource(a.port, serial_log=sl)
        src.state_listeners.append(lambda ok: print(f"  {a.port} {'connected' if ok else 'DISCONNECTED - retrying every 2 s'}"))
    stop, marked = threading.Event(), {"t": None if a.label != "normal" else -1}

    def wait_enter():
        input()
        marked["t"] = "now"

    if a.label != "normal":
        print(f"Recording '{a.label}'. Press ENTER when the fault starts, Ctrl+C to stop.")
        threading.Thread(target=wait_enter, daemon=True).start()
    else:
        print("Recording 'normal'. Ctrl+C to stop.")

    n = 0
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(C.CSV_COLUMNS + ["fault_type", "fault_start"])
        rows = []
        try:
            for row in src.rows(stop):
                if marked["t"] == "now":
                    marked["t"] = row["t_s"]; print(f"  fault start marked at t={row['t_s']} s")
                rows.append(row); n += 1
                if n % 10 == 0:
                    print(f"  t={row['t_s']}  T2={row['T2']:.1f}  swell={row['swell_pct']:.1f}  "
                          f"hiss={row['hiss_s']}  status={row['status']}")
                if a.seconds and n >= a.seconds:
                    break
        except KeyboardInterrupt:
            pass
        stop.set()
        fs = marked["t"] if isinstance(marked["t"], int) else -1
        for row in rows:
            label = a.label if (fs >= 0 and row["t_s"] >= fs) else "normal"
            w.writerow([row[c] for c in C.CSV_COLUMNS] + [label, fs])
    print(f"Saved {n} rows -> {out}  (fault_start={fs})")


if __name__ == "__main__":
    main()
