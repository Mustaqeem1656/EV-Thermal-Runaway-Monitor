"""Store and retrieve past diagnosed cases, keyed by a fault *signature*.

signature = fault_type | priority | binned features (temp, swell, hiss, vdrop, rise)
Lookup: exact signature first; otherwise the nearest stored case by embedding similarity,
but only one with the SAME fault_type and priority and similarity >= CASE_SIMILARITY_THRESHOLD
(a report is never reused for a different fault).
"""
from __future__ import annotations

import hashlib
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from rag.embed import client, embed  # noqa: E402


def _bin(value: float, edges, names) -> str:
    return names[int(np.searchsorted(edges, value, side="right"))]


def signature(fault_type: str, priority: str, features: dict) -> str:
    parts = [fault_type, priority]
    for key, (feat, edges, names) in C.SIG_BINS.items():
        parts.append(f"{key}={_bin(float(features.get(feat, 0.0)), edges, names)}")
    return "|".join(parts)


def _sig_text(sig: str) -> str:
    return sig.replace("|", " ").replace("_", " ").replace("=", " ")


def _id(sig: str) -> str:
    return hashlib.sha1(sig.encode()).hexdigest()[:16]


def _col():
    return client().get_or_create_collection(C.CASES_COLLECTION, metadata={"hnsw:space": "cosine"})


def lookup(fault_type: str, priority: str, features: dict) -> dict:
    """-> {hit, match: 'exact'|'similar'|None, signature, report, similarity, hit_count}"""
    sig = signature(fault_type, priority, features)
    col = _col()
    got = col.get(ids=[_id(sig)])
    if got["ids"]:
        return _reuse(col, got["ids"][0], got["metadatas"][0], sig, "exact", 1.0)
    if col.count():
        r = col.query(query_embeddings=embed([_sig_text(sig)]), n_results=1,
                      where={"$and": [{"fault_type": fault_type}, {"priority": priority}]})
        if r["ids"] and r["ids"][0]:
            sim = 1.0 - r["distances"][0][0]
            if sim >= C.CASE_SIMILARITY_THRESHOLD:
                return _reuse(col, r["ids"][0][0], r["metadatas"][0][0], sig, "similar", sim)
    return {"hit": False, "match": None, "signature": sig, "report": None, "similarity": None, "hit_count": 0}


def _reuse(col, cid, meta, sig, match, sim):
    meta = dict(meta)
    meta["hit_count"] = int(meta.get("hit_count", 0)) + 1
    meta["last_used"] = time.time()
    col.update(ids=[cid], metadatas=[meta])
    return {"hit": True, "match": match, "signature": sig, "matched_signature": meta["signature"],
            "report": meta["report"], "similarity": round(float(sim), 4), "hit_count": meta["hit_count"]}


def store(fault_type: str, priority: str, features: dict, report: str, source: str = "llm") -> str:
    sig = signature(fault_type, priority, features)
    text = _sig_text(sig)
    now = time.time()
    _col().upsert(ids=[_id(sig)], documents=[text], embeddings=embed([text]),
                  metadatas=[{"signature": sig, "fault_type": fault_type, "priority": priority,
                              "report": report, "source": source, "created": now,
                              "last_used": now, "hit_count": 0}])
    return sig


def list_cases() -> list[dict]:
    got = _col().get()
    out = [dict(m, id=i) for i, m in zip(got["ids"], got["metadatas"])]
    return sorted(out, key=lambda m: -m["created"])


def clear() -> None:
    try:
        client().delete_collection(C.CASES_COLLECTION)
    except Exception:
        pass
