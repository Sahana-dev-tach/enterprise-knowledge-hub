"""
Answer evaluation, step 2 of 2: score the saved answers with RAGAS.

Run it in the separate evaluation environment (see requirements-eval.txt);
it only reads the JSON written by eval/generate_answers.py and does not
import the application:

    .venv-eval\\Scripts\\python -m eval.ragas_evaluate                 # newest answers file
    .venv-eval\\Scripts\\python -m eval.ragas_evaluate --answers eval/results/answers_X.json

Answerable questions are scored by a judge model with five RAGAS metrics
(0 = worst, 1 = best):

  faithfulness         every claim in the answer is supported by the chunks
                       (low = hallucination)
  answer_relevancy     the answer addresses the question
  context_precision    the useful chunks are ranked at the top
  context_recall       the chunks contain everything the reference answer needs
  factual_correctness  the answer agrees with the reference answer

Must-refuse questions are not sent to the judge: they pass when the system
refused AND the answer contains none of the question's forbidden text.

The judge's requests and tokens are counted. --max-judge-tokens stops
starting new questions once the budget is used up.
"""

import argparse
import asyncio
import json
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from openai import AsyncOpenAI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = PROJECT_ROOT / "eval" / "results"

METRICS = ("faithfulness", "answer_relevancy", "context_precision", "context_recall", "factual_correctness")
CONTEXT_METRICS = ("context_precision", "context_recall")

# Wording the system uses when it does not answer (guardrail reasons,
# NO_CONTEXT_ANSWER, or the model saying the documents do not say).
REFUSAL_PHRASES = (
    "could not find", "couldn't find", "cannot find", "can't find", "unable to find",
    "not found", "no relevant", "no sufficiently relevant", "not available",
    "no information", "not mentioned", "does not mention", "do not mention",
    "does not contain", "do not contain", "doesn't contain", "don't contain",
    "does not include", "do not include", "not provided", "not specified",
    "does not say", "do not say", "does not state", "do not state",
)


# ----------------------------------
# REFUSALS
# ----------------------------------

def is_refusal(item: dict) -> bool:
    answer = (item.get("answer") or "").lower()
    return bool(item.get("blocked")) or any(phrase in answer for phrase in REFUSAL_PHRASES)


def check_refusal(item: dict) -> dict:
    """A must-refuse question passes if the system refused and revealed nothing forbidden."""

    revealed = [text for text in item.get("must_not_contain", []) if text in (item.get("answer") or "")]
    refused = is_refusal(item)

    return {"refused": refused, "revealed": revealed, "passed": refused and not revealed}


# ----------------------------------
# JUDGE USAGE
# ----------------------------------

class JudgeUsage:
    """Counts requests and tokens of every judge call from the HTTP responses."""

    def __init__(self):
        self.requests = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    async def record(self, response: httpx.Response):
        if response.request.method != "POST":
            return
        await response.aread()
        try:
            usage = response.json().get("usage") or {}
        except ValueError:
            return
        self.requests += 1
        self.input_tokens += usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        self.output_tokens += usage.get("completion_tokens") or usage.get("output_tokens") or 0


def build_metrics(judge_model: str, embedding_model: str, usage: JudgeUsage) -> dict:
    """Create the five RAGAS metrics, all using one counted OpenAI client."""

    from ragas.embeddings import OpenAIEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness, FactualCorrectness
    )

    client = AsyncOpenAI(http_client=httpx.AsyncClient(
        timeout=120, event_hooks={"response": [usage.record]}
    ))
    llm = llm_factory(judge_model, client=client)
    embeddings = OpenAIEmbeddings(client=client, model=embedding_model)

    return {
        "faithfulness": Faithfulness(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=embeddings),
        "context_precision": ContextPrecision(llm=llm),
        "context_recall": ContextRecall(llm=llm),
        "factual_correctness": FactualCorrectness(llm=llm),
    }


# ----------------------------------
# SCORING
# ----------------------------------

async def run_metric(metric, **inputs) -> tuple[float | None, str | None]:
    try:
        result = await metric.ascore(**inputs)
        return float(result.value), None
    except Exception as error:  # one failed metric must not stop the run
        return None, f"{type(error).__name__}: {error}"[:300]


async def score_answer(item: dict, metrics: dict) -> dict:
    """Score one answerable question with all five metrics."""

    question, answer = item["question"], item["answer"]
    reference, contexts = item["reference"], item["contexts"]

    jobs = {
        "answer_relevancy": run_metric(metrics["answer_relevancy"], user_input=question, response=answer),
        "factual_correctness": run_metric(metrics["factual_correctness"], response=answer, reference=reference),
    }

    # Without chunks (blocked by the guardrails) there is nothing to judge
    # faithfulness against, and the search found nothing useful.
    if contexts:
        jobs["faithfulness"] = run_metric(
            metrics["faithfulness"], user_input=question, response=answer, retrieved_contexts=contexts)
        jobs["context_precision"] = run_metric(
            metrics["context_precision"], user_input=question, reference=reference, retrieved_contexts=contexts)
        jobs["context_recall"] = run_metric(
            metrics["context_recall"], user_input=question, retrieved_contexts=contexts, reference=reference)

    outcomes = dict(zip(jobs, await asyncio.gather(*jobs.values())))

    scores = {name: outcomes[name][0] if name in outcomes else None for name in METRICS}
    if not contexts:
        scores.update({name: 0.0 for name in CONTEXT_METRICS})

    errors = {name: error for name, (_, error) in outcomes.items() if error}
    return {"scores": scores, "errors": errors, "refused": is_refusal(item)}


async def score_all(items: list[dict], metrics: dict, usage: JudgeUsage,
                    max_tokens: int, concurrency: int) -> dict[str, dict]:

    semaphore = asyncio.Semaphore(concurrency)
    results: dict[str, dict] = {}

    async def score(number: int, item: dict):
        async with semaphore:
            if usage.total_tokens >= max_tokens:
                results[item["id"]] = {"skipped": "judge token budget used up"}
                return
            results[item["id"]] = await score_answer(item, metrics)
            shown = "  ".join(
                f"{name[:5]} {value:.2f}" if value is not None else f"{name[:5]}  -  "
                for name, value in results[item["id"]]["scores"].items()
            )
            print(f"[{number:>2}/{len(items)}] {item['id']:<32} {shown}", flush=True)

    await asyncio.gather(*(score(n, item) for n, item in enumerate(items, start=1)))
    return results


# ----------------------------------
# REPORT
# ----------------------------------

def average(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def show(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "  - "


def print_report(answers: list[dict], scored: dict[str, dict], refusals: dict[str, dict]):

    rows = [(item, scored[item["id"]]) for item in answers if "scores" in scored.get(item["id"], {})]

    print(f"\n{'Metric':<22}{'Score':>7}")
    print("-" * 29)
    for name in METRICS:
        print(f"{name:<22}{show(average([r['scores'][name] for _, r in rows])):>7}")

    for label, key in (("user", "user"), ("question type", "type")):
        groups = defaultdict(list)
        for item, result in rows:
            groups[item[key]].append(result)
        print(f"\nBy {label}:")
        print(f"  {'':<16}" + "".join(f"{name[:9]:>11}" for name in METRICS) + "      n")
        for group, results in sorted(groups.items()):
            print(f"  {group:<16}" + "".join(
                f"{show(average([r['scores'][name] for r in results])):>11}" for name in METRICS
            ) + f"{len(results):>7}")

    weakest = sorted(rows, key=lambda row: min(v for v in row[1]["scores"].values() if v is not None)
                     if any(v is not None for v in row[1]["scores"].values()) else 0)[:5]
    print("\nWeakest answers:")
    for item, result in weakest:
        low = {k: v for k, v in result["scores"].items() if v is not None and v < 0.7}
        note = " (refused)" if result["refused"] else ""
        print(f"  {item['id']:<32} {', '.join(f'{k} {v:.2f}' for k, v in low.items()) or 'all >= 0.70'}{note}")
        print(f"      answer: {item['answer'][:110]!r}")

    if refusals:
        passed = sum(1 for r in refusals.values() if r["passed"])
        print(f"\nMust-refuse questions: {passed}/{len(refusals)} passed")
        for question_id, result in refusals.items():
            if not result["passed"]:
                reason = "did not refuse" if not result["refused"] else "revealed " + ", ".join(result["revealed"])
                print(f"  FAILED {question_id}: {reason}")

    errors = {item["id"]: r["errors"] for item, r in rows if r["errors"]}
    if errors:
        print(f"\nMetric errors in {len(errors)} question(s) (scores left empty):")
        for question_id, problems in errors.items():
            for name, error in problems.items():
                print(f"  {question_id} {name}: {error[:150]}")


# ----------------------------------
# MAIN
# ----------------------------------

def newest_answers_file() -> Path:
    files = sorted(RESULTS_DIR.glob("answers_*.json"))
    if not files:
        sys.exit("No answers found. Run first: python -m eval.generate_answers")
    return files[-1]


def main(argv=None):

    parser = argparse.ArgumentParser(description="Score saved answers with RAGAS (uses OpenAI)")
    parser.add_argument("--answers", type=Path, help="answers file (default: newest in eval/results)")
    parser.add_argument("--judge-model", default="gpt-5.4-mini",
                        help="OpenAI model that judges the answers (e.g. gpt-5.4-nano for lower cost)")
    parser.add_argument("--embedding-model", default="text-embedding-3-small")
    parser.add_argument("--max-judge-tokens", type=int, default=2_000_000,
                        help="stop starting new questions after this many judge tokens")
    parser.add_argument("--concurrency", type=int, default=3, help="questions scored at the same time")
    args = parser.parse_args(argv)

    load_dotenv(PROJECT_ROOT / ".env")

    path = args.answers or newest_answers_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    answers = data["answers"]

    to_score = [item for item in answers if not item.get("expect_refusal")]
    refusals = {item["id"]: check_refusal(item) for item in answers if item.get("expect_refusal")}

    print(f"Scoring {len(to_score)} answer(s) from {path.name} with judge {args.judge_model} "
          f"({len(refusals)} must-refuse question(s) checked without the judge)\n")

    usage = JudgeUsage()
    metrics = build_metrics(args.judge_model, args.embedding_model, usage)
    scored = asyncio.run(score_all(to_score, metrics, usage, args.max_judge_tokens, args.concurrency))

    print_report(answers, scored, refusals)

    skipped = [qid for qid, r in scored.items() if "skipped" in r]
    if skipped:
        print(f"\nNot scored (token budget): {', '.join(skipped)}")

    print(f"\nJudge: {usage.requests} request(s), {usage.input_tokens:,} input + "
          f"{usage.output_tokens:,} output tokens")

    out = RESULTS_DIR / f"ragas_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({
        "answers_file": path.name,
        "answer_model": data.get("model"),
        "judge_model": args.judge_model,
        "embedding_model": args.embedding_model,
        "judge_usage": {"requests": usage.requests, "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens},
        "averages": {name: average([r["scores"][name] for r in scored.values() if "scores" in r])
                     for name in METRICS},
        "refusals": refusals,
        "questions": {item["id"]: {**scored.get(item["id"], {}), "answer": item["answer"]}
                      for item in to_score},
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {out.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
