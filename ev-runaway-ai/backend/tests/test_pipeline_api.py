import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

import config as C
from api.pipeline import Pipeline
from ingest.serial_reader import SimSource

pytestmark = pytest.mark.skipif(not (C.MODELS_DIR / "rf_fault.joblib").exists(),
                                reason="train the classifier first")


def _pipeline(fake_rag, fake_llm, log):
    return Pipeline(reporter_fn=fake_llm, rag=fake_rag, knowledge_fn=lambda f, p: ["kb chunk"],
                    event_log=log, async_llm=False)


def _feed(p, src, seconds):
    for _ in range(seconds):
        p.process(src.next_row())


def test_llm_first_then_rag_cache(fake_rag, fake_llm, tmp_event_log):
    p = _pipeline(fake_rag, fake_llm, tmp_event_log)
    src = SimSource("normal", seed=1)
    _feed(p, src, 30)
    assert p.state == ("normal", "low")

    src.set_fault("swelling_venting"); _feed(p, src, 90)
    ev1 = tmp_event_log.list()
    assert ev1, "a fault event should have been raised"
    sources = {e["source"] for e in ev1}
    assert sources <= {"llm", "template", "rag_cache", "template_fallback"}   # fallback: Fix 1 post-check
    n_llm = fake_llm.calls

    # same fault again -> served from the case store, no new LLM call for already-seen signatures
    # 200 s gap: the 2-min feature memory must clear and the incident must close (30 s calm) first
    src.set_fault("normal"); _feed(p, src, 200)
    src.set_fault("swelling_venting"); _feed(p, src, 90)
    ev2 = tmp_event_log.list()
    assert any(e["source"] == "rag_cache" for e in ev2)
    assert fake_llm.calls <= n_llm + 1
    # never more than one LLM call per event
    assert fake_llm.calls <= sum(e["source"] in ("llm", "template_fallback") for e in ev2)


def test_api_endpoints(fake_rag, fake_llm, tmp_event_log):
    from api.main import create_app
    p = _pipeline(fake_rag, fake_llm, tmp_event_log)
    app = create_app(pipeline=p, source=SimSource("normal", speed=200, seed=2))
    with TestClient(app) as client:
        time.sleep(0.5)
        s = client.get("/api/status").json()
        assert s["source"].startswith("sim:") and s["latest_reading"] is not None
        h = client.get("/api/history?seconds=50").json()["readings"]
        assert 0 < len(h) <= 50
        assert client.post("/api/sim/start", json={"fault_type": "bogus"}).status_code == 400
        r = client.post("/api/sim/start", json={"fault_type": "full_runaway", "speed": 200}).json()
        assert r["source"] == "sim:full_runaway"
        events = []
        for _ in range(60):                       # wait up to ~30 s for the first event
            events = client.get("/api/events").json()["events"]
            if events:
                break
            time.sleep(0.5)
        assert events and events[0]["fault_type"] != "normal"
        assert "cases" in client.get("/api/cases").json()
        with client.websocket_connect("/ws/live") as ws:
            msg = ws.receive_json()
            assert msg["type"] in ("reading", "event")
        assert client.post("/api/sim/stop").json()["ok"]
