"""QLoRA fine-tune of Qwen2.5-1.5B-Instruct on the report dataset (fits in 8 GB VRAM).

    python -m llm.finetune_lora                 # QLoRA (4-bit) - falls back to bf16 LoRA if bitsandbytes fails
    python -m llm.finetune_lora --no-4bit       # plain LoRA in bf16
    python -m llm.finetune_lora --compare-only  # just redo the before/after comparison

Only the LoRA adapter is saved (models/qwen_lora_adapter, a few tens of MB).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

LORA = dict(r=16, lora_alpha=32, lora_dropout=0.05,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
# max_len 1024 -> 1280: the prompt now carries the EVIDENCE line (+ the mismatch instruction), so
# ~38 % of the examples are 1025-1222 tokens; at 1024 their reports would be truncated. Rest unchanged.
TRAIN = dict(epochs=2, lr=2e-4, batch=2, grad_accum=8, max_len=1280)
HEADERS = ["STATUS:", "WHAT IS HAPPENING:", "LIKELY CAUSE:", "IMMEDIATE ACTIONS:",
           "INSPECTION / NEXT STEPS:", "CONFIDENCE & NOTES:"]


def load_jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8")]


def to_prompt_completion(rows):
    # TRL computes the loss on the completion (the report) only
    return [{"prompt": r["messages"][:2], "completion": r["messages"][2:]} for r in rows]


def load_base(four_bit: bool):
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(C.LLM_BASE)
    kw = dict(dtype=torch.bfloat16, device_map={"": 0}, use_kernels=False)  # no triton on Windows
    if four_bit:
        kw["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True)
    model = AutoModelForCausalLM.from_pretrained(C.LLM_BASE, **kw)
    return model, tok


def train(four_bit: bool):
    from datasets import Dataset
    from peft import LoraConfig, prepare_model_for_kbit_training
    from trl import SFTConfig, SFTTrainer

    train_rows = load_jsonl(C.FINETUNE_DIR / "train.jsonl")
    eval_rows = load_jsonl(C.FINETUNE_DIR / "eval.jsonl")
    try:
        model, tok = load_base(four_bit)
        mode = "QLoRA 4-bit" if four_bit else "LoRA bf16"
    except Exception as e:  # bitsandbytes problems on Windows -> plain LoRA
        print(f"4-bit load failed ({e!r}); falling back to bf16 LoRA")
        model, tok = load_base(False); mode = "LoRA bf16 (fallback)"
        four_bit = False
    if four_bit:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    print(f"Training mode: {mode}")

    cfg = SFTConfig(
        output_dir=str(C.BACKEND_DIR / "outputs" / "lora_runs"),
        num_train_epochs=TRAIN["epochs"], learning_rate=TRAIN["lr"],
        per_device_train_batch_size=TRAIN["batch"], per_device_eval_batch_size=1,
        gradient_accumulation_steps=TRAIN["grad_accum"], gradient_checkpointing=True,
        max_length=TRAIN["max_len"], bf16=True, lr_scheduler_type="cosine", warmup_steps=10,
        logging_steps=10, eval_strategy="epoch", save_strategy="no", report_to="none",
        dataloader_num_workers=0,
    )
    trainer = SFTTrainer(model=model, args=cfg, processing_class=tok,
                         train_dataset=Dataset.from_list(to_prompt_completion(train_rows)),
                         eval_dataset=Dataset.from_list(to_prompt_completion(eval_rows)),
                         peft_config=LoraConfig(task_type="CAUSAL_LM", **LORA))
    before = trainer.evaluate()["eval_loss"]
    print(f"eval loss BEFORE fine-tuning: {before:.4f}")
    t0 = time.time()
    trainer.train()
    after = trainer.evaluate()["eval_loss"]
    print(f"eval loss AFTER fine-tuning: {after:.4f}  (train time {(time.time()-t0)/60:.1f} min)")
    C.ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    trainer.model.save_pretrained(str(C.ADAPTER_DIR))
    tok.save_pretrained(str(C.ADAPTER_DIR))
    C.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    json.dump({"mode": mode, "eval_loss_before": before, "eval_loss_after": after,
               "train_minutes": round((time.time() - t0) / 60, 1), "lora": LORA, "train": TRAIN,
               "n_train": len(train_rows), "n_eval": len(eval_rows)},
              open(C.REPORTS_DIR / "lora_training.json", "w"), indent=2)
    del trainer, model
    torch.cuda.empty_cache()


def _numbers_grounded(prompt: str, out: str) -> float:
    """Share of decimal numbers in the report that also appear in the prompt (hallucination check)."""
    nums = re.findall(r"\d+\.\d+", out)
    if not nums:
        return 1.0
    return sum(n in prompt for n in nums) / len(nums)


def compare(n=5):
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(C.LLM_BASE)
    base = AutoModelForCausalLM.from_pretrained(C.LLM_BASE, dtype=torch.bfloat16, device_map={"": 0}, use_kernels=False)
    model = PeftModel.from_pretrained(base, str(C.ADAPTER_DIR)).eval()   # adapter switchable for base vs tuned
    rows = load_jsonl(C.FINETUNE_DIR / "eval.jsonl")
    # pick different faults for variety
    seen, picks = set(), []
    for r in rows:
        if r["fault_type"] not in seen:
            seen.add(r["fault_type"]); picks.append(r)
        if len(picks) == n:
            break

    def gen(msgs, use_adapter):
        ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt",
                                      return_dict=True).to(model.device)
        t0 = time.time()
        with torch.no_grad():
            if use_adapter:
                out = model.generate(**ids, max_new_tokens=350, do_sample=False)
            else:
                with model.disable_adapter():
                    out = model.generate(**ids, max_new_tokens=350, do_sample=False)
        return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip(), time.time() - t0

    md = ["# LLM before/after fine-tuning (5 eval samples)\n",
          "Format score = how many of the 6 required headings are present. "
          "Grounding = share of decimal numbers in the report that appear in the input snapshot.\n"]
    stats = {"base": [], "tuned": []}
    for i, r in enumerate(picks, 1):
        msgs, prompt = r["messages"][:2], r["messages"][1]["content"]
        md += [f"\n## Sample {i}: classifier says `{r['fault_type']}` / `{r['priority']}` "
               f"(conf {r['confidence']})\n", "<details><summary>Input snapshot</summary>\n\n```\n" + prompt + "\n```\n</details>\n"]
        for name, use in (("base", False), ("tuned", True)):
            text, dt = gen(msgs, use)
            fmt = sum(h in text for h in HEADERS)
            g = _numbers_grounded(prompt, text)
            status_line = next((l for l in text.splitlines() if l.startswith("STATUS:")), "")
            st_ok = r["priority"].upper() in status_line.upper()
            n_nums = len(re.findall(r"\d+\.\d+", text))
            stats[name].append((fmt, g, dt, st_ok, n_nums))
            label = "Base Qwen2.5-1.5B-Instruct" if name == "base" else "Fine-tuned (LoRA)"
            md += [f"\n### {label}: headings {fmt}/6, STATUS correct: {'yes' if st_ok else 'no'}, "
                   f"sensor numbers cited: {n_nums}, grounding {g:.0%}, {dt:.1f}s\n", "```\n" + text + "\n```\n"]
    summary = {k: {"format_avg_of_6": round(sum(s[0] for s in v) / len(v), 2),
                   "grounding_avg": round(sum(s[1] for s in v) / len(v), 3),
                   "latency_avg_s": round(sum(s[2] for s in v) / len(v), 2),
                   "status_correct": f"{sum(s[3] for s in v)}/{len(v)}",
                   "numbers_cited_avg": round(sum(s[4] for s in v) / len(v), 1)} for k, v in stats.items()}
    md.insert(2, "\n## Summary\n\n| model | headings (of 6) | STATUS = correct priority | sensor numbers cited (avg) "
                 "| numbers grounded | avg latency (unmerged adapter) |\n|---|---|---|---|---|---|\n" +
              "\n".join(f"| {k} | {v['format_avg_of_6']} | {v['status_correct']} | {v['numbers_cited_avg']} "
                        f"| {v['grounding_avg']:.0%} | {v['latency_avg_s']} s |"
                        for k, v in summary.items()) + "\n")
    p = C.REPORTS_DIR / "llm_before_after.md"
    p.write_text("\n".join(md), encoding="utf-8")
    print(json.dumps(summary, indent=2)); print(f"-> {p}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-4bit", action="store_true")
    ap.add_argument("--compare-only", action="store_true")
    a = ap.parse_args()
    if not torch.cuda.is_available():
        sys.exit("Fine-tuning needs the NVIDIA GPU (torch.cuda.is_available() is False).")
    if not a.compare_only:
        train(four_bit=not a.no_4bit)
    compare()
