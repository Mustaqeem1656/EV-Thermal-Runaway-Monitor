"""Loads Qwen2.5-1.5B-Instruct + the LoRA adapter once and writes diagnosis reports.

generate_report(snapshot, knowledge_chunks) -> str
    snapshot = {"reading": <ESP32 row dict>, "result": <classifier.predict() output>}
The adapter is merged into the base model once (models/qwen_merged) and that merged model is loaded
in bf16/fp16 on a CUDA GPU, fp16 on Apple Silicon (mps), fp32 on CPU (slowest). Greedy decoding, KV cache, max 300 new tokens.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from llm.prompting import chat_messages, format_snapshot  # noqa: E402

log = logging.getLogger("reporter")
MAX_NEW_TOKENS = C.LLM_MAX_NEW_TOKENS


def merge_adapter(dtype=None) -> Path:
    """Merge the LoRA adapter into the base model ONCE and save it (C.MERGED_DIR)."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    dtype = dtype or torch.bfloat16
    t0 = time.time()
    base = AutoModelForCausalLM.from_pretrained(C.LLM_BASE, dtype=dtype)
    merged = PeftModel.from_pretrained(base, str(C.ADAPTER_DIR)).merge_and_unload()
    merged.save_pretrained(str(C.MERGED_DIR), safe_serialization=True)
    AutoTokenizer.from_pretrained(str(C.ADAPTER_DIR)).save_pretrained(str(C.MERGED_DIR))
    log.info("merged LoRA adapter into %s -> %s (%.0fs)", C.LLM_BASE, C.MERGED_DIR, time.time() - t0)
    return C.MERGED_DIR


def pick_device():
    """CUDA if available, else Apple Silicon "mps" (float16), else CPU (float32)."""
    import torch
    if torch.cuda.is_available():
        return "cuda", (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps", torch.float16
    return "cpu", torch.float32


class Reporter:
    def __init__(self):
        self._lock = threading.Lock()
        self.model = self.tok = None
        self.device = self.dtype = None
        self.adapter_loaded = False
        self.merged_from = None
        self.last_latency_s = None
        self.last_tokens = 0
        self.warm = False
        self.evidence_line = True  # False = the older prompt without the EVIDENCE line (for comparisons)
        self.cache = None          # fixed-size static KV cache -> CUDA graphs (see C.LLM_COMPILE)

    def load(self):
        with self._lock:
            if self.model is not None:
                return self
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            t0 = time.time()
            self.device, self.dtype = pick_device()
            if (C.ADAPTER_DIR / "adapter_config.json").exists():
                if not (C.MERGED_DIR / "config.json").exists():
                    merge_adapter()                    # one-time step, then reused on every start
                path, self.adapter_loaded = C.MERGED_DIR, True
            else:
                log.warning("No LoRA adapter at %s - using the base model", C.ADAPTER_DIR)
                path = C.LLM_BASE
            self.merged_from = str(path)
            self.tok = AutoTokenizer.from_pretrained(str(path))
            self.model = AutoModelForCausalLM.from_pretrained(
                str(path), dtype=self.dtype, attn_implementation="sdpa").to(self.device).eval()
            self.model.generation_config.pad_token_id = self.tok.eos_token_id
            gpu = torch.cuda.get_device_name(0) if self.device == "cuda" else "Apple GPU" if self.device == "mps" else "-"
            log.info("LLM loaded: device=%s (%s) dtype=%s model=%s adapter_merged=%s in %.1fs",
                     self.device, gpu, str(self.dtype).replace("torch.", ""), path, self.adapter_loaded,
                     time.time() - t0)
            if self.device == "cpu":
                log.warning("LLM is running on the CPU: reports will be slow")
            elif self.device == "cuda" and C.LLM_COMPILE:   # static cache + torch.compile: CUDA only
                from transformers import StaticCache
                self.cache = StaticCache(config=self.model.config, max_cache_len=C.LLM_CACHE_LEN)
            return self

    def _generate(self, ids, max_new_tokens):
        kw = dict(max_new_tokens=max_new_tokens, do_sample=False, use_cache=True,
                  temperature=None, top_p=None, top_k=None)
        if self.cache is not None:
            try:
                self.cache.reset()
                return self.model.generate(**ids, cache=self.cache, **kw)
            except Exception:
                log.exception("compiled generation failed - falling back to normal (slower) generation")
                self.cache = None
        return self.model.generate(**ids, **kw)

    def warmup(self):
        """Write a few full-size dummy reports so the first real report is fast.
        With the static cache this is also when the model is compiled (once, about 1-2 min)."""
        from ml.features import FEATURES
        self.load()
        t0 = time.time()
        reading = dict(t_s=0, T1=26.0, T2=27.5, T3=26.1, V1=3.70, V2=3.69, V3=3.71, swell_pct=12.0, hiss_s=0,
                       total=2, status="SUSPICIOUS", oldAlarm=0, packOn=1)
        result = {"fault_type": "swelling", "priority": "medium", "confidence": 0.6,
                  "probabilities": {"swelling": 0.6, "normal": 0.4}, "features": {k: 1.0 for k in FEATURES}}
        kb = ["Swelling means gas is building up inside the cell. " * 8] * 3
        # different prompt lengths, so every compiled shape the live reports need is ready
        for extra, chunks in (("", kb), ("", kb[:1]), ("", kb[:2]), ("EVIDENCE CHECK: warm-up. " * 20, kb),
                              ("", []), ("EVIDENCE CHECK: warm-up. " * 40, kb)):
            self.generate_report({"reading": reading, "result": result, "extra_instruction": extra}, chunks)
        self.warm = True
        log.info("LLM warm-up done in %.1fs", time.time() - t0)
        return self

    def generate_report(self, snapshot: dict, knowledge_chunks: list[str]) -> str:
        import torch
        self.load()
        text = format_snapshot(snapshot["reading"], snapshot["result"], knowledge_chunks,
                               evidence_line=self.evidence_line)
        if snapshot.get("extra_instruction"):     # classifier / sensor mismatch: describe only the evidence
            text += "\n" + snapshot["extra_instruction"]
        ids = self.tok.apply_chat_template(chat_messages(text), add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True).to(self.device)
        with self._lock, torch.inference_mode():
            t0 = time.time()
            out = self._generate(ids, MAX_NEW_TOKENS)
            self.last_latency_s = time.time() - t0
        n_new = out.shape[1] - ids["input_ids"].shape[1]
        self.last_tokens = int(n_new)
        log.info("report generated: %d tokens in %.2fs on %s", n_new, self.last_latency_s, self.device)
        return self.tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()


_reporter: Reporter | None = None


def get_reporter() -> Reporter:
    global _reporter
    if _reporter is None:
        _reporter = Reporter()
    return _reporter


def generate_report(snapshot: dict, knowledge_chunks: list[str]) -> str:
    return get_reporter().generate_report(snapshot, knowledge_chunks)
