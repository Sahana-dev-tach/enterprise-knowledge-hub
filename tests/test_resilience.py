"""
Tests for production hardening: optional Redis cache, shared clients,
OpenAI client created on first use, and the relevance guardrail.

Services are isolated by tests/conftest.py.
"""

import pytest
import redis

import src.answer_generation.answer_generator as answer_generator
import src.cache.redis_cache as redis_cache
import src.vector_store.vector_store as vector_store
from src.guardrails.guardrail import validate_relevance
from src.ingestion.document_extractor import get_pdf_converter
from src.ingestion.pipeline import ingest_files, NEW
from src.retrieval.retriever import retrieve_chunks


@pytest.fixture
def redis_down(monkeypatch):
    """Point the cache at a Redis address where nothing is listening."""

    unreachable = redis.Redis(
        host="127.0.0.1", port=1,
        socket_timeout=0.2, socket_connect_timeout=0.2
    )
    monkeypatch.setattr(redis_cache, "_client", unreachable)


# ----------------------------------
# RELEVANCE GUARDRAIL
# ----------------------------------

def test_keyword_only_exact_match_is_relevant():
    # Keyword-search results have no semantic score.
    chunks = [{"score": None, "exact_identifier_match": True}]

    assert validate_relevance(chunks) == (True, None)


def test_unscored_chunk_without_exact_match_is_not_relevant():
    chunks = [{"score": None, "exact_identifier_match": False}]

    passed, _ = validate_relevance(chunks)

    assert passed is False


def test_low_semantic_score_is_not_relevant():
    passed, _ = validate_relevance([{"score": 0.1}])

    assert passed is False


# ----------------------------------
# OPTIONAL REDIS CACHE
# ----------------------------------

def test_cache_functions_do_not_raise_when_redis_is_down(redis_down):

    assert redis_cache.is_redis_available() is False

    key = redis_cache.generate_cache_key("annual leave", ["internal"], 5)

    assert key.startswith("rag_cache:")
    assert redis_cache.get_cache(key) is None
    redis_cache.set_cache(key, [{"a": 1}])
    redis_cache.delete_cache(key)
    assert redis_cache.invalidate_cache() is None


def test_ingestion_and_search_work_when_redis_is_down(redis_down, tmp_path):

    csv_path = tmp_path / "employees.csv"
    csv_path.write_text("employee_id,name\nEMP1001,Sara\n", encoding="utf-8")

    results = ingest_files([str(csv_path)])

    assert results[0]["status"] == NEW

    found = retrieve_chunks("Sara", ["internal"], top_k=3)

    assert found and "EMP1001" in found[0]["text"]


def test_cache_keys_depend_on_permissions_and_document_filter():

    base = redis_cache.generate_cache_key("q", ["internal"], 5)

    assert base != redis_cache.generate_cache_key("q", ["internal", "pii"], 5)
    assert base != redis_cache.generate_cache_key("q", ["internal"], 5, document_ids=["a"])
    assert (
        redis_cache.generate_cache_key("q", ["internal"], 5, document_ids=["a", "b"])
        == redis_cache.generate_cache_key("q", ["internal"], 5, document_ids=["b", "a"])
    )


def test_search_before_any_document_is_stored_returns_nothing():
    assert retrieve_chunks("anything", ["internal"]) == []


# ----------------------------------
# SHARED CLIENTS
# ----------------------------------

def test_qdrant_client_is_reused():
    assert vector_store.get_qdrant_client() is vector_store.get_qdrant_client()


def test_qdrant_client_follows_configured_location(tmp_path, monkeypatch):

    monkeypatch.setattr(vector_store, "QDRANT_STORAGE_PATH", str(tmp_path / "a"))
    first = vector_store.get_qdrant_client()

    monkeypatch.setattr(vector_store, "QDRANT_STORAGE_PATH", str(tmp_path / "b"))
    second = vector_store.get_qdrant_client()

    assert first is not second


def test_redis_client_is_reused():
    assert redis_cache.get_redis_client() is redis_cache.get_redis_client()


def test_pdf_converter_is_reused():
    assert get_pdf_converter() is get_pdf_converter()


# ----------------------------------
# OPENAI CLIENT CREATED ON FIRST USE
# ----------------------------------

def test_missing_api_key_only_fails_when_answering(monkeypatch):

    monkeypatch.setattr(answer_generator, "OPENAI_API_KEY", None)
    monkeypatch.setattr(answer_generator, "_client", None)

    # Answering without chunks needs no API call, so it still works.
    result = answer_generator.generate_answer("question", [])
    assert result["sources"] == []

    with pytest.raises(ValueError, match="OPENAI_API_KEY is missing"):
        answer_generator.get_openai_client()
