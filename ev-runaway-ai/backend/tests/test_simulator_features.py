import numpy as np
import pandas as pd
import pytest

import config as C
from ingest.serial_reader import parse_line
from ml.features import FEATURES, features_for_run, priority_labels
from sim.simulator import generate_run


@pytest.mark.parametrize("fault", C.FAULT_CLASSES)
def test_run_shape_and_labels(fault):
    run = generate_run(fault, np.random.default_rng(1))
    assert list(run.columns[:16]) == C.CSV_COLUMNS
    assert 120 <= len(run) <= 600
    assert set(run.status) <= {"NORMAL", "SUSPICIOUS", "CRITICAL"}
    assert run.swell_pct.between(0, 40).all()
    fs = run.fault_start.iloc[0]
    if fault == "normal":
        assert (run.fault_type == "normal").all()
    else:
        assert (run.loc[run.t_s < fs, "fault_type"] == "normal").all()
        assert (run.loc[run.t_s >= fs, "fault_type"] == fault).all()


def test_full_runaway_order_swell_vent_heat():
    run = generate_run("full_runaway", np.random.default_rng(3))
    t_swell = run.t_s[run.swell_pct > 10].iloc[0]
    t_vent = run.t_s[run.hiss_s >= 3].iloc[0]
    base = run.T2.iloc[:20].mean()
    t_heat = run.t_s[run.T2 > base + 3].iloc[0]
    assert t_swell < t_vent < t_heat


def test_pack_cut_is_latched():
    run = generate_run("full_runaway", np.random.default_rng(5))
    first_cut = run.index[run.packOn == 0]
    if len(first_cut):
        assert (run.loc[first_cut[0]:, "packOn"] == 0).all()


def test_features_rise_rate_and_no_nans():
    n = 60
    df = pd.DataFrame({"t_s": range(n), "T1": 25.0, "T2": 25 + np.arange(n) * 0.1, "T3": 25.0,
                       "V1": 3.7, "V2": 3.7, "V3": 3.7, "swell_pct": 0.0, "hiss_s": 0, "total": 0})
    f = features_for_run(df)
    assert list(f.columns) == FEATURES
    assert not f.isna().any().any()
    assert f.T2_rise_c_per_min.iloc[-1] == pytest.approx(6.0, abs=1e-6)   # 0.1 C/s = 6 C/min
    assert f.neigh_diff_max.iloc[-1] == pytest.approx(5.9, abs=1e-6)


def test_priority_rule():
    run = generate_run("full_runaway", np.random.default_rng(3))
    p = priority_labels(run)
    assert (p[run.fault_type == "normal"] == "low").all()
    assert (p == "critical").any()


def test_parse_line():
    assert parse_line("# booting") is None
    assert parse_line(",".join(C.CSV_COLUMNS)) is None
    row = parse_line("5,25.1,26.0,25.2,3.70,3.69,3.71,2.0,0,0,1,0,1,NORMAL,0,1")
    assert row["T2"] == 26.0 and row["status"] == "NORMAL" and row["packOn"] == 1
    assert parse_line("garbage,1,2") is None
