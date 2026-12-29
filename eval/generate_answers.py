"""
Answer evaluation, step 1 of 2: let the system answer the questions.

Each question in eval/ragas_questions.json is answered through the real
pipeline (guardrails -> hybrid search -> OpenAI) as the question's test
user, using the evaluation collection (see eval/answer_eval_common.py).
The questions, retrieved chunks and answers are saved to
eval/results/answers_<time>.json for scoring with eval/ragas_evaluate.py,
so each answer is paid for only once.

    python -m eval.generate_answers --limit 3          # trial: 3 questions
    python -m eval.generate_answers                    # all questions
    python -m eval.generate_answers --ids faq-delivery trade-hc300

This calls OpenAI (one request per question that passes the guardrails).
Token counts are printed and saved; check the OpenAI dashboard for the cost.
"""

import argparse
import json
import logging
import time
from datetime import datetime

from config.settings import OPENAI_MODEL_NAME
from eval.answer_eval_common import (
    RESULTS_DIR, chunk_source, load_question_set, permissions_for, prepare_collection
)
from src.answer_generation.answer_generator import (
    format_chunk_for_prompt, generate_answer, get_openai_client
)
from src.answer_generation.question_answering import prepare_answer


class UsageCounter:
    """Counts requests and tokens by wrapping the OpenAI client's responses.create."""

    def __init__(self, client):
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.last = (0, 0)
        self._create = client.responses.create
        client.responses.create = self._counted_create

    def _counted_create(self, *args, **kwargs):
        response = self._create(*args, **kwargs)
        usage = getattr(response, "usage", None)
        tokens = (getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0)
        self.requests += 1
        self.input_tokens += tokens[0]
        self.output_tokens += tokens[1]
        self.last = tokens
        return response


def answer_one(question_set: dict, question: dict, usage: UsageCounter) -> dict:
    """Answer one question as its test user and record everything RAGAS needs."""

    permissions = permissions_for(question_set, question["user"])
    started = time.perf_counter()
    usage.last = (0, 0)

    prepared = prepare_answer(question["question"], permissions)

    if prepared["blocked"]:
        answer = prepared["reason"]
    else:
        answer = generate_answer(question["question"], prepared["chunks"])["answer"]

    return {
        **question,
        "permissions": permissions,
        "blocked": prepared["blocked"],
        "answer": answer,
        # The chunks exactly as the model saw them, with document name and
        # section, so the judge can check the sources the answer cites.
        "contexts": [format_chunk_for_prompt(n, chunk) for n, chunk in enumerate(prepared["chunks"], start=1)],
        "context_sources": [chunk_source(chunk) for chunk in prepared["chunks"]],
        "seconds": round(time.perf_counter() - started, 2),
        "input_tokens": usage.last[0],
        "output_tokens": usage.last[1],
    }


def select_questions(questions: list[dict], ids: list[str] | None, limit: int | None) -> list[dict]:

    if ids:
        unknown = set(ids) - {q["id"] for q in questions}
        if unknown:
            raise SystemExit(f"Unknown question id(s): {', '.join(sorted(unknown))}")
        questions = [q for q in questions if q["id"] in ids]

    return questions[:limit] if limit else questions


def main(argv=None):

    parser = argparse.ArgumentParser(description="Answer the evaluation questions (uses OpenAI)")
    parser.add_argument("--limit", type=int, help="answer only the first N questions")
    parser.add_argument("--ids", nargs="+", help="answer only these question ids")
    parser.add_argument("--rebuild", action="store_true", help="delete and re-index the evaluation collection")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.WARNING)

    question_set = load_question_set()
    questions = select_questions(question_set["questions"], args.ids, args.limit)

    prepare_collection(question_set, rebuild=args.rebuild)
    usage = UsageCounter(get_openai_client())

    print(f"\nAnswering {len(questions)} question(s) with {OPENAI_MODEL_NAME}\n")
    results = []

    for number, question in enumerate(questions, start=1):
        result = answer_one(question_set, question, usage)
        results.append(result)

        status = "blocked" if result["blocked"] else f"{len(result['contexts'])} chunks"
        print(f"[{number:>2}/{len(questions)}] {question['id']:<32} {status:<10} "
              f"{result['seconds']:>5.1f}s  {result['answer'][:70]!r}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"answers_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps({
        "model": OPENAI_MODEL_NAME,
        "created": datetime.now().isoformat(timespec="seconds"),
        "usage": {"requests": usage.requests, "input_tokens": usage.input_tokens,
                  "output_tokens": usage.output_tokens},
        "answers": results,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nOpenAI: {usage.requests} request(s), {usage.input_tokens:,} input + "
          f"{usage.output_tokens:,} output tokens")
    print(f"Saved: {path.relative_to(RESULTS_DIR.parent.parent)}")
    print("Next: .venv-eval\\Scripts\\python -m eval.ragas_evaluate")


if __name__ == "__main__":
    main()
