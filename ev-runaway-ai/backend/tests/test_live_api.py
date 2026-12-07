"""End-to-end through the API with a fake ESP32 on a mocked serial port."""
import time

import pytest
from fastapi.testclient import TestClient

import config as C
from api.pipeline import Pipeline
from ingest.serial_reader import SerialSource

pytestmark = pytest.mark.skipif(not (C.MODELS_DIR / "rf_fault.joblib").exists(),
                                reason="train the classifier first")


class SlowPort:
    def __init__(self):
        self.i = 0
        self.lines = [b"rst:0x1 (POWERON_RESET)\r\n", b'{"type":"info","msg":"DS18B20 sensors found: 3"}\r\n']

    def readline(self):
        time.sleep(0.005)
        if self.lines:
            return self.lines.pop(0)
        self.i += 1
        return (f'{{"type":"data","t_s":{self.i},"T":[25.0,{25 + self.i * 0.01:.2f},25.1],'
                f'"V":[3.70,3.69,3.71],"swell_pct":1.0,"hiss_s":0,"status":"NORMAL",'
                f'"pack_on":true,"fan_on":false}}\r\n').encode()

    def close(self):
        pass


def test_live_serial_to_websocket(fake_rag, fake_llm, tmp_event_log):
    from api.main import create_app
    p = Pipeline(reporter_fn=fake_llm, rag=fake_rag, knowledge_fn=lambda f, pr: ["kb"],
                 event_log=tmp_event_log, async_llm=False)
    src = SerialSource("COM5", opener=lambda port, baud: SlowPort())
    app = create_app(pipeline=p, source=src)
    with TestClient(app) as client:
        time.sleep(0.6)
        s = client.get("/api/status").json()
        assert s["connection"]["state"] == "live" and s["connection"]["port"] == "COM5"
        assert s["mapped"]["modules"]["M6"]["live"] and s["mapped"]["modules"]["M1"] == \
            {"module": "M1", "live": False, "cell": None}
        lines = client.get("/api/serial-log?limit=200").json()["lines"]
        assert lines[0]["line"].startswith("rst:0x1") and lines[1]["kind"] == "info"
        assert len(client.get("/api/serial-log?limit=5").json()["lines"]) == 5
        with client.websocket_connect("/ws/live") as ws:
            seen = set()
            for _ in range(200):
                m = ws.receive_json()
                seen.add(m["type"])
                if m["type"] == "reading":
                    assert m["connection"]["state"] == "live"
                    assert m["mapped"]["modules"]["M6"]["T"] == m["reading"]["T2"]
                    assert "classification" in m
                if {"reading", "serial"} <= seen:
                    break
            assert {"reading", "serial"} <= seen
        # monitoring only: no endpoint can write to the ESP32 / reconnect the pack
        paths = {r.path for r in app.routes}
        assert not any(w in p for p in paths for w in ("relay", "pack_on", "reconnect", "command"))
