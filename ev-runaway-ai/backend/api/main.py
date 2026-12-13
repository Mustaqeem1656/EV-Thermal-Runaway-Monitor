"""FastAPI backend: REST + WebSocket for the dashboard.

    python -m api.main --sim normal            # no hardware (live simulator)
    python -m api.main --live                  # real ESP32 on config.SERIAL_PORT (COM5)
    python -m api.main --port COM7             # real ESP32 on another port
    python -m api.main --replay data/synthetic/sample_full_runaway.csv
    options: --speed 5 (simulator/replay speed-up), --no-llm, --http-port 8000

MONITORING ONLY: there is no endpoint that sends anything to the ESP32 or turns the pack on.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from api.cells import map_reading  # noqa: E402
from api.pipeline import Pipeline  # noqa: E402
from ingest.serial_reader import ReplaySource, SerialLog, SerialSource, SimSource  # noqa: E402

log = logging.getLogger("api")


class Runner:
    """Feeds rows from the active source into the pipeline in a background thread."""

    def __init__(self, pipeline: Pipeline, source=None):
        self.pipeline = pipeline
        self.default_source = source
        self.source = None
        self._stop = threading.Event()
        self._thread = None
        self.error = None
        self.on_start = None

    def start(self, source):
        self.stop()
        self.source, self._stop = source, threading.Event()
        if self.on_start:
            self.on_start(source)
        self.pipeline.reset_window()
        self._thread = threading.Thread(target=self._loop, args=(source, self._stop), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)
        self.source = None

    def connection(self) -> dict:
        src = self.source
        if src is None:
            return {"state": "disconnected", "source": None, "port": None, "error": self.error}
        kind = getattr(src, "kind", "simulator")
        if kind == "serial":
            return {"state": "live" if src.connected else "disconnected", "source": src.name,
                    "port": src.port, "error": src.last_error}
        return {"state": kind, "source": src.name, "port": None, "error": self.error}

    def _loop(self, source, stop):
        self.error = None
        try:
            for row in source.rows(stop):
                self.pipeline.process(row)
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log.exception("source %s stopped", getattr(source, "name", source))


class SimRequest(BaseModel):
    fault_type: str = "normal"
    speed: float = 1.0


SETTINGS = {"source": None, "use_llm": True, "speed": 1.0}


def create_app(pipeline: Pipeline | None = None, source=None, warm_llm: bool = False) -> FastAPI:
    state: dict = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        p = pipeline or Pipeline(use_llm=SETTINGS["use_llm"])
        serial_log = SerialLog()
        runner = Runner(p, source if source is not None else SETTINGS["source"])
        loop = asyncio.get_running_loop()
        clients: set[asyncio.Queue] = set()

        def push(msg):
            for q in list(clients):
                loop.call_soon_threadsafe(_offer, q, msg)

        def broadcast(msg):
            if msg.get("type") == "reading":
                msg = {**msg, "mapped": map_reading(msg.get("reading")), "connection": runner.connection()}
            push(msg)
        p.listeners.append(broadcast)
        serial_log.listeners.append(lambda e: push({"type": "serial", "line": e}))

        def wire(src):                    # give serial sources the log and a "disconnected" push
            if getattr(src, "kind", None) == "serial" and not getattr(src, "_wired", False):
                src._wired = True
                src.serial_log = serial_log
                src.state_listeners.append(lambda ok: push({"type": "connection",
                                                            "connection": runner.connection()}))
        runner.on_start = wire
        state.update(pipeline=p, runner=runner, clients=clients, serial_log=serial_log)
        if warm_llm and p.use_llm:  # load + warm up (compile) the LLM in the background so the first report is fast
            from llm.reporter import get_reporter, pick_device
            logging.getLogger("reporter").info("LLM device: %s (%s)", *pick_device())
            threading.Thread(target=get_reporter().warmup, daemon=True).start()
        if runner.default_source is not None:
            runner.start(runner.default_source)
        yield
        runner.stop()

    app = FastAPI(title="EV Thermal Runaway Monitor - AI backend", version="1.0", lifespan=lifespan,
                  description="Monitoring, diagnosis and reporting only. Safety actions are done by the ESP32.")
    app.add_middleware(CORSMiddleware, allow_origins=C.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

    @app.get("/api/status")
    def status():
        p, r = state["pipeline"], state["runner"]
        latest = p.latest or {}
        reading = latest.get("reading")
        return {
            "source": getattr(r.source, "name", None), "source_error": r.error,
            "latest_reading": reading,
            "firmware_status": reading.get("status") if reading else None,
            "pack_on": reading.get("packOn") if reading else None,
            "fan_on": reading.get("fan_on") if reading else None,
            "fan_detected": reading.get("fan_detected") if reading else None,
            "connection": r.connection(),
            "mapped": map_reading(reading),
            "esp32_result": getattr(r.source, "last_result", None),
            "classification": latest.get("classification"),
            "current_state": {"fault_type": p.state[0], "priority": p.state[1]},
            "incident": p.incident_info(),
            "llm_enabled": p.use_llm,
        }

    @app.get("/api/history")
    def history(seconds: int = 300):
        h = list(state["pipeline"].history)
        return {"seconds": seconds, "readings": h[-seconds:] if seconds > 0 else []}

    @app.get("/api/serial-log")
    def serial_log_tail(limit: int = 200):
        return {"lines": state["serial_log"].tail(min(max(limit, 0), C.SERIAL_LOG_LINES))}

    @app.get("/api/events")
    def events(limit: int = 100):
        return {"events": state["pipeline"].events.list(limit)}

    @app.get("/api/cases")
    def cases():
        try:
            return {"cases": state["pipeline"].rag.list_cases()}
        except AttributeError:
            return {"cases": []}

    @app.post("/api/sim/start")
    def sim_start(req: SimRequest):
        if req.fault_type not in C.FAULT_CLASSES:
            raise HTTPException(400, f"fault_type must be one of {C.FAULT_CLASSES}")
        r = state["runner"]
        if isinstance(r.source, SimSource):        # change fault without losing the live window
            r.source.set_fault(req.fault_type); r.source.speed = req.speed
        else:
            r.start(SimSource(req.fault_type, speed=req.speed))
        return {"ok": True, "source": r.source.name}

    @app.post("/api/sim/stop")
    def sim_stop():
        r = state["runner"]
        if isinstance(r.source, SimSource):
            r.stop()
            if r.default_source is not None and not isinstance(r.default_source, SimSource):
                r.start(r.default_source)
        return {"ok": True, "source": getattr(r.source, "name", None)}

    @app.get("/api/faults")
    def faults():
        return {"fault_types": C.FAULT_CLASSES, "priorities": C.PRIORITY_LEVELS}

    @app.websocket("/ws/live")
    async def ws_live(ws: WebSocket):
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        state["clients"].add(q)
        m = state["pipeline"].latest           # first message: the latest reading (it carries the connection)
        if m:
            await ws.send_json({**m, "mapped": map_reading(m.get("reading")),
                                "connection": state["runner"].connection()})
        else:
            await ws.send_json({"type": "connection", "connection": state["runner"].connection()})
        try:
            while True:
                await ws.send_json(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            state["clients"].discard(q)

    return app


def _offer(q: asyncio.Queue, msg):
    """Queue a message for one client; a slow client drops its oldest message instead of crashing."""
    try:
        q.put_nowait(msg)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
        q.put_nowait(msg)


def main():
    import uvicorn
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help=f"real ESP32 on {C.SERIAL_PORT}")
    g.add_argument("--port", help=f"real ESP32 on this serial port (default {C.SERIAL_PORT})")
    g.add_argument("--replay", help="replay a recorded CSV")
    g.add_argument("--sim", choices=C.FAULT_CLASSES, help="live simulator")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--http-port", type=int, default=C.API_PORT)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    src = (SerialSource(a.port or C.SERIAL_PORT) if (a.port or a.live) else ReplaySource(a.replay, a.speed) if a.replay
           else SimSource(a.sim or "normal", speed=a.speed))
    SETTINGS.update(source=src, use_llm=not a.no_llm)
    uvicorn.run(create_app(warm_llm=not a.no_llm), host=C.API_HOST, port=a.http_port)


if __name__ == "__main__":
    main()
