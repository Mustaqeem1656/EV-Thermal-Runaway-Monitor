"""Local sentence-transformers embedder + ChromaDB client shared by the knowledge base and the case store."""
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402,F401


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(C.EMBED_MODEL, device="cpu")


def embed(texts: list[str]) -> list[list[float]]:
    return _model().encode(texts, normalize_embeddings=True).tolist()


@lru_cache(maxsize=1)
def client():
    import chromadb
    from chromadb.config import Settings
    C.CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(C.CHROMA_DIR), settings=Settings(anonymized_telemetry=False))
