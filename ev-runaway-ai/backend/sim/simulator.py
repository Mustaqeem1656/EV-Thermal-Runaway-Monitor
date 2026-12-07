"""Synthetic ESP32-like data generator.

Each "run" is one recording session (120-600 s, one row per second) that looks
exactly like the ESP32 serial CSV, plus label columns:
    run_id, run_class, fault_start, fault_type (row label: 'normal' before fault start)

Usage:
    python -m sim.simulator            # generate full dataset (from backend/)
    python -m sim.simulator --n 70     # quick small dataset
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402


# ------------------------------------------------------------------ helpers
def _u(rng, lo_hi):
    return rng.uniform(*lo_hi)


def _first_order(t, t0, amp, rate_per_s, lag=0.0):
    """First-order rise starting at t0+lag with initial slope rate_per_s, settling at amp."""
    tau = amp / max(rate_per_s, 1e-6)
    dt = np.clip(t - t0 - lag, 0, None)
    return amp * (1 - np.exp(-dt / tau))


def _swell_profile(rng, t, t0):
    peak = _u(rng, C.SIM_SWELL_PEAK_PCT)
    ramp = rng.integers(*C.SIM_SWELL_RAMP_S, endpoint=True)
    s = np.clip((t - t0) / ramp, 0, 1) * peak
    if rng.random() < 0.3:  # deflates slowly after peak
        start = t0 + ramp + rng.integers(10, 60)
        s = s - np.clip((t - start) * peak / rng.integers(60, 200), 0, peak * 0.7)
        s = np.clip(s, 0, None)
    return s


def _hiss_bursts(n, starts_lengths):
    """hiss_s counts 1,2,3... during each burst and 0 otherwise."""
    h = np.zeros(n, dtype=int)
    for s, L in starts_lengths:
        s, e = int(s), int(min(s + L, n))
        if s < n:
            h[s:e] = np.arange(1, e - s + 1)
    return h


def _vent_profile(rng, n, t0):
    """One main burst (3-15 s), sometimes followed by 1-2 smaller bursts."""
    bursts = [(t0, rng.integers(*C.SIM_VENT_BURST_S, endpoint=True))]
    pos = t0 + bursts[0][1]
    for _ in range(rng.integers(0, 3)):
        pos += rng.integers(5, 30)
        bursts.append((pos, rng.integers(2, 8)))
        pos += bursts[-1][1]
    return bursts, pos  # pos = end of venting


def _false_hiss(rng, n, k_max=3):
    return [(rng.integers(0, n), 1) for _ in range(rng.integers(0, k_max + 1))]


# ------------------------------------------------------------------ firmware score
def _pts(x, thr, pts=(1, 2)):
    return np.where(x >= thr[1], pts[1], np.where(x >= thr[0], pts[0], 0))


def firmware_score(df: pd.DataFrame) -> pd.DataFrame:
    """Replicates the ESP32 points table on a run (rows = seconds)."""
    W = C.FW_WINDOW_S
    T = df[["T1", "T2", "T3"]].to_numpy()
    V = df[["V1", "V2", "V3"]].to_numpy()
    Tlag = np.vstack([np.repeat(T[:1], W, 0), T[:-W]]) if len(T) > W else np.repeat(T[:1], len(T), 0)
    Vlag = np.vstack([np.repeat(V[:1], W, 0), V[:-W]]) if len(V) > W else np.repeat(V[:1], len(V), 0)
    rise = (T - Tlag) * (60.0 / W)                     # °C/min
    vfall = Vlag - V
    neigh = np.stack([T[:, i] - np.delete(T, i, 1).mean(1) for i in range(3)], 1)

    S = (_pts(rise, C.FW_RISE_C_PER_MIN) + _pts(vfall, C.FW_VFALL_V)
         + _pts(neigh, C.FW_NEIGHBOUR_DIFF_C) + _pts(T, C.FW_ABS_TEMP_C, C.FW_ABS_TEMP_POINTS))
    S[:, 1] += _pts(df["swell_pct"].to_numpy(), C.FW_SWELL_PCT)   # flex sensor is on cell 2
    hiss_pts = _pts(df["hiss_s"].to_numpy(), C.FW_HISS_S)
    total = S.max(1) + hiss_pts

    status = np.where(total >= 4, "CRITICAL", np.where(total >= 2, "SUSPICIOUS", "NORMAL"))
    tmax = T.max(1)
    old_alarm = (tmax >= C.FW_OLD_ALARM_C).astype(int)
    cut = (total >= 4) | (tmax > C.FW_HARD_CUT_C)
    pack_on = (np.cumsum(cut) == 0).astype(int)          # latched: once cut, stays cut
    status = np.where(tmax > C.FW_HARD_CUT_C, "CRITICAL", status)

    out = df.copy()
    out[["S1", "S2", "S3"]] = S
    out["total"] = total
    out["status"] = status
    out["oldAlarm"] = old_alarm
    out["packOn"] = pack_on
    return out


# ------------------------------------------------------------------ one run
def generate_run(fault: str, rng: np.random.Generator, run_id: int = 0,
                 n: int | None = None, t0: int | None = None,
                 room: float | None = None) -> pd.DataFrame:
    """n / t0 can be forced (live simulator); otherwise random like the training data."""
    n = int(n or rng.integers(*C.SIM_RUN_LEN_S, endpoint=True))
    if fault == "normal":
        t0 = n
    elif t0 is None:
        t0 = int(rng.integers(int(n * 0.15), int(n * 0.5)))
    if fault == "full_runaway":          # leave room for swell -> vent -> heat to play out
        n = max(n, t0 + 300)
    t = np.arange(n, dtype=float)
    room = _u(rng, C.SIM_ROOM_TEMP_C) if room is None else room

    temps = np.stack([np.full(n, room + rng.normal(0, 0.3)) for _ in range(3)], 1)
    volts = np.stack([np.full(n, C.SIM_V_NOMINAL + rng.normal(0, 0.01)) for _ in range(3)], 1)
    swell = np.zeros(n)
    hiss = []

    # baseline slow room drift for everyone
    temps += (rng.uniform(-0.5, 1.0) / 600.0 * t)[:, None]

    def add_heating(start, rate_range=C.SIM_HEATER_RATE_C_PER_MIN):
        rate = _u(rng, rate_range) / 60.0
        amp = rng.uniform(25, 50)
        rise = _first_order(t, start, amp, rate)
        temps[:, 1] += rise
        for j in (0, 2):
            frac, lag = _u(rng, C.SIM_NEIGHBOUR_FRACTION), rng.uniform(10, 40)
            temps[:, j] += frac * _first_order(t, start, amp, rate, lag)
        # hot cell sags a little in voltage
        volts[:, 1] -= 0.002 * rise

    def add_vdrop(start):
        drop, dur = _u(rng, C.SIM_VDROP_V), rng.integers(*C.SIM_VDROP_DURATION_S, endpoint=True)
        volts[:, 1] -= drop * np.clip((t - start) / dur, 0, 1)

    if fault == "normal":
        hard = rng.random() < C.SIM_HARD_NORMAL_FRACTION
        if hard:
            temps += rng.uniform(0, 4)                                     # warm room
            temps[:, 1] += rng.uniform(0.5, 2.0) / 600.0 * t                # slow drift on cell 2
            for _ in range(rng.integers(0, 4)):                              # fan blips
                k = rng.integers(0, n); temps[k:k + 3] -= rng.uniform(0.2, 0.6)
            if rng.random() < 0.5:                                          # one-off spike
                k = rng.integers(0, n); temps[k, rng.integers(0, 3)] += rng.uniform(1, 4)
            if rng.random() < 0.3:
                k = rng.integers(0, n); volts[k, rng.integers(0, 3)] -= rng.uniform(0.03, 0.1)
            swell += rng.uniform(0, 4)                                      # resting bend offset
        hiss += _false_hiss(rng, n, 4 if hard else 2)

    elif fault == "swelling":
        swell += _swell_profile(rng, t, t0)
    elif fault == "venting":
        b, _ = _vent_profile(rng, n, t0); hiss += b
    elif fault == "overheating":
        add_heating(t0)
    elif fault == "voltage_drop":
        add_vdrop(t0)
    elif fault == "swelling_venting":
        swell += _swell_profile(rng, t, t0)
        b, _ = _vent_profile(rng, n, t0 + rng.integers(15, 60)); hiss += b
    elif fault == "full_runaway":
        swell += _swell_profile(rng, t, t0)
        vent_start = t0 + rng.integers(15, 60)
        b, vent_end = _vent_profile(rng, n, vent_start); hiss += b
        add_heating(vent_end + rng.integers(0, 15), (3.0, 6.0))
        if rng.random() < 0.5:
            add_vdrop(vent_end)
    else:
        raise ValueError(fault)

    if fault != "normal":
        hiss += _false_hiss(rng, n, 1)

    # sensor noise
    temps += rng.normal(0, C.SIM_NOISE["temp"], temps.shape)
    volts += rng.normal(0, C.SIM_NOISE["volt"], volts.shape)
    swell = np.clip(swell + rng.normal(0, C.SIM_NOISE["swell"], n), 0, C.SIM_SWELL_MAX_PCT)

    df = pd.DataFrame({
        "t_s": t.astype(int),
        "T1": temps[:, 0].round(2), "T2": temps[:, 1].round(2), "T3": temps[:, 2].round(2),
        "V1": volts[:, 0].round(3), "V2": volts[:, 1].round(3), "V3": volts[:, 2].round(3),
        "swell_pct": swell.round(1),
        "hiss_s": _hiss_bursts(n, hiss),
    })
    df = firmware_score(df)
    df["run_id"] = run_id
    df["run_class"] = fault
    df["fault_start"] = t0 if fault != "normal" else -1
    df["fault_type"] = np.where(df["t_s"] >= t0, fault, "normal")
    return df


# ------------------------------------------------------------------ extra "hard normal" runs (training only)
def generate_hard_normal_run(rng: np.random.Generator, run_id: int = 0) -> pd.DataFrame:
    """A normal run made deliberately tricky: warm room, slow drift, fan blips, short noises.
    Everything stays below what a real fault looks like (hiss bursts < 3 s, no sustained swelling)."""
    n = int(rng.integers(*C.SIM_RUN_LEN_S, endpoint=True))
    run = generate_run("normal", rng, run_id, n=n, room=_u(rng, (28.0, 38.0)))     # warm room
    t = np.arange(n, dtype=float)
    temps = run[["T1", "T2", "T3"]].to_numpy(dtype=float, copy=True)
    volts = run[["V1", "V2", "V3"]].to_numpy(dtype=float, copy=True)
    swell = run["swell_pct"].to_numpy(dtype=float, copy=True)
    hiss = []
    temps[:, rng.integers(0, 3)] += rng.uniform(0.1, 0.4) / 60.0 * np.clip(t - rng.integers(0, n // 2), 0, None)         * (rng.random() < 0.6)                                                       # slow drift on one cell
    temps += rng.uniform(0, 1.0) / 600.0 * t[:, None]                                # whole pack warming slowly
    for _ in range(rng.integers(1, 6)):                                              # fan blips
        k = rng.integers(0, n); temps[k:k + rng.integers(2, 6)] -= rng.uniform(0.3, 1.0)
    for _ in range(rng.integers(0, 3)):                                              # one-off sensor spikes
        k = rng.integers(0, n); temps[k, rng.integers(0, 3)] += rng.uniform(1, 5)
    for _ in range(rng.integers(0, 3)):                                              # brief voltage dips
        k = rng.integers(0, n); volts[k:k + rng.integers(1, 3), rng.integers(0, 3)] -= rng.uniform(0.03, 0.08)
    for _ in range(rng.integers(0, 3)):                                              # flex sensor knocked
        k = rng.integers(0, n); swell[k:k + rng.integers(1, 3)] += rng.uniform(3, 9)
    swell += rng.uniform(0, 5)                                                       # resting bend offset
    hiss += [(rng.integers(0, n), rng.integers(1, 3)) for _ in range(rng.integers(0, 6))]  # coughs, door bangs
    df = pd.DataFrame({"t_s": t.astype(int),
                       "T1": temps[:, 0].round(2), "T2": temps[:, 1].round(2), "T3": temps[:, 2].round(2),
                       "V1": volts[:, 0].round(3), "V2": volts[:, 1].round(3), "V3": volts[:, 2].round(3),
                       "swell_pct": np.clip(swell, 0, C.SIM_SWELL_MAX_PCT).round(1),
                       "hiss_s": np.maximum(run["hiss_s"].to_numpy(), _hiss_bursts(n, hiss))})
    df = firmware_score(df)
    df["run_id"], df["run_class"], df["fault_start"], df["fault_type"] = run_id, "normal", -1, "normal"
    return df


def generate_hard_normal_runs(n_runs: int, start_id: int, seed: int = C.SIM_SEED + 100) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.concat([generate_hard_normal_run(rng, start_id + i) for i in range(n_runs)], ignore_index=True)


# ------------------------------------------------------------------ dataset
def generate_dataset(n_runs=C.SIM_N_RUNS, seed=C.SIM_SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    classes = [C.FAULT_CLASSES[i % len(C.FAULT_CLASSES)] for i in range(n_runs)]
    rng.shuffle(classes)
    return pd.concat([generate_run(f, rng, i) for i, f in enumerate(classes)], ignore_index=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=C.SIM_N_RUNS)
    ap.add_argument("--seed", type=int, default=C.SIM_SEED)
    a = ap.parse_args()

    C.SYNTH_DIR.mkdir(parents=True, exist_ok=True)
    df = generate_dataset(a.n, a.seed)
    out = C.SYNTH_DIR / "runs.parquet"
    df.to_parquet(out, index=False)

    # one sample CSV per class formatted exactly like the ESP32 output
    rng = np.random.default_rng(a.seed + 1)
    sample = C.SYNTH_DIR / "sample_full_runaway.csv"
    run = generate_run("full_runaway", rng)
    with open(sample, "w", newline="") as f:
        f.write("# ESP32 thermal monitor booted (synthetic sample)\n")
        run[C.CSV_COLUMNS].to_csv(f, index=False)

    runs = df.groupby("run_id")["run_class"].first().value_counts()
    print(f"Saved {len(df):,} rows / {df.run_id.nunique()} runs -> {out}")
    print(f"Sample ESP32-format CSV -> {sample}")
    print("Runs per class:\n" + runs.to_string())
    print("Row labels:\n" + df["fault_type"].value_counts().to_string())


if __name__ == "__main__":
    main()
