import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import duckdb
import evaluate
import pytest
from chained import Dialogs, dialog_summary, first_questions, whole_dialogs
from eval_rows import eval_rows
from eval_set import EVAL
from pydantic import TypeAdapter
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.dialog import dialog_messages
from text_to_sql.evaluate import load_questions
from text_to_sql.ir import IR
from text_to_sql.llm import Message, Received, Usage
from text_to_sql.response import Answer, Rejection

IR_BY_SELLER = {"metrics": [{"id": "order_count"}], "dimensions": [{"id": "seller_state"}]}
Rows = list[tuple[object, ...]]


def answer_of(raw: dict[str, Any]) -> Answer:
    return Answer(kind="answer", ir=IR.model_validate(raw))


def record(id_: str, right: bool, round_: int = 1) -> dict[str, object]:
    return {"id": id_, "round": round_, "right": right}


def test_next_turn_gets_what_the_model_said_and_its_own_result() -> None:
    dialogs, calls = Dialogs(), list[str]()

    def run(sql: str) -> Rows:
        calls.append(sql)
        return [("SP", 3), ("RJ", 1)]

    assert dialogs.before(1, "MD01-1") == []
    dialogs.add(1, "MD01-1", "주별 주문 수는?", "LLM이 적은 글", answer_of(IR_BY_SELLER), run, ONTOLOGY)
    dialogs.add(2, "MD01-1", "주별 주문 수는?", "2회차의 글", answer_of(IR_BY_SELLER), run, ONTOLOGY)
    before = dialogs.before(1, "MD01-2")
    assert before is not None
    assert len(calls) == 2
    sent = [message.content for message in dialog_messages("지시문", "그중 1위는?", before)]
    assert sent[1:3] == ["주별 주문 수는?", "LLM이 적은 글"]
    assert "SP | 3" in sent[3]


def test_a_turn_without_an_answer_to_hand_on_ends_the_dialog() -> None:
    def broken(sql: str) -> Rows:
        raise duckdb.Error(sql)

    for text, response, run in (("", None, lambda _: []), ("글", answer_of(IR_BY_SELLER), broken)):
        dialogs = Dialogs()
        dialogs.add(1, "MD01-1", "질문", text, response, run, ONTOLOGY)
        assert dialogs.before(1, "MD01-2") is None
    dialogs = Dialogs()
    dialogs.add(1, "MD01-1", "질문", "글", Rejection(kind="reject", missing=["이익"], reason="없다"), broken, ONTOLOGY)
    assert [turn.result for turn in dialogs.before(1, "MD01-2") or []] == [None]


def test_a_turn_waits_until_the_earlier_one_is_received() -> None:
    with pytest.raises(LookupError):
        Dialogs().before(1, "MD01-2")


def test_first_question_is_the_single_turn_one() -> None:
    rows = [row for name, row in eval_rows(EVAL) if name == "dialogs/dev"]
    firsts = {question.id: question for question in first_questions(rows)}
    gold = {question.id: question for question in load_questions(EVAL / "dev.jsonl")}
    dialogs = [json.loads(line) for line in (EVAL / "dialogs/dev.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(firsts) == len(dialogs)
    for dialog in dialogs:
        assert firsts[f"{dialog['id']}-1"].sentences == gold[dialog["first"]].sentences


def test_unfinished_dialogs_are_asked_from_the_start() -> None:
    asked = [(round_, id_) for round_ in (1, 2) for id_ in ("MD01-1", "MD01-2")]
    received = [record("MD01-1", True), record("MD01-2", False), record("MD01-1", True, 2)]
    assert whole_dialogs(received, asked) == received[:2]


def test_summary_counts_dialogs_right_to_the_end() -> None:
    rows = [
        record("MD01-1", True), record("MD01-2", True),
        record("MD02-1", True), record("MD02-2", False), record("MD02-3", True),
        record("MD01-1", True, 2), record("MD01-2", True, 2),
        record("MD02-1", True, 2), record("MD02-2", True, 2), record("MD02-3", True, 2),
    ]
    assert dialog_summary(rows).splitlines() == [
        "끝까지 맞힌 대화: 1, 2 / 2", "  처음 틀린 턴: MD02-2 1번", "  앞에서 틀린 뒤의 턴: 1/1 맞음",
    ]


class Scripted:
    """질문마다 정한 글을 답으로 내고, 받은 메시지를 `sent`에 남기는 LLM."""

    def __init__(self, texts: dict[str, str], sent: dict[str, list[Message]]) -> None:
        self.texts, self.sent = texts, sent
        self.calls: list[Usage] = []

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        asked = [text for text in self.texts if any(message.content.endswith(text) for message in messages)]
        question = asked[-1]
        self.sent.setdefault(question, list(messages))
        self.calls.append(Usage(1, 1, 0, 0))
        text = self.texts[question]
        return Received(text, response_schema.validate_json(text))


def test_a_wrong_answer_is_handed_on_and_later_turns_are_still_graded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    turns = [row for name, row in eval_rows(EVAL) if name == "dialogs/dev" and row["id"].startswith("MD02-")]
    rows = [turns[0]["before"][0], *turns]
    wrong = {"metrics": [{"id": "order_count"}]}
    irs = [rows[0]["ir"][0], wrong, rows[2]["ir"][0]]
    questions = [rows[0]["sentences"][0], *(turn["sentence"] for turn in turns)]
    texts = {
        question: json.dumps({"kind": "answer", "ir": ir}, ensure_ascii=False)
        for question, ir in zip(questions, irs, strict=True)
    }
    sent: dict[str, list[Message]] = {}
    path = tmp_path / "run.jsonl"
    monkeypatch.setattr(evaluate, "connect", lambda *_: Scripted(texts, sent))
    monkeypatch.setattr(evaluate, "add_cost", lambda *_: 0.0)
    monkeypatch.setattr(evaluate, "trial_path", lambda *_: path)
    evaluate.main(
        "dialogs/dev", "claude-haiku-5-5", "medium", ["MD02"], False, 1, ["ir"], [], False, None, chained=True
    )
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [(row["id"], row["right"]) for row in records] == [("MD02-1", True), ("MD02-2", False), ("MD02-3", True)]
    said = [message.content for message in sent[questions[2]] if message.role == "assistant"]
    assert said == list(texts.values())[:2]
    assert "끝까지 맞힌 대화: 0 / 1" in capsys.readouterr().out
