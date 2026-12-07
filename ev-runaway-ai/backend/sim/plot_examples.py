"""Plot one example run per fault class (T2, swell_pct, hiss_s vs time) -> PNGs for the report."""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from sim.simulator import generate_run  # noqa: E402


def main():
    C.PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    for fault in C.FAULT_CLASSES:
        df = generate_run(fault, rng)
        fig, ax = plt.subplots(4, 1, figsize=(9, 8), sharex=True)
        ax[0].plot(df.t_s, df.T2, color="#c0392b", label="T2 (heated cell)")
        ax[0].plot(df.t_s, df.T1, color="#7f8c8d", lw=0.8, label="T1")
        ax[0].plot(df.t_s, df.T3, color="#95a5a6", lw=0.8, label="T3")
        ax[0].axhline(C.FW_OLD_ALARM_C, ls="--", color="k", lw=0.8, label="old 55 °C alarm")
        ax[0].set_ylabel("Temp (°C)"); ax[0].legend(fontsize=8, loc="upper left")
        ax[1].plot(df.t_s, df.swell_pct, color="#8e44ad"); ax[1].set_ylabel("Swell (%)")
        ax[2].step(df.t_s, df.hiss_s, color="#2980b9", where="post"); ax[2].set_ylabel("Hiss (s)")
        ax[3].plot(df.t_s, df.total, color="#d35400"); ax[3].set_ylabel("FW score")
        ax[3].set_xlabel("Time (s)")
        if df.fault_start.iloc[0] >= 0:
            for a in ax:
                a.axvline(df.fault_start.iloc[0], color="r", alpha=0.4, lw=1)
        fig.suptitle(f"Synthetic run: {fault}")
        fig.tight_layout()
        p = C.PLOTS_DIR / f"example_{fault}.png"
        fig.savefig(p, dpi=120); plt.close(fig)
        print("saved", p)


if __name__ == "__main__":
    main()
