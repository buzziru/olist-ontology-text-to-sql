from decimal import Decimal
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compiler import compile_ir
from text_to_sql.display import display_value
from text_to_sql.ir import IR, Display
from text_to_sql.validate import validate


class Shown(NamedTuple):
    value: int | float | Decimal | None
    display: dict[str, Any]
    text: str


CASES = {
    "천 단위": Shown(Decimal("63286.67"), {"unit": "thousand", "decimals": 1}, "63.3"),
    "만 단위": Shown(63286, {"unit": "ten_thousand"}, "6.3286"),
    "백만 단위": Shown(10577147.11, {"unit": "million", "decimals": 2}, "10.58"),
    "퍼센트": Shown(0.3399900800595133, {"unit": "percent", "decimals": 1}, "34.0"),
    "자릿수를 말하지 않은 퍼센트": Shown(0.11519, {"unit": "percent"}, "11.5"),
    "5는 올림": Shown(2.5, {"decimals": 0}, "3"),
    "음수의 5": Shown(-2.5, {"decimals": 0}, "-3"),
    "백의 자리": Shown(1250, {"decimals": -2}, "1300"),
    "빈 값": Shown(None, {"decimals": 1}, "None"),
    "참거짓": Shown(True, {"decimals": 1}, "True"),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_value_is_scaled_then_rounded(case: Shown) -> None:
    assert str(display_value(case.value, Display.model_validate(case.display))) == case.text


def test_display_without_anything_to_change_is_rejected() -> None:
    with pytest.raises(ValidationError, match="unit이나 decimals"):
        Display()


AMOUNT = {"id": "product_amount", "display": {"unit": "thousand", "decimals": 1}}
STATE, YEAR = {"id": "customer_state"}, {"id": "purchase_date", "grain": "year", "name": "year"}


def test_only_the_displayed_column_changes() -> None:
    ir = {"metrics": [{"id": "customer_count", "hidden": True}, {"id": "order_count"}, AMOUNT], "dimensions": [STATE],
          "order_by": [{"by": "customer_count"}]}
    compiled = compile_ir(IR.model_validate(ir), ONTOLOGY)
    rows = [("SP", 1234, Decimal("5678.9"))]
    assert compiled.shown(rows) == (["customer_state", "order_count", "product_amount"], rows)
    assert compiled.displayed(rows) == (
        ["customer_state", "order_count", "product_amount(단위: 천)"], [("SP", 1234, Decimal("5.7"))]
    )


def test_every_spread_column_is_displayed() -> None:
    ir = {"metrics": [AMOUNT], "dimensions": [STATE, YEAR], "spread": {"dimension": "year"}}
    compiled = compile_ir(IR.model_validate(ir), ONTOLOGY)
    names, [row] = compiled.displayed([("SP", 2017, Decimal(1000), 1), ("SP", 2018, Decimal(2000), 2)])
    assert names == ["customer_state", "2017(단위: 천)", "2018(단위: 천)"]
    assert row == ("SP", Decimal("1.0"), Decimal("2.0"))


def test_the_condition_and_the_query_use_the_unchanged_value() -> None:
    ir = {"metrics": [{"id": "product_amount"}], "dimensions": [STATE],
          "having": [{"column": "product_amount", "op": ">=", "value": 5000}]}
    plain = compile_ir(IR.model_validate(ir), ONTOLOGY)
    shown = compile_ir(IR.model_validate({**ir, "metrics": [AMOUNT]}), ONTOLOGY)
    assert (plain.sql(), plain.conditions) == (shown.sql(), shown.conditions)


class Noted(NamedTuple):
    calc: list[dict[str, Any]]
    display: dict[str, Any] | None
    rest: dict[str, Any]
    is_noted: bool


SHARE: dict[str, Any] = {"type": "share"}
PERCENT = {"unit": "percent"}
NOTED = {
    "퍼센트": Noted([SHARE], PERCENT, {}, True),
    "자릿수만": Noted([SHARE], {"decimals": 2}, {}, True),
    "반올림하지 않음": Noted([SHARE], None, {}, False),
    "비중이 아닌 비율": Noted([{"type": "divide", "metric": "order_count"}], PERCENT, {}, False),
    "누적 비중": Noted([SHARE, {"type": "running_total", "along": "year"}], PERCENT, {}, False),
    "상위 몇 개": Noted([SHARE], PERCENT, {"limit": {"n": 1}, "order_by": [{"by": "비율"}]}, False),
}


@pytest.mark.parametrize("case", NOTED.values(), ids=NOTED.keys())
def test_rounded_shares_say_that_the_sum_can_differ(case: Noted) -> None:
    metric = {"id": "product_amount", "name": "비율", "calc": case.calc, "display": case.display}
    notes = compile_ir(IR.model_validate({"metrics": [metric], "dimensions": [YEAR], **case.rest}), ONTOLOGY).notes
    assert any("100%와 조금 다를 수 있다" in note for note in notes) == case.is_noted


class PercentUse(NamedTuple):
    metric: dict[str, Any]
    is_ratio: bool


CHANGE = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year"}
PER_ORDER = {"name": "값", "aggregate": "median", "per": "order"}
PERCENT_USES = {
    "비율 지표": PercentUse({"id": "late_delivery_rate"}, True),
    "비중": PercentUse({"id": "product_amount", "name": "값", "calc": [SHARE]}, True),
    "증감률": PercentUse({"id": "product_amount", "name": "값", "calc": [
        {**CHANGE, "output": "pct_change"}]}, True),
    "개체마다 나눈 값": PercentUse(
        {**PER_ORDER, "of": {"metric": "freight_amount", "divide": {"metric": "product_amount"}}}, True),
    "금액": PercentUse({"id": "product_amount"}, False),
    "증감액": PercentUse({"id": "product_amount", "name": "값", "calc": [
        {**CHANGE, "output": "difference"}]}, False),
    "개체마다의 금액": PercentUse({**PER_ORDER, "of": {"metric": "freight_amount"}}, False),
}


@pytest.mark.parametrize("case", PERCENT_USES.values(), ids=PERCENT_USES.keys())
def test_percent_is_only_for_ratios(case: PercentUse) -> None:
    year = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}
    ir = IR.model_validate({"metrics": [{**case.metric, "display": PERCENT}], "dimensions": [STATE], "filters": [year]})
    assert [("비율에만" in problem) for problem in validate(ir, ONTOLOGY).rejected] == [True] * (not case.is_ratio)
