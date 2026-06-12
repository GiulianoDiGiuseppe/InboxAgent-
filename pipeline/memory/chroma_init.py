"""ChromaDB initialization — creates the 4 collections with a shared embedding function.

Embeddings are computed CLIENT-SIDE using SentenceTransformer so that:
- GPU (CUDA) is used automatically when available
- The same vector space is shared across all writes and queries
- The ChromaDB server is a pure vector store (no server-side embedding)

Model is controlled by the EMBEDDING_MODEL env variable (default: all-MiniLM-L6-v2).
"""
from __future__ import annotations
import os

import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction


COLLECTIONS = [
    "received_emails",   # all incoming emails indexed on arrival (search + thread history)
    "sent_emails",       # emails sent by the user (style RAG)
    "resolved_threads",  # received email + reply pairs (context RAG)
    "facts",             # facts extracted about contacts and preferences
    "completed_tasks",   # completed tasks with source email
]

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")


def _detect_device() -> str:
    override = os.getenv("EMBEDDING_DEVICE", "").lower()
    if override == "cpu":
        return "cpu"
    try:
        import torch
        # is_available() can return True even when the CUDA driver is broken
        # (e.g. "named symbol not found"). Validate with a trivial op before trusting it.
        if torch.cuda.is_available():
            torch.zeros(1, device="cuda")
            return "cuda"
    except Exception:
        pass
    return "cpu"


def get_embedding_function() -> SentenceTransformerEmbeddingFunction:
    device = _detect_device()
    return SentenceTransformerEmbeddingFunction(
        model_name=EMBEDDING_MODEL,
        device=device,
    )


def get_chroma_client() -> chromadb.HttpClient:
    host = os.getenv("CHROMA_HOST", "localhost")
    port = int(os.getenv("CHROMA_PORT", 8000))
    return chromadb.HttpClient(host=host, port=port)


def init_collections(client: chromadb.HttpClient | None = None) -> dict[str, chromadb.Collection]:
    c = client or get_chroma_client()
    ef = get_embedding_function()
    collections = {}
    for name in COLLECTIONS:
        col = c.get_or_create_collection(
            name=name,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )
        collections[name] = col
    return collections


def reset_collections(client: chromadb.HttpClient | None = None) -> None:
    """Delete and recreate all collections with the correct embedding function."""
    c = client or get_chroma_client()
    ef = get_embedding_function()
    for name in COLLECTIONS:
        try:
            c.delete_collection(name)
        except Exception:
            pass
        c.create_collection(name=name, embedding_function=ef, metadata={"hnsw:space": "cosine"})


def get_collection(name: str, client: chromadb.HttpClient | None = None) -> chromadb.Collection:
    if name not in COLLECTIONS:
        raise ValueError(f"Collection '{name}' not recognized. Valid options: {COLLECTIONS}")
    c = client or get_chroma_client()
    ef = get_embedding_function()
    return c.get_or_create_collection(
        name=name,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )


if __name__ == "__main__":
    device = _detect_device()
    print(f"Embedding device: {device}")
    print(f"Embedding model:  {EMBEDDING_MODEL}")
    client = get_chroma_client()
    cols = init_collections(client)
    for name, col in cols.items():
        print(f"  {name}: {col.count()} documents")
    print("ChromaDB initialized.")
