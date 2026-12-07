"""Time the LLM reporter on 10 realistic reports.

    python -m llm.benchmark            # 10 reports, prints average / worst case
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from ml.classifier import predict  # noqa: E402
from sim.simulator import generate_run  # noqa: E402

FAULTS = ["full_runaway", "swelling_venting", "venting", "overheating", "swelling"]


def snapshots(n: int):
    rng = np.random.default_rng(123)
    out = []
    for i in range(n):
        run = generate_run(FAULTS[i % len(FAULTS)], rng, n=400, t0=100)
        end = int(rng.integers(160, 400))
        win = run.iloc[max(0, end - C.HISTORY_S):end]
        out.append({"reading": win.iloc[-1][C.CSV_COLUMNS].to_dict(), "result": predict(win)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(name)s %(message)s")
    from llm.reporter import get_reporter
    from rag.build_kb import query_for, retrieve
    t0 = time.time()
    r = get_reporter().warmup()
    print(f"load + warm-up {time.time() - t0:.1f}s  compiled={r.cache is not None}  device={r.device} dtype={r.dtype} merged={r.merged_from}")
    times, toks = [], []
    for s in snapshots(a.n):
        kb = retrieve(query_for(s["result"]["fault_type"], s["result"]["priority"]))
        t = time.perf_counter()
        r.generate_report(s, kb)
        times.append(time.perf_counter() - t); toks.append(r.last_tokens)
        print(f"  {s['result']['fault_type']:<17} {times[-1]:.2f}s  {toks[-1]} tokens")
    print(f"\nreports={len(times)}  avg={np.mean(times):.2f}s  worst={np.max(times):.2f}s  "
          f"avg tokens={np.mean(toks):.0f}  speed={sum(toks) / sum(times):.1f} tokens/s")


if __name__ == "__main__":
    main()
