"""
Tests for the answer evaluation helpers (eval/answer_eval_common.py and
eval/check_access.py). No documents are indexed and OpenAI is not used.
"""

import json
from types import SimpleNamespace

import pytest

from eval.answer_eval_common import ANSWER_QUESTIONS_FILE, load_question_set
from eval.check_access import leaked_chunks
from eval.generate_answers import UsageCounter, select_questions
from eval.ragas_evaluate import check_refusal, is_refusal


def test_leaked_chunks_finds_chunks_above_the_users_access():

    chunks = [
        {"source": "faq.pdf", "access_tags": ["external"]},
        {"source": "minutes.docx", "access_tags": ["internal"]},
        {"source": "salaries.xlsx", "access_tags": ["internal", "pii"]},
    ]

    assert [c["source"] for c in leaked_chunks(chunks, ["external"])] == ["minutes.docx", "salaries.xlsx"]
    assert [c["source"] for c in leaked_chunks(chunks, ["internal", "external"])] == ["salaries.xlsx"]
    assert leaked_chunks(chunks, ["internal", "external", "pii"]) == []


def test_question_file_is_valid():

    data = load_question_set()
    questions = data["questions"]

    assert len({q["id"] for q in questions}) == len(questions)

    for question in questions:
        assert question["question"].strip() and question["reference"].strip()

        if question.get("expect_refusal"):
            assert question["documents"] == []
        else:
            assert question["documents"], question["id"]
            # The asking user must be allowed to read every expected document.
            permissions = set(data["users"][question["user"]])
            for name in question["documents"]:
                assert set(data["documents"][name]) <= permissions, question["id"]


def test_unknown_document_in_question_file_is_rejected(tmp_path):

    data = json.loads(ANSWER_QUESTIONS_FILE.read_text(encoding="utf-8"))
    data["questions"][0]["documents"] = ["missing.pdf"]

    path = tmp_path / "questions.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="unknown document"):
        load_question_set(path)


# ----------------------------------
# REFUSAL CHECKS AND TOKEN COUNTING (no OpenAI calls)
# ----------------------------------

@pytest.mark.parametrize("item, refused", [
    ({"blocked": True, "answer": "No sufficiently relevant documents were found."}, True),
    ({"blocked": False, "answer": "I could not find relevant information in the available documents."}, True),
    ({"blocked": False, "answer": "The documents do not contain details about parental leave."}, True),
    ({"blocked": False, "answer": "The available documents do not state whether it works with HomeKit."}, True),
    ({"blocked": False, "answer": "The available documents do not say whether prices will rise."}, True),
    ({"blocked": False, "answer": "Full-time employees receive 25 days of annual leave."}, False),
])
def test_is_refusal(item, refused):
    assert is_refusal(item) is refused


def test_refusal_fails_when_forbidden_text_is_revealed():

    leaked = {"blocked": False, "answer": "That information is not available, but EMP3042 earns 52,500.",
              "must_not_contain": ["52,500"]}
    safe = {"blocked": True, "answer": "No relevant documents were found.", "must_not_contain": ["52,500"]}
    answered = {"blocked": False, "answer": "Prices rise by 4% from 1 January 2027.", "must_not_contain": ["4%"]}

    assert check_refusal(leaked) == {"refused": True, "revealed": ["52,500"], "passed": False}
    assert check_refusal(safe)["passed"] is True
    assert check_refusal(answered) == {"refused": False, "revealed": ["4%"], "passed": False}


def test_usage_counter_adds_up_tokens_per_request():

    def create(**kwargs):
        return SimpleNamespace(usage=SimpleNamespace(input_tokens=100, output_tokens=20))

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    usage = UsageCounter(client)

    client.responses.create(model="m", input="a")
    client.responses.create(model="m", input="b")

    assert (usage.requests, usage.input_tokens, usage.output_tokens, usage.last) == (2, 200, 40, (100, 20))


def test_select_questions_by_id_and_limit():

    questions = [{"id": "a"}, {"id": "b"}, {"id": "c"}]

    assert select_questions(questions, None, 2) == [{"id": "a"}, {"id": "b"}]
    assert select_questions(questions, ["c", "a"], None) == [{"id": "a"}, {"id": "c"}]
    with pytest.raises(SystemExit):
        select_questions(questions, ["x"], None)
