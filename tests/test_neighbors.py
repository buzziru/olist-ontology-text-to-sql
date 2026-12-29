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
from text_to_sql.service import Answered, Column, Failed, Reaction, Service, Table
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
        yield Service(con, LOADED, Scripted(), KEY)


def reaction_to(service: Service, ir: dict[str, Any], before: list[dict[str, Any]]) -> Reaction:
    texts = [json.dumps({"kind": "answer", "ir": each}) for each in [*before, ir]]
    service.llm = Scripted(*[texts[-1]] * 3)
    dialog = sign([Said(question="앞 질문", text=text) for text in texts[:-1]], KEY) if before else None
    return drawn(service.react("질문", dialog), "s")[0].reaction


def problem(neighbor: Neighbor, reaction: Reaction) -> str | None:
    """답이나 거절이 아니거나, 조건이 뺀 값이 결과에 있으면 그 까닭."""
    if isinstance(reaction, Failed):
        return None if reaction.cause == "no_ir" else f"{neighbor.changed}: {reaction.cause}"
    assert isinstance(reaction, Answered)
    if neighbor.only is None or reaction.table.across:
        return None
    others = {row[neighbor.place] for row in reaction.table.rows} - set(neighbor.only)
    return f"{neighbor.changed}: 조건 밖의 값 {others}" if others else None


@pytest.mark.parametrize("asked", ASKED)
def test_neighbor_of_an_asked_question_is_answered_or_refused(service: Service, asked: str) -> None:
    ir, before = ASKED[asked]
    answer = reaction_to(service, ir, before)
    assert isinstance(answer, Answered)
    rows = [] if answer.table.across else answer.table.rows
    found = [problem(each, reaction_to(service, each.ir, before)) for each in neighbors(ir, rows, LOADED)]
    assert [each for each in found if each] == []


def test_stopped_answer_and_value_outside_the_condition_are_problems() -> None:
    def answered(*values: str) -> Answered:
        columns = [Column(title="고객 주", kind="dimension"), Column(title="주문 수", kind="metric")]
        table = Table(columns=columns, rows=[[value, 1] for value in values], row_count=len(values), total=None)
        return Answered(dialog=None, ir={}, sql="", table=table, basis=[], conditions=[], notes=[])

    neighbor = Neighbor("고객 주: RR", {}, only=["RR"])
    assert problem(neighbor, Failed(cause="bug", message=""))
    assert problem(neighbor, answered("RR", "SP"))
    assert problem(neighbor, Failed(cause="no_ir", message="")) is None
    assert problem(neighbor, answered("RR")) is None
