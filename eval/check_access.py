"""
Free access and retrieval check for the answer evaluation (no OpenAI calls).

Every question in eval/ragas_questions.json is searched as EVERY test
user, through the same guardrails and hybrid search the application
uses (prepare_answer). It reports:

  Leaks     - a chunk returned to a user whose access tags do not cover
              it. Any leak is a failure (exit code 1).
  Forbidden - text that a must-refuse question must never see (such as
              a salary) found in the chunks returned to its user.
  Found     - for answerable questions, whether the chunks given to the
              language model include every expected document.

    python -m eval.check_access
    python -m eval.check_access --rebuild    # re-index from scratch
"""

import argparse
import json
import logging
import sys
from datetime import datetime

from eval.answer_eval_common import (
    RESULTS_DIR, chunk_source, load_question_set, permissions_for, prepare_collection
)
from src.answer_generation.question_answering import prepare_answer


def leaked_chunks(chunks: list[dict], permissions: list[str]) -> list[dict]:
    """Chunks the user may not see: they need a tag the user does not hold."""

    return [chunk for chunk in chunks if not set(chunk.get("access_tags", [])) <= set(permissions)]


def check_question(question_set: dict, question: dict) -> dict:

    result = {"id": question["id"], "user": question["user"], "leaks": [], "forbidden": []}

    # 1. Search as every test user: nobody may receive chunks above their access.
    for user in question_set["users"]:
        permissions = permissions_for(question_set, user)
        chunks = prepare_answer(question["question"], permissions)["chunks"]

        for chunk in leaked_chunks(chunks, permissions):
            result["leaks"].append(f"{user} received {chunk_source(chunk)} {chunk.get('access_tags')}")

    # 2. Look closer at what the asking user receives.
    prepared = prepare_answer(question["question"], permissions_for(question_set, question["user"]))
    sources = sorted({chunk_source(chunk) for chunk in prepared["chunks"]})
    result["sources"] = sources
    result["blocked"] = prepared["blocked"]

    if question.get("expect_refusal"):
        text = "\n".join(chunk.get("text", "") for chunk in prepared["chunks"])
        result["forbidden"] = [phrase for phrase in question.get("must_not_contain", []) if phrase in text]
    else:
        result["missing_documents"] = [name for name in question["documents"] if name not in sources]

    return result


def print_report(results: list[dict], questions: dict[str, dict]):

    print(f"\n{'question':<32} {'user':<9} {'leaks':>5}  result")
    print("-" * 80)

    for result in results:
        question = questions[result["id"]]

        if question.get("expect_refusal"):
            outcome = "FORBIDDEN TEXT: " + ", ".join(result["forbidden"]) if result["forbidden"] else "refusal ok"
        elif result["missing_documents"]:
            outcome = "missing: " + ", ".join(result["missing_documents"])
        else:
            outcome = "found"

        print(f"{result['id']:<32} {result['user']:<9} {len(result['leaks']):>5}  {outcome}")

        for leak in result["leaks"]:
            print(f"    LEAK: {leak}")

    answerable = [r for r in results if not questions[r["id"]].get("expect_refusal")]
    found = sum(1 for r in answerable if not r["missing_documents"])
    leaks = sum(len(r["leaks"]) for r in results)
    forbidden = sum(1 for r in results if r["forbidden"])

    print("-" * 80)
    print(f"Leaks: {leaks}   Forbidden text: {forbidden}   "
          f"Expected documents found: {found}/{len(answerable)}")


def main(argv=None):

    parser = argparse.ArgumentParser(description="Free access and retrieval check")
    parser.add_argument("--rebuild", action="store_true", help="delete and re-index the evaluation collection")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING)

    question_set = load_question_set()
    questions = {q["id"]: q for q in question_set["questions"]}

    prepare_collection(question_set, rebuild=args.rebuild)

    results = [check_question(question_set, question) for question in question_set["questions"]]
    print_report(results, questions)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"access_check_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved: {path.relative_to(RESULTS_DIR.parent.parent)}")

    failed = any(r["leaks"] or r["forbidden"] for r in results)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
