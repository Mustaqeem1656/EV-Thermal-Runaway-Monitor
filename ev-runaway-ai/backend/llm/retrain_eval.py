"""Before/after evaluation of the evidence-driven retrain.

Runs one merged model through the LIVE report path (Reporter: same prompt, compiled generation) on
  1. 50 held-out samples from data/llm_finetune/eval.jsonl (never trained on), and
  2. the demo.py event script (same pipeline, same simulator seed),
and measures: post-check pass rate, template_fallback rate, mismatch cases marked UNCERTAIN,
average generation time.

    python -m llm.retrain_eval --label before --model-dir models/backup_before_retrain --legacy-prompt
    python -m llm.retrain_eval --label after
    python -m llm.retrain_eval --table          # write llm/retrain_comparison.md from the two runs
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from llm.consistency import build_evidence, check_consistency, check_report, mismatch_instruction  # noqa: E402

N_HELDOUT = 50
OUT = C.REPORTS_DIR


def _is_uncertain(text: str) -> bool:
    status = next((l for l in text.splitlines() if l.strip().startswith("STATUS:")), "")
    return "UNCERTAIN" in status.upper()


def heldout(reporter) -> dict:
    rows = [json.loads(l) for l in open(C.FINETUNE_DIR / "eval.jsonl", encoding="utf-8")][:N_HELDOUT]
    out = []
    for r in rows:
        reading, result = r["reading"], r["result"]
        ev = build_evidence(reading, result["features"])
        cons = check_consistency(result["fault_type"], ev)
        mismatch = cons["consistency"] == "mismatch"
        snap = {"reading": reading, "result": result, "evidence": ev}
        if mismatch:
            snap["extra_instruction"] = mismatch_instruction(result["fault_type"], ev, cons["missing_signs"])
        t = time.perf_counter()
        text = reporter.generate_report(snap, r["knowledge"])
        dt = time.perf_counter() - t
        chk = check_report(text, reading, result, ev, require_uncertain=mismatch)
        out.append({"category": r["category"], "mismatch": mismatch, "ok": chk["ok"], "problems": chk["problems"],
                    "uncertain": _is_uncertain(text), "time_s": round(dt, 2), "report": text})
    return {"samples": out, **_summary(out)}


def demo(reporter) -> dict:
    """The demo.py script through the real pipeline; records every raw LLM answer before the post-check."""
    from api.pipeline import EventLog, Pipeline
    from demo import SCRIPT
    from ingest.serial_reader import SimSource
    from rag import case_store
    calls = []

    def llm(snapshot, knowledge):
        t = time.perf_counter()
        text = reporter.generate_report(snapshot, knowledge)
        calls.append({"mismatch": "extra_instruction" in snapshot, "time_s": round(time.perf_counter() - t, 2),
                      "uncertain": _is_uncertain(text), "report": text})
        return text

    case_store.clear()
    log = EventLog(C.BACKEND_DIR / "outputs" / "retrain_eval_demo.sqlite"); log.clear()
    p = Pipeline(reporter_fn=llm, event_log=log, async_llm=False)
    src = SimSource("normal", seed=7)
    for phase, seconds in SCRIPT:
        src.set_fault(phase)
        for _ in range(seconds):
            p.process(src.next_row())
    ev = log.list(1000)[::-1]
    llm_ev = [e for e in ev if e["source"] in ("llm", "template_fallback")]
    for c, e in zip(calls, llm_ev):
        c.update(ok=e["source"] == "llm", event=f"{e['fault_type']}/{e['priority']}",
                 problems=(e["report_check"] or {}).get("problems", []))
    case_store.clear()
    return {"events": len(ev), "rag_hits": sum(e["source"] == "rag_cache" for e in ev),
            "template_low_prio": sum(e["source"] == "template" for e in ev), "samples": calls, **_summary(calls)}


def _summary(s: list[dict]) -> dict:
    n = len(s)
    mm = [x for x in s if x["mismatch"]]
    return {"n": n, "pass": sum(x["ok"] for x in s), "pass_rate": round(sum(x["ok"] for x in s) / max(n, 1), 3),
            "fallback": sum(not x["ok"] for x in s), "fallback_rate": round(sum(not x["ok"] for x in s) / max(n, 1), 3),
            "mismatch_n": len(mm), "mismatch_uncertain": sum(x["uncertain"] for x in mm),
            "avg_time_s": round(sum(x["time_s"] for x in s) / max(n, 1), 2)}


def table():
    b = json.load(open(OUT / "retrain_eval_before.json"))
    a = json.load(open(OUT / "retrain_eval_after.json"))
    pct = lambda d, k, n: f"{d[k]}/{d[n]} ({100 * d[k] / max(d[n], 1):.0f} %)"  # noqa: E731
    md = ["# Fine-tuned LLM: before vs after the evidence-driven retrain\n",
          "Same base model (Qwen2.5-1.5B-Instruct), same LoRA/QLoRA settings, same live report path "
          "(merged model, compiled greedy generation, the pipeline's post-check). "
          "**Before** = the old adapter with the old prompt; **after** = the retrained adapter with the prompt "
          "that now carries an EVIDENCE line.\n",
          "Held-out = the first 50 rows of `data/llm_finetune/eval.jsonl` (not trained on). "
          "Demo = the `demo.py` script (SimSource seed 7) through the real pipeline; only the events that reach "
          "the LLM are counted.\n"]
    for name in ("heldout", "demo"):
        B, A = b[name], a[name]
        md += [f"\n## {'50 held-out samples' if name == 'heldout' else 'demo.py events sent to the LLM'}\n",
               "| metric | before | after |", "|---|---|---|",
               f"| post-check pass rate | {pct(B, 'pass', 'n')} | {pct(A, 'pass', 'n')} |",
               f"| template_fallback rate | {pct(B, 'fallback', 'n')} | {pct(A, 'fallback', 'n')} |",
               f"| mismatch cases marked UNCERTAIN | {pct(B, 'mismatch_uncertain', 'mismatch_n')} | "
               f"{pct(A, 'mismatch_uncertain', 'mismatch_n')} |",
               f"| average generation time | {B['avg_time_s']} s | {A['avg_time_s']} s |"]
        if name == "demo":
            md.append(f"\nDemo events in total: before {B['events']} (RAG hits {B['rag_hits']}), "
                      f"after {A['events']} (RAG hits {A['rag_hits']}).")
        for lab, D in (("before", B), ("after", A)):
            fails = [x for x in D["samples"] if not x["ok"]]
            if fails:
                md.append(f"\n<details><summary>{lab}: why reports failed ({len(fails)})</summary>\n")
                md += [f"- {x.get('event', x.get('category'))}: {'; '.join(x['problems'])[:220]}" for x in fails]
                md.append("\n</details>")
    tr = C.REPORTS_DIR / "lora_training.json"
    if tr.exists():
        t = json.load(open(tr))
        md.append(f"\n## Training run\n\n{t['mode']}, {t['n_train']} train / {t['n_eval']} eval examples, "
                  f"eval loss {t['eval_loss_before']:.3f} -> {t['eval_loss_after']:.4f}, {t['train_minutes']} min. "
                  f"LoRA {t['lora']['r']}/{t['lora']['lora_alpha']}, {t['train']['epochs']} epochs, lr {t['train']['lr']}, "
                  f"batch {t['train']['batch']} x accum {t['train']['grad_accum']}, max_len {t['train']['max_len']}.")
    p = Path(__file__).resolve().parent / "retrain_comparison.md"
    p.write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md)); print(f"-> {p}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label")
    ap.add_argument("--model-dir", help="folder holding qwen_lora_adapter + qwen_merged (default: models/)")
    ap.add_argument("--legacy-prompt", action="store_true", help="old prompt without the EVIDENCE line")
    ap.add_argument("--table", action="store_true")
    a = ap.parse_args()
    if a.table:
        return table()
    logging.basicConfig(level=logging.WARNING)
    if a.model_dir:
        d = (C.BACKEND_DIR / a.model_dir).resolve()
        C.ADAPTER_DIR, C.MERGED_DIR = d / "qwen_lora_adapter", d / "qwen_merged"
    from llm.reporter import get_reporter
    r = get_reporter().warmup()
    r.evidence_line = not a.legacy_prompt
    print(f"model {r.merged_from} compiled={r.cache is not None} evidence_line={r.evidence_line}")
    res = {"label": a.label, "model": r.merged_from, "evidence_line": r.evidence_line,
           "heldout": heldout(r), "demo": demo(r)}
    OUT.mkdir(parents=True, exist_ok=True)
    json.dump(res, open(OUT / f"retrain_eval_{a.label}.json", "w"), indent=2)
    for k in ("heldout", "demo"):
        print(k, {x: y for x, y in res[k].items() if x != "samples"})


if __name__ == "__main__":
    main()
