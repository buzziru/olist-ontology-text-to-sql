import json
from collections.abc import Iterator
from typing import Any, NamedTuple

import duckdb
import pytest
from eval_set import EVAL
from rule_sql import LOADED as ONTOLOGY
from show_answers import Record, changes, description, differences, gold_rows, regraded, show

from text_to_sql.baseline import run_select
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Run
from text_to_sql.ir import IR

GOLDS = gold_rows(EVAL)
AMOUNT = {"id": "product_amount"}
BY_STATE = [{"id": "customer_state"}, {"id": "product_category"}]


def ir(**parts: object) -> IR:
    return IR.model_validate({"metrics": [AMOUNT], **parts})


def answer(raw: dict[str, Any]) -> str:
    return json.dumps({"kind": "answer", "ir": raw}, ensure_ascii=False)


def record(id_: str, *texts: str, right: bool = False, **parts: object) -> Record:
    row = GOLDS[id_]
    return {
        "id": id_, "method": "ir", "round": 1, "sentence": row.get("sentence") or row["sentences"][0],
        "expected": row["kind"], "got": "answer" if texts else None, "right": right, "stopped": None,
        "attempts": [{"text": text, "problems": [], "doubts": []} for text in texts], **parts,
    }


@pytest.fixture(scope="module")
def run() -> Iterator[Run]:
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        yield lambda sql: run_select(con, sql)


def regraded_rights(records: list[Record], run: Run) -> list[bool | None]:
    return [None if new is None else new["right"] for _, new in regraded(records, GOLDS, run, ONTOLOGY)]


def test_names_and_order_are_not_differences() -> None:
    gold = ir(dimensions=BY_STATE)
    same = IR.model_validate({"metrics": [{**AMOUNT, "name": "매출"}], "dimensions": BY_STATE[::-1]})
    assert differences(same, [gold]) == ["IR 일치"]


class Difference(NamedTuple):
    changed: dict[str, Any]
    lines: list[str]


@pytest.mark.parametrize("case", [
    Difference(
        {"metrics": [{"id": "order_count"}]}, ['정답 metrics.id: "product_amount"', '답 metrics.id: "order_count"']
    ),
    Difference({"metrics": [{**AMOUNT, "display": {"decimals": 0}}]}, ['답 metrics.display: {"decimals": 0}']),
    Difference({"dimensions": BY_STATE}, ['답 dimensions: [{"id": "customer_state"}, {"id": "product_category"}]']),
])
def test_only_the_differing_part_is_shown(case: Difference) -> None:
    assert differences(ir(**case.changed), [ir()]) == case.lines


def test_nearest_gold_is_compared() -> None:
    far = ir(metrics=[{"id": "order_count"}], dimensions=BY_STATE)
    assert differences(ir(), [far, ir()]) == ["IR 일치"]


def test_a_matching_gold_wins_over_a_shorter_difference() -> None:
    order = [{"by": "product_amount", "direction": "desc"}, {"by": "customer_state"}, {"by": "product_category"}]
    same = ir(dimensions=BY_STATE, order_by=order)
    near = ir(dimensions=BY_STATE, order_by=order, metrics=[{**AMOUNT, "display": {"decimals": 0}}])
    assert differences(same, [near, same])[0] == "IR 일치"


@pytest.mark.parametrize(("id_", "text", "part"), [
    ("T05", answer({"metrics": [AMOUNT]}), "답: "),
    ("D02", '{"kind": "reject", "missing": ["환율"], "reason": "없다"}', "환율"),
    ("D02", "JSON이 아닌 글", "JSON이 아닌 글"),
])
def test_answers_that_cannot_be_compared_are_shown_whole(id_: str, text: str, part: str) -> None:
    lines = description(record(id_, text), GOLDS[id_])
    assert part in lines[-1]
    assert "IR 일치" not in lines


def test_problems_are_shown_when_no_answer_passed() -> None:
    failed = record("D02", "틀린 글", got=None)
    failed["attempts"][0]["problems"] = ["없는 id"]
    assert "걸린 것: 없는 id" in description(failed, GOLDS["D02"])


def test_rounds_that_failed_the_same_way_are_shown_once(capsys: pytest.CaptureFixture[str]) -> None:
    text = answer({"metrics": [{"id": "review_count"}]})
    named = answer({"metrics": [{"id": "review_count", "name": "리뷰"}]})
    show([record("D02", text), record("D02", named, round=2)], GOLDS)
    assert "- 1회 틀림, 2회 틀림" in capsys.readouterr().out


def test_changes_compare_shares_of_the_same_question() -> None:
    before = [record("D02", right=True), record("D23", right=False), record("D24", right=True)]
    after = [record("D02", right=right, round=round_) for round_, right in enumerate([True, False, False], start=1)]
    after += [record("D23", right=True), record("D24", right=True)]
    assert [str(change) for change in changes(after, before)] == ["D02 1/1→1/3", "D23 0/1→1/1"]
    with pytest.raises(SystemExit, match="함께 든 문항이 없다"):
        changes(after, [{**row, "sentence": "바뀐 문장"} for row in before])


def test_saved_answers_go_through_todays_checks_and_grading(run: Run) -> None:
    right = answer(GOLDS["D02"]["ir"][0])
    wrong = answer({"metrics": [{"id": "review_count"}]})
    invalid = answer({"metrics": [{"id": "없는_지표"}]})
    records = [
        record("D02", right), record("D02", wrong, right=True, round=2),
        record("D02", invalid, right, round=3), record("D02", invalid, round=4),
        record("D02", right, round=5, sentence="바뀐 문장"), record("D02", right, round=6, method="sql"),
    ]
    assert regraded_rights(records, run) == [True, False, True, None, None]


def test_answers_that_todays_code_would_ask_again_are_unknown(run: Run) -> None:
    gold = GOLDS["D17"]["ir"][0]
    doubted = answer({**gold, "filters": [item for item in gold["filters"] if item["kind"] == "time_range"]})
    records = [record("D17", doubted), record("D17", doubted, answer(gold), round=2)]
    assert regraded_rights(records, run) == [None, True]


def test_chained_turns_follow_the_regraded_answers(run: Run) -> None:
    first, second = answer(GOLDS["MD02-1"]["ir"][0]), answer(GOLDS["MD02-2"]["ir"][0])
    failed = answer({"metrics": [{"id": "없는_지표"}]})
    good = [record("MD02-1", first, chained=True), record("MD02-2", second, second, chained=True)]
    lost = [record("MD02-1", failed, chained=True, round=2), record("MD02-2", second, second, chained=True, round=2)]
    stopped = [
        record("MD02-1", failed, failed, chained=True, round=3),
        record("MD02-2", second, second, chained=True, round=3),
    ]
    assert regraded_rights([*good, *lost, *stopped], run) == [True, True, None, None, False, False]
