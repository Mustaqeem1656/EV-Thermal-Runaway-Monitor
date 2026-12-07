import numpy as np
import pytest

import config as C
from sim.simulator import generate_run

models_exist = (C.MODELS_DIR / "rf_fault.joblib").exists()


@pytest.mark.skipif(not models_exist, reason="train the classifier first")
def test_classifier_smoke():
    from ml.classifier import predict
    run = generate_run("full_runaway", np.random.default_rng(3))
    late = run.iloc[-C.HISTORY_S:]
    out = predict(late)
    assert set(out) >= {"fault_type", "priority", "confidence", "top_features"}
    assert out["fault_type"] in C.FAULT_CLASSES and out["priority"] in C.PRIORITY_LEVELS
    assert out["fault_type"] != "normal"
    assert 0 <= out["confidence"] <= 1
    calm = generate_run("normal", np.random.default_rng(11)).iloc[:C.HISTORY_S]
    assert predict(calm)["priority"] in ("low", "medium")


def test_rag_hit_then_miss(monkeypatch):
    from rag import case_store as cs
    monkeypatch.setattr(C, "CASES_COLLECTION", "cases_pytest")
    cs.clear()
    f = {"T_max": 31, "swell_max_long": 25, "hiss_max_long": 5, "V_below_others": 0.0, "T_rise_max_c_per_min": 1}
    try:
        first = cs.lookup("swelling_venting", "high", f)
        assert first["hit"] is False
        cs.store("swelling_venting", "high", f, "REPORT X")
        second = cs.lookup("swelling_venting", "high", f)
        assert second["hit"] and second["match"] == "exact" and second["report"] == "REPORT X"
        assert second["hit_count"] == 1
        assert cs.lookup("swelling_venting", "high", f)["hit_count"] == 2
        # a different fault must never reuse this report
        assert cs.lookup("overheating", "high", f)["hit"] is False
    finally:
        cs.clear()
