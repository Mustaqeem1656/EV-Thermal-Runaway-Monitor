"""Map one internal reading (T1..T3, V1..V3, ...) to the 3D pack's modules.

Real cell 1/2/3 -> M5/M6/M7. Swelling belongs to cell 2 (M6). Hiss is pack-level.
M1-M4 and M8 have no sensor: they are listed with live=False and no numbers.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

ALL_MODULES = [f"M{i}" for i in range(1, 9)]


def map_reading(row: dict | None) -> dict | None:
    if not row:
        return None
    modules = {}
    for m in ALL_MODULES:
        modules[m] = {"module": m, "live": False, "cell": None}
    for cell, m in C.CELL_MODULES.items():
        modules[m] = {"module": m, "live": True, "cell": cell,
                      "T": row.get(f"T{cell}"), "V": row.get(f"V{cell}"),
                      "swell_pct": row.get("swell_pct") if cell == C.SWELL_CELL else None}
    return {
        "t_s": row.get("t_s"),
        "modules": modules,
        "pack": {"hiss_s": row.get("hiss_s"), "status": row.get("status"),
                 "pack_on": bool(row.get("packOn", 1)), "fan_on": bool(row.get("fan_on", 0)),
                 "fan_detected": row.get("fan_detected")},
    }
