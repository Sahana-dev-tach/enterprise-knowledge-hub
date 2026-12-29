"""
Shared setup for the answer evaluation (eval/check_access.py and
eval/generate_answers.py).

The documents in eval/ragas_questions.json are indexed into their own
Qdrant collection (ANSWER_EVAL_COLLECTION), each with the access tags
given in that file, with the cache switched off. The live collection,
the cache and the database are never touched.
"""

import json
import sys
import time
from pathlib import Path

from config.settings import INPUT_DIR
from eval.evaluate_retrieval import EVAL_DIR, RESULTS_DIR, use_evaluation_collection
import src.vector_store.vector_store as vector_store
from src.ingestion.pipeline import ingest_files, summarise_results

ANSWER_QUESTIONS_FILE = EVAL_DIR / "ragas_questions.json"
ANSWER_EVAL_COLLECTION = "rag_answer_evaluation"

def load_question_set(path: Path = ANSWER_QUESTIONS_FILE) -> dict:
    """Load and check the question file: users, document tags and questions."""

    data = json.loads(path.read_text(encoding="utf-8"))

    for question in data["questions"]:

        if question["user"] not in data["users"]:
            raise ValueError(f"{question['id']}: unknown user {question['user']!r}")

        for name in question["documents"]:
            if name not in data["documents"]:
                raise ValueError(f"{question['id']}: unknown document {name!r}")

    return data


def permissions_for(question_set: dict, user: str) -> list[str]:
    return question_set["users"][user]


def chunk_source(chunk: dict) -> str:
    """The original file name of a chunk (files are indexed from data/input)."""

    return Path(chunk.get("source") or "").name


def prepare_collection(question_set: dict, rebuild: bool = False):
    """
    Index the evaluation documents with their own access tags.
    Unchanged documents are recognised by their hash and skipped.
    """

    use_evaluation_collection(ANSWER_EVAL_COLLECTION)

    if rebuild:
        vector_store.reset_qdrant_collection()

    # Group the files by access tags: ingest_files takes one tag list per call.
    groups: dict[tuple, list[str]] = {}
    for name, tags in question_set["documents"].items():
        groups.setdefault(tuple(tags), []).append(str(INPUT_DIR / name))

    started = time.time()
    failed = []

    for tags, paths in groups.items():
        results = ingest_files(paths, access_tags=list(tags))
        summary = {status: len(items) for status, items in summarise_results(results).items() if items}
        print(f"  {', '.join(tags):<20} {len(paths):>2} documents: {summary}")
        failed += [r for r in results if r["status"] in ("failed", "skipped")]

    print(f"Indexed in {time.time() - started:.0f}s into collection '{ANSWER_EVAL_COLLECTION}'")

    if failed:
        for result in failed:
            print(f"  could not index {Path(result['file_path']).name}: {result['reason']}")
        sys.exit(2)
