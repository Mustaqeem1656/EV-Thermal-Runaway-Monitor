"""Download the two models once (needs internet). After this everything runs offline.

    python setup_models.py
"""
import os

os.environ["HF_HUB_OFFLINE"] = "0"
os.environ["TRANSFORMERS_OFFLINE"] = "0"
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from huggingface_hub import snapshot_download  # noqa: E402

JOBS = {
    "sentence-transformers/all-MiniLM-L6-v2": ["*.json", "*.txt", "model.safetensors", "1_Pooling/*"],
    "Qwen/Qwen2.5-1.5B-Instruct": ["*.json", "*.safetensors", "*.txt"],
}

if __name__ == "__main__":
    with ThreadPoolExecutor(2) as ex:
        for repo, path in zip(JOBS, ex.map(lambda r: snapshot_download(r, allow_patterns=JOBS[r]), JOBS)):
            print(f"{repo} -> {path}")
