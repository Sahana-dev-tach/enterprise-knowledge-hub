"""Tests for cross-encoder re-ranking (a fake model is set in conftest.py)."""

import src.answer_generation.question_answering as question_answering
import src.retrieval.reranker as reranker


def chunk(chunk_id: str, text: str, section: str | None = None, score: float = 0.5) -> dict:
    return {
        "chunk_id": chunk_id,
        "text": text,
        "score": score,
        "access_tags": ["internal"],
        "metadata": {"section_path": section} if section else {},
    }


def test_rerank_orders_by_relevance_and_keeps_top_k():

    chunks = [
        chunk("a", "office opening hours"),
        chunk("b", "the thermostat frost protection starts the heating"),
        chunk("c", "frost protection"),
    ]

    result = reranker.rerank_chunks("frost protection heating", chunks, top_k=2)

    assert [c["chunk_id"] for c in result] == ["b", "c"]
    assert result[0]["rerank_score"] == 3.0
    # Other fields, including the semantic score, are unchanged.
    assert result[0]["score"] == 0.5 and result[0]["access_tags"] == ["internal"]


def test_rerank_reads_the_section_heading():

    chunks = [
        chunk("a", "it still starts the heating below 7 °C"),
        chunk("b", "it still starts the heating below 7 °C", section="Frost protection"),
    ]

    result = reranker.rerank_chunks("frost protection", chunks, top_k=2)

    assert result[0]["chunk_id"] == "b"
    assert reranker.rerank_text(chunks[1]) == "Frost protection\nit still starts the heating below 7 °C"


def test_equal_scores_keep_the_hybrid_order():

    chunks = [chunk("first", "alpha"), chunk("second", "beta"), chunk("third", "gamma")]

    result = reranker.rerank_chunks("unrelated", chunks, top_k=3)

    assert [c["chunk_id"] for c in result] == ["first", "second", "third"]


def test_empty_input_returns_empty_list():
    assert reranker.rerank_chunks("anything", []) == []


def test_model_failure_falls_back_to_hybrid_order(monkeypatch):

    class BrokenModel:
        def predict(self, pairs, **kwargs):
            raise RuntimeError("model crashed")

    monkeypatch.setattr(reranker, "_model", BrokenModel())

    chunks = [chunk(str(n), f"text {n}") for n in range(8)]
    result = reranker.rerank_chunks("question", chunks, top_k=5)

    assert [c["chunk_id"] for c in result] == ["0", "1", "2", "3", "4"]
    assert "rerank_score" not in result[0]


def fake_retrieval(monkeypatch, chunks):
    """Replace hybrid search with fixed results and record the top_k asked for."""

    calls = []

    def retrieve(query, user_permissions, document_ids=None, top_k=10):
        calls.append(top_k)
        return chunks[:top_k]

    monkeypatch.setattr(question_answering, "retrieve_relevant_chunks", retrieve)
    return calls


def test_prepare_answer_reranks_candidates(monkeypatch):

    chunks = [chunk(str(n), f"filler text {n}", score=0.6) for n in range(19)]
    chunks.append(chunk("best", "frost protection heating", score=0.6))
    calls = fake_retrieval(monkeypatch, chunks)

    result = question_answering.prepare_answer("frost protection heating", ["internal"])

    assert calls == [question_answering.RERANK_CANDIDATES]
    assert not result["blocked"]
    assert len(result["chunks"]) == reranker.RERANK_TOP_K
    assert result["chunks"][0]["chunk_id"] == "best"


def test_prepare_answer_without_reranking_keeps_hybrid_results(monkeypatch):

    monkeypatch.setattr(question_answering, "RERANKER_ENABLED", False)
    chunks = [chunk(str(n), f"text {n}", score=0.6) for n in range(20)]
    calls = fake_retrieval(monkeypatch, chunks)

    result = question_answering.prepare_answer("question", ["internal"])

    assert calls == [question_answering.DEFAULT_TOP_K]
    assert [c["chunk_id"] for c in result["chunks"]] == [str(n) for n in range(10)]
    assert "rerank_score" not in result["chunks"][0]


def test_guardrails_check_every_candidate_before_reranking(monkeypatch):

    # The forbidden chunk would rank last, but is still caught.
    chunks = [chunk(str(n), "frost protection", score=0.6) for n in range(5)]
    chunks.append({**chunk("secret", "unrelated", score=0.6), "access_tags": ["internal", "pii"]})
    fake_retrieval(monkeypatch, chunks)

    result = question_answering.prepare_answer("frost protection", ["internal"])

    assert result["blocked"]
    assert result["chunks"] == []
