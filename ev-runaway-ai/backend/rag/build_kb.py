"""Embed data/knowledge/*.md into the ChromaDB 'knowledge' collection.

    python -m rag.build_kb
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from rag.embed import client, embed  # noqa: E402


def chunk_markdown(text: str, max_chars=C.KB_CHUNK_CHARS) -> list[str]:
    lines = text.splitlines()
    title = lines[0].lstrip("# ").strip()
    body = "\n".join(l for l in lines[1:] if not l.startswith("> **Disclaimer"))
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) > max_chars:
            chunks.append(cur); cur = ""
        cur = (cur + "\n" + p).strip()
    if cur:
        chunks.append(cur)
    return [f"[{title}]\n{c}" for c in chunks]


def build() -> int:
    cl = client()
    try:
        cl.delete_collection(C.KB_COLLECTION)
    except Exception:
        pass
    col = cl.create_collection(C.KB_COLLECTION, metadata={"hnsw:space": "cosine"})
    ids, docs, metas = [], [], []
    for f in sorted(C.KNOWLEDGE_DIR.glob("*.md")):
        for i, ch in enumerate(chunk_markdown(f.read_text(encoding="utf-8"))):
            ids.append(f"{f.stem}#{i}"); docs.append(ch); metas.append({"source": f.name})
    col.add(ids=ids, documents=docs, metadatas=metas, embeddings=embed(docs))
    return len(ids)


def retrieve(query: str, k: int = C.KB_TOP_K) -> list[str]:
    col = client().get_or_create_collection(C.KB_COLLECTION, metadata={"hnsw:space": "cosine"})
    if col.count() == 0:
        build()
    r = col.query(query_embeddings=embed([query]), n_results=k)
    return r["documents"][0]


def query_for(fault_type: str, priority: str) -> str:
    return f"{fault_type.replace('_', ' ')} battery cell {priority} priority immediate actions what it means"


if __name__ == "__main__":
    n = build()
    print(f"Indexed {n} knowledge chunks into '{C.KB_COLLECTION}' at {C.CHROMA_DIR}")
    for q in ("cell is swelling what should I do", "hissing sound from battery", "why is the 55 degree alarm late"):
        print(f"\nQ: {q}\n -> {retrieve(q, 1)[0][:110]!r}")
