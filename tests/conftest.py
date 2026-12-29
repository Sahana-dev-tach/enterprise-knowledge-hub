"""
Shared test setup.

Every test runs against isolated services so tests never touch real
data or external systems, even when .env points at real servers:
- Qdrant: a temporary local folder (QDRANT_URL is ignored)
- Redis: an in-memory fake
- Embedding model: small deterministic vectors
- Re-ranking model: word-overlap scores
- OpenAI: a dummy API key (no test calls the real API)
"""

import hashlib
import os

import numpy as np
import pytest

os.environ.setdefault("OPENAI_API_KEY", "test-key")

import src.cache.redis_cache as redis_cache  # noqa: E402
import src.embeddings.embedding_generator as embedding_generator  # noqa: E402
import src.retrieval.reranker as reranker  # noqa: E402
import src.vector_store.vector_store as vector_store  # noqa: E402


class FakeRedis:
    """In-memory replacement for the Redis client."""

    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, ttl, value):
        self.store[key] = value

    def incr(self, key):
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    def delete(self, key):
        self.store.pop(key, None)

    def ping(self):
        return True


class FakeEmbeddingModel:
    """Returns small deterministic vectors instead of a real model."""

    def encode(self, texts, **kwargs):
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).digest()
            vector = np.array([byte + 1 for byte in digest[:8]], dtype=float)
            vectors.append(vector / np.linalg.norm(vector))
        return np.array(vectors)


class FakeReranker:
    """Scores each (question, text) pair by the number of shared words."""

    def predict(self, pairs, **kwargs):
        return np.array([
            float(len(set(query.lower().split()) & set(text.lower().split())))
            for query, text in pairs
        ])


@pytest.fixture(autouse=True)
def isolated_services(tmp_path, monkeypatch):
    """Use a temporary Qdrant folder, a fake Redis and fake models."""

    monkeypatch.setattr(vector_store, "QDRANT_URL", None)
    monkeypatch.setattr(vector_store, "QDRANT_STORAGE_PATH", str(tmp_path / "qdrant"))

    fake_redis = FakeRedis()
    monkeypatch.setattr(redis_cache, "_client", fake_redis)

    monkeypatch.setattr(embedding_generator, "_model", FakeEmbeddingModel())
    monkeypatch.setattr(reranker, "_model", FakeReranker())

    yield fake_redis

    vector_store.close_qdrant_client()
