"""Reading sources. Each yields one dict per second with the internal reading columns
(T1..T3, V1..V3, swell_pct, hiss_s, status, packOn, ... see config.CSV_COLUMNS).

    python -m ingest.serial_reader                         # real ESP32 on config.SERIAL_PORT (COM5)
    python -m ingest.serial_reader --port COM7
    python -m ingest.serial_reader --replay data/synthetic/sample_full_runaway.csv
    python -m ingest.serial_reader --sim swelling          # live simulator, no hardware

The ESP32 prints newline-delimited JSON, one object per line:
    {"type":"data","t_s":12,"T":[..3..],"V":[..3..],"swell_pct":0.0,"hiss_s":0,"status":"NORMAL",
     "pack_on":true,"fan_on":false,"fan_detected":null}
    {"type":"info","msg":"..."}       {"type":"result", ...}
plus boot noise ("ets Jul 29 2019", "rst:0x1", ...). Non-JSON lines are ignored for the pipeline
but every line is kept in the raw serial log. Old CSV lines are still accepted as a fallback.

The firmware no longer sends S1-S3 / total / oldAlarm; they are recomputed here from T, V, swell
and hiss with the same points table as the firmware (sim.simulator.firmware_score), so the
classifier features are unchanged. status / packOn always come from the ESP32 itself.

This module only READS. Nothing is ever written to the ESP32.
"""
from __future__ import annotations

import argparse
import itertools
import json
import logging
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

log = logging.getLogger("serial")
RX_SEQ = itertools.count(1)   # process-wide row id: unique across sources and reconnects
RX_BOOT = int(time.time() * 1000)  # backend run id: rx_seq restarts at 1 on every backend start
INT_COLS = {"t_s", "hiss_s", "S1", "S2", "S3", "total", "oldAlarm", "packOn"}


# ------------------------------------------------------------------ parsing
def parse_line(line: str) -> dict | None:
    """One CSV line -> dict, or None for info lines, headers and garbage (legacy firmware format)."""
    line = line.strip()
    if not line or line.startswith("#") or line.startswith("t_s"):
        return None
    parts = line.split(",")
    if len(parts) != len(C.CSV_COLUMNS):
        return None
    row = {}
    try:
        for k, v in zip(C.CSV_COLUMNS, parts):
            row[k] = v.strip() if k == "status" else (int(float(v)) if k in INT_COLS else float(v))
    except ValueError:
        return None
    return row


def json_data_to_row(obj: dict) -> dict | None:
    """Map one {"type":"data"} JSON object to the internal reading fields (no derived columns yet)."""
    try:
        T, V = [float(x) for x in obj["T"]], [float(x) for x in obj["V"]]
        if len(T) != 3 or len(V) != 3:
            return None
        status = str(obj.get("status", "NORMAL")).upper()
        return {"t_s": int(obj.get("t_s", 0)),
                "T1": T[0], "T2": T[1], "T3": T[2], "V1": V[0], "V2": V[1], "V3": V[2],
                "swell_pct": float(obj.get("swell_pct", 0.0)), "hiss_s": int(obj.get("hiss_s", 0)),
                "status": status if status in C.FW_STATUS else "NORMAL",
                "packOn": int(bool(obj.get("pack_on", True))), "fan_on": int(bool(obj.get("fan_on", False))),
                # mic check of the fan: true / false / null (not tested yet)
                "fan_detected": None if obj.get("fan_detected") is None else bool(obj["fan_detected"])}
    except (KeyError, TypeError, ValueError):
        return None


def classify_line(line: str) -> dict:
    """Any line from the ESP32 -> {"kind": data|info|result|csv|noise, ...}.

    data/csv carry "row"; info carries "msg"; result carries "result"."""
    s = line.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except ValueError:
            return {"kind": "noise"}               # broken / half line
        if not isinstance(obj, dict):
            return {"kind": "noise"}
        typ = obj.get("type")
        if typ == "data":
            row = json_data_to_row(obj)
            return {"kind": "data", "row": row} if row else {"kind": "noise"}
        if typ == "info":
            return {"kind": "info", "msg": str(obj.get("msg", ""))}
        if typ == "result":
            return {"kind": "result", "result": {k: v for k, v in obj.items() if k != "type"}}
        return {"kind": "noise"}
    row = parse_line(s)
    return {"kind": "csv", "row": row} if row else {"kind": "noise"}


class DerivedColumns:
    """Recomputes S1-S3, total and oldAlarm (firmware points table) from the last few rows."""

    def __init__(self):
        self.buf: deque = deque(maxlen=C.FW_WINDOW_S + 1)

    def add(self, row: dict) -> dict:
        import pandas as pd
        from sim.simulator import firmware_score
        self.buf.append({k: row[k] for k in ("T1", "T2", "T3", "V1", "V2", "V3", "swell_pct", "hiss_s")})
        last = firmware_score(pd.DataFrame(list(self.buf))).iloc[-1]
        out = dict(row)
        for k in ("S1", "S2", "S3", "total", "oldAlarm"):
            out.setdefault(k, int(last[k]))
        return out

    def reset(self):
        self.buf.clear()


# ------------------------------------------------------------------ raw serial log
class SerialLog:
    """Ring buffer of the last N raw lines (exactly as printed by the ESP32), with listeners."""

    def __init__(self, maxlen: int = C.SERIAL_LOG_LINES):
        self.lines: deque = deque(maxlen=maxlen)
        self.lock = threading.Lock()
        self.seq = 0
        self.listeners: list[Callable[[dict], None]] = []

    def add(self, text: str, kind: str = "noise", ts: float | None = None) -> dict:
        with self.lock:
            self.seq += 1
            entry = {"seq": self.seq, "ts": time.time() if ts is None else ts, "kind": kind, "line": text.rstrip("\r\n")}
            self.lines.append(entry)
        for fn in list(self.listeners):
            try:
                fn(entry)
            except Exception:
                log.exception("serial-log listener failed")
        return entry

    def tail(self, limit: int = 200) -> list[dict]:
        with self.lock:
            items = list(self.lines)
        return items[-limit:] if limit > 0 else []


# ------------------------------------------------------------------ sources
class SerialSource:
    """Real ESP32 over USB serial. Read-only. Reconnects every RECONNECT_S when the cable is pulled."""

    kind = "serial"

    def __init__(self, port: str = C.SERIAL_PORT, baud: int = C.SERIAL_BAUD,
                 serial_log: SerialLog | None = None, opener: Callable | None = None,
                 reconnect_s: float = C.SERIAL_RECONNECT_S):
        self.port, self.baud, self.reconnect_s = port, baud, reconnect_s
        self.name = f"serial:{port}"
        self.serial_log = serial_log
        self.connected = False
        self.last_error: str | None = None
        self.last_result: dict | None = None
        self.info: deque = deque(maxlen=50)
        self.state_listeners: list[Callable[[bool], None]] = []
        self._opener = opener
        self._derived = DerivedColumns()

    def _open(self):
        if self._opener:
            return self._opener(self.port, self.baud)
        import serial  # pyserial
        return serial.Serial(self.port, self.baud, timeout=1)

    def _set_connected(self, ok: bool):
        if ok != self.connected:
            self.connected = ok
            log.info("%s %s", self.port, "connected" if ok else f"disconnected ({self.last_error})")
            for fn in list(self.state_listeners):
                try:
                    fn(ok)
                except Exception:
                    log.exception("state listener failed")

    def handle_line(self, text: str, rx_ts: float | None = None) -> dict | None:
        """Log one raw line and return a reading row (or None).

        rx_ts is the backend receive time of the line (epoch s, stamped when it was read off the port);
        data rows carry it as "rx_ts" plus a unique, increasing "rx_seq" (one row per ESP32 data line)."""
        rx_ts = time.time() if rx_ts is None else rx_ts
        c = classify_line(text)
        if self.serial_log is not None and text.strip():
            self.serial_log.add(text, c["kind"], ts=rx_ts)
        if c["kind"] == "info":
            self.info.append(c["msg"])
        elif c["kind"] == "result":
            self.last_result = c["result"]
        elif c["kind"] in ("data", "csv"):
            return {**self._derived.add(c["row"]), "rx_ts": round(rx_ts, 3), "rx_seq": next(RX_SEQ), "rx_boot": RX_BOOT}
        return None

    def rows(self, stop: threading.Event) -> Iterator[dict]:
        """Lines are read and time-stamped on a separate thread, so a slow consumer (classifier, LLM)
        only builds a queue: every row keeps the time it was actually received."""
        q: queue.Queue = queue.Queue()
        t = threading.Thread(target=self._read_loop, args=(stop, q), daemon=True, name=f"serial-{self.port}")
        t.start()
        try:
            while not (stop.is_set() and q.empty()):
                try:
                    row = q.get(timeout=0.2)
                except queue.Empty:
                    if not t.is_alive():
                        break
                    continue
                yield row
        finally:
            t.join(timeout=3)                  # readline times out after 1 s, then the port is closed

    def _read_loop(self, stop: threading.Event, out: "queue.Queue[dict]"):
        while not stop.is_set():
            try:
                ser = self._open()
            except Exception as e:                       # port missing / busy (Arduino monitor open?)
                self.last_error = f"{type(e).__name__}: {e}"
                self._set_connected(False)
                stop.wait(self.reconnect_s)
                continue
            self.last_error = None
            self._set_connected(True)
            self._derived.reset()
            pending = b""
            try:
                while not stop.is_set():
                    chunk = ser.readline()
                    rx_ts = time.time()                 # receive time of this line, before any processing
                    if not chunk:
                        continue
                    pending += chunk
                    if not pending.endswith(b"\n"):     # half line (timeout mid-line): wait for the rest
                        if len(pending) > 4096:
                            pending = b""
                        continue
                    text, pending = pending.decode("utf-8", errors="replace"), b""
                    row = self.handle_line(text, rx_ts)
                    if row:
                        out.put(row)
            except Exception as e:                       # cable unplugged mid-read
                self.last_error = f"{type(e).__name__}: {e}"
                self._set_connected(False)
            finally:
                try:
                    ser.close()
                except Exception:
                    pass
            if not stop.is_set():
                stop.wait(self.reconnect_s)
        self._set_connected(False)


class ReplaySource:
    kind = "replay"

    def __init__(self, path: str | Path, speed: float = 1.0, loop: bool = False):
        self.path, self.speed, self.loop = Path(path), speed, loop
        self.name = f"replay:{self.path.name}"

    def rows(self, stop: threading.Event) -> Iterator[dict]:
        while not stop.is_set():
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    if stop.is_set():
                        return
                    c = classify_line(line)
                    row = c.get("row")
                    if row:
                        yield row
                        stop.wait(1.0 / self.speed)
            if not self.loop:
                return


class SimSource:
    """Live simulator: streams synthetic seconds of the chosen fault; fault can be changed on the fly."""

    kind = "simulator"

    def __init__(self, fault: str = "normal", speed: float = 1.0, seed: int | None = None,
                 fault_delay_s: int = 5):
        from sim.simulator import firmware_score, generate_run
        self._gen, self._fw = generate_run, firmware_score
        self._last = None
        self.rng = np.random.default_rng(seed)
        self.speed, self.fault_delay_s = speed, fault_delay_s
        self.room = float(self.rng.uniform(24, 28))
        self.t = 0
        self.set_fault(fault)

    @property
    def name(self):
        return f"sim:{self.fault}"

    def set_fault(self, fault: str):
        if fault not in C.FAULT_CLASSES:
            raise ValueError(f"unknown fault {fault!r}; choose from {C.FAULT_CLASSES}")
        self.fault = fault
        buf = self._gen(fault, self.rng, n=600, t0=self.fault_delay_s, room=self.room)
        if self._last is not None:
            # continuity: start from the last values and relax towards the new run
            # (a hot cell cools over ~2 min, a swollen cell deflates, voltage settles)
            t = np.arange(len(buf))
            for cols, tau in ((["T1", "T2", "T3"], 120.0), (["V1", "V2", "V3"], 20.0), (["swell_pct"], 20.0)):
                for c in cols:
                    buf[c] = (buf[c] + (self._last[c] - buf[c].iloc[0]) * np.exp(-t / tau)).round(3)
            buf["swell_pct"] = buf["swell_pct"].clip(0, C.SIM_SWELL_MAX_PCT)
            buf = self._fw(buf)
        self._buf = buf
        self._i = 0

    def next_row(self) -> dict:
        if self._i >= len(self._buf):        # keep going with a fresh run of the same fault
            self.set_fault(self.fault)
        r = self._buf.iloc[self._i]
        self._i += 1
        row = {k: (r[k].item() if hasattr(r[k], "item") else r[k]) for k in C.CSV_COLUMNS}
        row["t_s"] = self.t
        row["true_fault"] = str(r["fault_type"])
        row["fan_on"] = int(row["status"] != "NORMAL")    # the firmware runs the fan from SUSPICIOUS up
        row["fan_detected"] = True if row["fan_on"] else None   # simulated fan is always heard
        self._last = row
        self.t += 1
        return row

    def rows(self, stop: threading.Event) -> Iterator[dict]:
        while not stop.is_set():
            yield self.next_row()
            stop.wait(1.0 / self.speed)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--port", default=None); g.add_argument("--replay"); g.add_argument("--sim", choices=C.FAULT_CLASSES)
    ap.add_argument("--speed", type=float, default=1.0)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if a.replay:
        src = ReplaySource(a.replay, a.speed)
    elif a.sim:
        src = SimSource(a.sim, a.speed)
    else:
        sl = SerialLog()
        sl.listeners.append(lambda e: print("  raw:", e["line"]) if e["kind"] not in ("data", "csv") else None)
        src = SerialSource(a.port or C.SERIAL_PORT, serial_log=sl)
    stop = threading.Event()
    try:
        for row in src.rows(stop):
            print(row)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()
