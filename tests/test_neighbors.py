"""평가 문항에서 한 가지만 바꾼 질문이 답이 되거나 거절되는지."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
from eval_rows import eval_rows
from neighbors import Neighbor, neighbors
from rule_sql import LOADED
from scripted import Scripted

from text_to_sql.config import DB_PATH
from text_to_sql.screen import drawn
from text_to_sql.service import Answered, Column, Failed, Reaction, Service, Table, local_service
from text_to_sql.signed import Said, sign

EVAL = Path(__file__).parents[1] / "eval"
KEY = b"key"
ASKED = {
    f"{row['id']}.{number}": (ir, [earlier["ir"][0] for earlier in row.get("before", [])])
    for _, row in eval_rows(EVAL)
    if all(turn["kind"] == "normal" and turn["ir"] for turn in [row, *row.get("before", [])])
    for number, ir in enumerate(row["ir"])
}


@pytest.fixture(scope="module")
def service() -> Iterator[Service]:
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        yield local_service(con, LOADED, Scripted(), KEY)


def reaction_to(service: Service, ir: dict[str, Any], before: list[dict[str, Any]]) -> Reaction:
    texts = [json.dumps({"kind": "answer", "ir": each}) for each in [*before, ir]]
    service.llm = Scripted(*[texts[-1]] * 3)
    dialog = sign([Said(question="앞 질문", text=text) for text in texts[:-1]], KEY) if before else None
    return drawn(service.react("질문", dialog), "s")[0].reaction


def problem(neighbor: Neighbor, reaction: Reaction) -> str | None:
    """답이나 거절이 아니거나, 고른 값이 결과에 없거나, 조건이 뺀 값이 있으면 그 까닭.

    `having`이 있으면 고른 값끼리 다시 견주므로 고른 값도 빠질 수 있다.
    """
    if isinstance(reaction, Failed):
        return None if reaction.cause == "no_ir" else f"{neighbor.kind}, {neighbor.changed}: {reaction.cause}"
    assert isinstance(reaction, Answered)
    if neighbor.only is None:
        return None
    found = {row[neighbor.place] for row in reaction.table.rows}
    kept = found if "having" in neighbor.ir else set(neighbor.only)
    return None if found == kept <= set(neighbor.only) else f"{neighbor.kind}, {neighbor.changed}: 결과의 값 {found}"


@pytest.mark.parametrize("asked", ASKED)
def test_neighbor_of_an_asked_question_is_answered_or_refused(service: Service, asked: str) -> None:
    ir, before = ASKED[asked]
    answer = reaction_to(service, ir, before)
    assert isinstance(answer, Answered)
    found = [problem(each, reaction_to(service, each.ir, before)) for each in neighbors(ir, answer.table, LOADED)]
    assert [each for each in found if each] == []


def test_every_kind_of_neighbor_is_answered(service: Service) -> None:
    ir = {"metrics": [{"id": "order_count"}],
          "dimensions": [{"id": "purchase_date", "grain": "year"}, {"id": "customer_state"}]}
    answer = reaction_to(service, ir, [])
    assert isinstance(answer, Answered)
    refused = [
        each.changed for each in neighbors(ir, answer.table, LOADED)
        if not isinstance(reaction_to(service, each.ir, []), Answered)
    ]
    assert refused == []
    assert {each.kind for each in neighbors(ir, answer.table, LOADED)} == {"도시", "시간 단위", "값", "내림차순", "열로"}


def test_stopped_answer_and_value_outside_the_condition_are_problems() -> None:
    def answered(*values: str) -> Answered:
        columns = [Column(title="고객 주", kind="dimension"), Column(title="주문 수", kind="metric")]
        table = Table(columns=columns, rows=[[value, 1] for value in values], row_count=len(values), total=None)
        return Answered(dialog=None, ir={}, sql="", table=table, basis=[], conditions=[], notes=[])

    neighbor = Neighbor("값", "고객 주: RR", {}, only=["RR"])
    assert problem(neighbor, Failed(cause="bug", message=""))
    assert problem(neighbor, answered("RR", "SP"))
    assert problem(neighbor, answered())
    assert problem(neighbor, Failed(cause="no_ir", message="")) is None
    assert problem(neighbor, answered("RR")) is None
