"""
Retrieval quality evaluation.

Measures how well keyword, semantic and hybrid search, and hybrid search
followed by cross-encoder re-ranking, find the passage that answers each
question in eval/questions.json. Run it after any
change to chunking, embeddings or ranking to see whether results got
better or worse:

    python -m eval.evaluate_retrieval
    python -m eval.evaluate_retrieval --rebuild         # re-index from scratch
    python -m eval.evaluate_retrieval --min-hit-rate 0.9

A result counts as relevant when it comes from the expected document AND
contains the expected answer text. Metrics:
    Hit@k - share of questions with a relevant result in the top k
    MRR   - mean reciprocal rank (1.0 = always first, 0.5 = always second)

The documents are indexed into a separate Qdrant collection
(EVAL_COLLECTION) with the cache switched off, so the real index and
cache are never touched. Re-runs are fast: unchanged documents are
recognised by their hash and not processed again.
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import src.cache.redis_cache as redis_cache
import src.retrieval.retriever as retriever
import src.vector_store.vector_store as vector_store
from config.settings import INPUT_DIR, PROJECT_ROOT, RERANK_CANDIDATES
from src.retrieval.reranker import load_reranker, rerank_chunks
from src.ingestion.pipeline import ingest_files, summarise_results

EVAL_DIR = PROJECT_ROOT / "eval"
QUESTIONS_FILE = EVAL_DIR / "questions.json"
RESULTS_DIR = EVAL_DIR / "results"
EVAL_COLLECTION = "rag_evaluation"
METHODS = ("keyword", "semantic", "hybrid", "reranked")


class NoCache:
    """Stands in for Redis so evaluation always measures real searches."""

    def get(self, key):
        return None

    def setex(self, key, ttl, value):
        pass

    def incr(self, key):
        return 0

    def delete(self, key):
        pass

    def ping(self):
        return True


def use_evaluation_collection(collection: str = EVAL_COLLECTION):
    """Point search and storage at an evaluation collection, without cache."""

    vector_store.QDRANT_COLLECTION_NAME = collection
    retriever.QDRANT_COLLECTION_NAME = collection
    redis_cache._client = NoCache()


def normalise(text: str) -> str:
    return " ".join((text or "").lower().split())


def first_relevant_rank(chunks: list[dict], question: dict) -> int | None:
    """1-based rank of the first relevant chunk, or None if not found."""

    expected_text = normalise(question["answer_contains"])

    for rank, chunk in enumerate(chunks, start=1):
        if chunk.get("source") == question["document"] and expected_text in normalise(chunk.get("text")):
            return rank

    return None


def summarise_ranks(ranks: list[int | None]) -> dict:
    count = len(ranks) or 1

    def hit_rate(k):
        return sum(1 for rank in ranks if rank is not None and rank <= k) / count

    return {
        "hit@1": hit_rate(1),
        "hit@3": hit_rate(3),
        "hit@5": hit_rate(5),
        "hit@10": hit_rate(10),
        "mrr": sum(1 / rank for rank in ranks if rank) / count,
    }


def index_documents(questions: list[dict], rebuild: bool):
    """Index the documents the questions refer to (internal access)."""

    if rebuild:
        vector_store.reset_qdrant_collection()

    paths = sorted({str(INPUT_DIR / q["document"]) for q in questions})
    started = time.time()
    results = ingest_files(paths, access_tags=["internal"])

    summary = {status: len(items) for status, items in summarise_results(results).items() if items}
    print(f"Indexed {len(paths)} documents in {time.time() - started:.0f}s: {summary}")

    failed = [r for r in results if r["status"] in ("failed", "skipped")]
    if failed:
        for result in failed:
            print(f"  could not index {Path(result['file_path']).name}: {result['reason']}")
        sys.exit(2)


def evaluate(questions: list[dict], top_k: int) -> dict:
    """Run every question through each search method and record ranks."""

    permissions = ["internal"]
    per_question = []
    timings = {method: [] for method in METHODS}

    # Load the cross-encoder now, so loading is not timed as a search.
    load_reranker()

    for question in questions:

        started = time.perf_counter()
        keyword = retriever.keyword_search(question["question"], permissions, top_k)
        timings["keyword"].append(time.perf_counter() - started)

        started = time.perf_counter()
        semantic = retriever.retrieve_chunks(question["question"], permissions, top_k)
        timings["semantic"].append(time.perf_counter() - started)

        # Same combination the application uses (question_answering.py).
        started = time.perf_counter()
        hybrid = retriever.rank_hybrid_results(question["question"], semantic, keyword, top_k)
        timings["hybrid"].append(time.perf_counter() - started + timings["keyword"][-1] + timings["semantic"][-1])

        # Same as the application with re-ranking: more hybrid candidates,
        # then the cross-encoder orders them (top_k kept here, so Hit@10
        # stays comparable; the application keeps RERANK_TOP_K).
        started = time.perf_counter()
        candidate_count = max(RERANK_CANDIDATES, top_k)
        candidates = retriever.rank_hybrid_results(
            question["question"],
            retriever.retrieve_chunks(question["question"], permissions, candidate_count),
            retriever.keyword_search(question["question"], permissions, candidate_count),
            candidate_count,
        )
        reranked = rerank_chunks(question["question"], candidates, top_k)
        timings["reranked"].append(time.perf_counter() - started)

        per_question.append({
            "id": question["id"],
            "question": question["question"],
            "document": question["document"],
            "ranks": {
                "keyword": first_relevant_rank(keyword, question),
                "semantic": first_relevant_rank(semantic, question),
                "hybrid": first_relevant_rank(hybrid, question),
                "reranked": first_relevant_rank(reranked, question),
            },
        })

    metrics = {
        method: summarise_ranks([q["ranks"][method] for q in per_question])
        for method in METHODS
    }

    for method in METHODS:
        values = sorted(timings[method])
        metrics[method]["median_ms"] = round(values[len(values) // 2] * 1000, 1)

    return {"metrics": metrics, "questions": per_question}


def print_report(report: dict):

    def rank_text(rank):
        return f"{rank:>4}" if rank else "   -"

    print("\nRank of the first relevant result ('-' = not in top results)\n")
    print(f"{'question':<32}{'keyword':>9}{'semantic':>10}{'hybrid':>8}{'reranked':>10}")
    print("-" * 69)
    for q in report["questions"]:
        ranks = q["ranks"]
        print(f"{q['id']:<32}{rank_text(ranks['keyword']):>9}{rank_text(ranks['semantic']):>10}"
              f"{rank_text(ranks['hybrid']):>8}{rank_text(ranks['reranked']):>10}")

    print(f"\n{'method':<10}{'Hit@1':>8}{'Hit@3':>8}{'Hit@5':>8}{'Hit@10':>8}{'MRR':>7}{'median ms':>11}")
    print("-" * 60)
    for method, m in report["metrics"].items():
        print(f"{method:<10}{m['hit@1']:>8.0%}{m['hit@3']:>8.0%}{m['hit@5']:>8.0%}"
              f"{m['hit@10']:>8.0%}{m['mrr']:>7.2f}{m['median_ms']:>11}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate retrieval quality")
    parser.add_argument("--rebuild", action="store_true", help="re-index the evaluation collection")
    parser.add_argument("--top-k", type=int, default=10, help="results per search (default 10)")
    parser.add_argument("--min-hit-rate", type=float, default=0.8,
                        help="exit with an error if hybrid Hit@5 is below this (default 0.8)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING)

    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))

    use_evaluation_collection()
    index_documents(questions, args.rebuild)

    report = evaluate(questions, args.top_k)
    report["run_at"] = datetime.now().isoformat(timespec="seconds")
    report["top_k"] = args.top_k
    print_report(report)

    RESULTS_DIR.mkdir(exist_ok=True)
    output = RESULTS_DIR / f"retrieval_{datetime.now():%Y%m%d_%H%M%S}.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved: {output.relative_to(PROJECT_ROOT)}")

    hybrid_hit_rate = report["metrics"]["hybrid"]["hit@5"]
    if hybrid_hit_rate < args.min_hit_rate:
        print(f"FAILED: hybrid Hit@5 {hybrid_hit_rate:.0%} is below {args.min_hit_rate:.0%}")
        sys.exit(1)


if __name__ == "__main__":
    main()
