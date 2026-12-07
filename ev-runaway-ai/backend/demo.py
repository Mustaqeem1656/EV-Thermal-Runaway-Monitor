"""End-to-end demo (no hardware, no web server needed).

    python demo.py              # uses the fine-tuned LLM
    python demo.py --mock-llm   # instant fake LLM (for a quick check)

Plays normal -> swelling -> venting -> full_runaway, then the SAME full_runaway again.
Shows the classifier changing its answer, the first event per fault going to the LLM,
and the repeated event being answered from the RAG case cache.
The simulated seconds are fast-forwarded (no waiting).
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C  # noqa: E402
from api.pipeline import EventLog, Pipeline  # noqa: E402
from ingest.serial_reader import SimSource  # noqa: E402
from rag import case_store  # noqa: E402

SCRIPT = [("normal", 40), ("swelling", 60), ("normal", 150), ("venting", 40), ("normal", 150),
          ("full_runaway", 240), ("normal", 200), ("full_runaway", 240)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock-llm", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    reporter = None
    if a.mock_llm:
        def reporter(snapshot, knowledge):
            time.sleep(0.5)
            return f"STATUS: {snapshot['result']['priority'].upper()}\n(mock report)"
    else:
        from llm.reporter import get_reporter
        print("Loading Qwen2.5-1.5B (merged LoRA) + warm-up ...", flush=True)
        t0 = time.time()
        r = get_reporter().warmup()
        print(f"  loaded on {r.device} ({r.dtype}), adapter merged={r.adapter_loaded}, "
              f"compiled={r.cache is not None}, ready in {time.time() - t0:.0f}s\n")
        reporter = r.generate_report

    case_store.clear()                                   # start with an empty case memory
    db = C.BACKEND_DIR / "data" / "demo_events.sqlite"
    log = EventLog(db); log.clear()
    shown = set()

    def on_msg(msg):
        if msg["type"] == "event" and msg["event"].get("status") == "done" and msg["event"]["id"] not in shown:
            e = msg["event"]; shown.add(e["id"])
            lat = f"{e['total_ms']/1000:.2f} s" if e["total_ms"] > 1000 else f"{e['total_ms']:.0f} ms"
            print(f"   >>> EVENT #{e['id']}: {e['fault_type']}/{e['priority']} -> source={e['source'].upper()}"
                  f" ({lat})  consistency={e['consistency']}  report_source={e['report_source']}")
            if e["consistency"] == "mismatch":
                print(f"       sensors do NOT show: {', '.join(e['evidence']['missing_signs'])}; "
                      f"confidence {e['confidence_raw']} -> {e['confidence']}")
            if e.get("report_check") and not e["report_check"]["ok"]:
                print("       LLM report rejected: " + "; ".join(e["report_check"]["problems"])[:300])
            if e["source"] in ("llm", "rag_cache", "template_fallback"):
                print("       " + (e["report"] or "").replace("\n", "\n       ")[:900])

    p = Pipeline(reporter_fn=reporter, event_log=log, async_llm=False)
    p.listeners.append(on_msg)
    src = SimSource("normal", seed=7)
    last_pred = None
    for phase, seconds in SCRIPT:
        src.set_fault(phase)
        print(f"\n=== SIMULATING: {phase} ({seconds} s) ===")
        for _ in range(seconds):
            msg = p.process(src.next_row())
            c = msg["classification"]
            if c and (c["fault_type"], c["priority"]) != last_pred:
                last_pred = (c["fault_type"], c["priority"])
                rd = msg["reading"]
                print(f"  t={rd['t_s']:>4}s  classifier -> {c['fault_type']:<16} {c['priority']:<8} "
                      f"conf={c['confidence']:.2f} | T2={rd['T2']:.1f}C swell={rd['swell_pct']:.0f}% "
                      f"hiss={rd['hiss_s']}s firmware={rd['status']}")

    ev = log.list(1000)[::-1]
    llm = [e["llm_ms"] for e in ev if e["source"] == "llm" and e["llm_ms"]]
    rag = [e["total_ms"] for e in ev if e["source"] == "rag_cache"]
    tpl = [e for e in ev if e["source"] == "template"]
    print("\n================ SUMMARY ================")
    fb = [e for e in ev if e["source"] == "template_fallback"]
    mm = [e for e in ev if e["consistency"] == "mismatch"]
    print(f"events: {len(ev)}  | LLM: {len(llm)}  | RAG cache hits: {len(rag)}  | template: {len(tpl)}"
          f"  | template_fallback: {len(fb)}  | classifier/sensor mismatches: {len(mm)}")
    if llm:
        print(f"LLM report latency:  avg {sum(llm)/len(llm)/1000:.2f} s, worst {max(llm)/1000:.2f} s")
    if rag:
        print(f"RAG cache latency:   avg {sum(rag)/len(rag):.0f} ms")
    print(f"stored cases: {len(case_store.list_cases())}   event log: {db}")


if __name__ == "__main__":
    main()
