from typing import Any, NamedTuple

import pytest
from rule_sql import LOADED as ONTOLOGY
from test_ask import GOOD, Scripted

from text_to_sql.ask import ask
from text_to_sql.dialog import ROWS_GIVEN, Result, Turn, dialog_messages, resolve
from text_to_sql.ir import IR
from text_to_sql.response import Answer, Clarification, NewTerm
from text_to_sql.validate import validate

BY_SELLER: dict[str, Any] = {"metrics": [{"id": "order_count"}], "dimensions": [{"id": "seller"}]}
ANSWER = Answer(kind="answer", ir=IR.model_validate(BY_SELLER))
FIRST = Turn("판매자별 주문 수는?", "LLM이 적은 글", ANSWER, Result(["seller", "order_count"], [("a", 1), (None, 2)]))
ASKED = Clarification(
    kind="clarify", terms=[NewTerm(source="new", term="큰", question="무엇이?", options=["ㄱ", "ㄴ"])]
)
FOLLOW_UP = '''{"kind": "answer", "ir": {"metrics": [{"id": "order_count"}],
    "filters": [{"kind": "from_result", "turn": %d, "column": "%s"}]}}'''


def test_without_earlier_turns_only_the_question_is_sent() -> None:
    assert [message.content for message in dialog_messages("지시", "질문", [])] == ["지시", "질문"]


def test_earlier_messages_stay_the_same_as_the_dialog_grows() -> None:
    shorter = dialog_messages("지시", "둘째", [FIRST])
    longer = dialog_messages("지시", "셋째", [FIRST, Turn("둘째", "글", ASKED)])
    assert longer[: len(shorter)] == shorter
    assert [message.role for message in longer] == ["system", "user", "assistant", "user", "assistant", "user"]
    assert longer[2].content == "LLM이 적은 글"
    assert longer[-1].content.strip() == "질문 3: 셋째"


def test_long_result_tells_how_many_rows_there_are() -> None:
    result = Result(["seller"], [(f"s{i}",) for i in range(37)])
    sent = dialog_messages("지시", "둘째", [Turn("질문", "글", ANSWER, result)])[-1].content
    assert f"전체 37행 가운데 앞의 {ROWS_GIVEN}행" in sent
    assert "s9\n" in sent
    assert "s10" not in sent


def test_from_result_gets_the_earlier_ir() -> None:
    llm = Scripted(FOLLOW_UP % (1, "seller"))
    reply = ask("그 판매자들은?", "지시", llm, ONTOLOGY, [FIRST])
    assert isinstance(reply.response, Answer)
    assert not validate(reply.response.ir, ONTOLOGY).rejected
    assert reply.raw == FOLLOW_UP % (1, "seller")


class WrongReference(NamedTuple):
    turn: int
    column: str
    named: str


@pytest.mark.parametrize("case", [
    WrongReference(2, "seller", "질문 2에는 결과가 없다. 결과가 있는 질문: 1"),
    WrongReference(3, "seller", "질문 3에는 결과가 없다"),
    WrongReference(1, "order_count", "고를 수 있는 열: seller"),
])
def test_wrong_reference_is_sent_back(case: WrongReference) -> None:
    llm = Scripted(FOLLOW_UP % (case.turn, case.column), GOOD)
    reply = ask("그 판매자들은?", "지시", llm, ONTOLOGY, [FIRST, Turn("큰 곳은?", "글", ASKED)])
    assert case.named in llm.received[1][-1].content
    assert isinstance(reply.response, Answer)


def test_from_result_without_a_dialog_is_rejected() -> None:
    ir = IR.model_validate(BY_SELLER | {"filters": [{"kind": "from_result", "turn": 1, "column": "seller"}]})
    assert resolve(ir, [], ONTOLOGY)[1]
    assert validate(ir, ONTOLOGY).rejected
