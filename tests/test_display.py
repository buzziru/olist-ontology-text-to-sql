from decimal import Decimal
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compiler import compile_ir
from text_to_sql.display import display_value
from text_to_sql.ir import IR, Display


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
        ["고객 주(State)", "주문 수(단위: 건)", "상품 매출(단위: 천 헤알)"], [("SP", 1234, Decimal("5.7"))]
    )


def test_every_spread_column_is_displayed() -> None:
    ir = {"metrics": [AMOUNT], "dimensions": [STATE, YEAR], "spread": {"dimension": "year"}}
    compiled = compile_ir(IR.model_validate(ir), ONTOLOGY)
    names, [row] = compiled.displayed([("SP", 2017, Decimal(1000), 1), ("SP", 2018, Decimal(2000), 2)])
    assert names == ["고객 주(State)", "2017(단위: 천 헤알)", "2018(단위: 천 헤알)"]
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


class Ratio(NamedTuple):
    metric: dict[str, Any]
    value: float
    text: str


SHARE = {"id": "order_count", "name": "share", "calc": [{"type": "share"}]}
GROWTH = {"id": "order_count", "name": "growth", "calc": [
    {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "pct_change"}]}


@pytest.mark.parametrize("case", [
    Ratio({**SHARE, "display": {"decimals": 1}}, 0.4194, "41.9"),
    Ratio({**GROWTH, "display": {"decimals": 0}}, -0.126, "-13"),
    Ratio({"id": "late_delivery_rate", "display": {"decimals": 1}}, 0.0811, "8.1"),
    Ratio({**SHARE, "display": {"unit": "percent", "decimals": 1}}, 0.4194, "41.9"),
    Ratio({"id": "average_order_value", "display": {"decimals": 1}}, 137.754, "137.8"),
])
def test_decimals_of_a_ratio_are_those_of_its_percentage(case: Ratio) -> None:
    raw = {"metrics": [case.metric], "dimensions": [{"id": "purchase_date", "grain": "month", "name": "month"}]}
    _, [row] = compile_ir(IR.model_validate(raw), ONTOLOGY).displayed([("2018-01-01", case.value)])
    assert str(row[1]) == case.text


class Totalled(NamedTuple):
    ir: dict[str, Any]
    name: str


COUNT, TOP = {"id": "order_count"}, {"order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}}
MANY = {"having": [{"metric": "order_count", "op": ">", "value": 100}]}


@pytest.mark.parametrize("case", [
    Totalled({"totals": "all"}, "합계"),
    Totalled({"totals": "all", **TOP}, "전체"),
    Totalled({"totals": "all", **MANY}, "전체"),
    Totalled({"totals": "shown", **TOP}, "합계"),
    Totalled({"totals": "all", "metrics": [{"id": "average_order_value"}]}, "전체"),
    Totalled({"totals": "shown", "dimensions": [{"id": "product_category"}]}, "합계"),
    Totalled({"totals": "shown", "dimensions": [{"id": "product_category"}], **TOP}, "합계"),
    Totalled({"totals": "all", "dimensions": [{"id": "product_category"}]}, "전체"),
])
def test_only_the_sum_of_the_shown_rows_is_called_a_sum(case: Totalled) -> None:
    ir = IR.model_validate({"metrics": [COUNT], "dimensions": [STATE], **case.ir})
    assert compile_ir(ir, ONTOLOGY).total_name == case.name


ROUNDED = {**SHARE, "display": {"unit": "percent", "decimals": 1}}
MONTH = {"id": "purchase_date", "grain": "month", "name": "month"}


class Rounded(NamedTuple):
    metric: dict[str, Any]
    dimensions: list[dict[str, Any]]
    noted: bool


@pytest.mark.parametrize("case", [
    Rounded(ROUNDED, [STATE], True),
    Rounded(ROUNDED, [{"id": "product_category"}], False),
    Rounded({**ROUNDED, "calc": [{"type": "share", "within": ["month"]}]}, [MONTH, STATE], False),
    Rounded({"id": "repeat_customer_rate", "display": {"unit": "percent", "decimals": 1}}, [STATE], False),
])
def test_rounding_is_noted_only_when_the_shares_make_a_whole(case: Rounded) -> None:
    ir = IR.model_validate({"metrics": [case.metric], "dimensions": case.dimensions})
    assert any("100%" in note for note in compile_ir(ir, ONTOLOGY).notes) is case.noted


class ZeroWithin(NamedTuple):
    ir: dict[str, Any]
    places: tuple[int, ...] | None


@pytest.mark.parametrize("case", [
    ZeroWithin({"metrics": [COUNT]}, ()),
    ZeroWithin({"metrics": [SHARE]}, ()),
    ZeroWithin({"metrics": [{**SHARE, "calc": [{"type": "share", "within": ["month"]}]}]}, (0,)),
    ZeroWithin({"metrics": [{"id": "average_order_value"}]}, None),
    ZeroWithin({"metrics": [{**COUNT, "name": "all", "split_by": {"customer_state": None}}, COUNT]}, None),
    ZeroWithin({"metrics": [{**COUNT, "name": "all", "split_by": {"month": None}}, COUNT]}, None),
    ZeroWithin({"metrics": [{**COUNT, "name": "sold", "split_by": {"customer_state": "seller_state"}}]}, ()),
    ZeroWithin({"metrics": [COUNT], **TOP}, None),
    ZeroWithin({"metrics": [COUNT], **MANY}, None),
])
def test_a_pair_without_rows_is_zero_only_for_counts_and_sums(case: ZeroWithin) -> None:
    ir = IR.model_validate({"dimensions": [MONTH, STATE], **case.ir})
    assert compile_ir(ir, ONTOLOGY).zero_within[0] == case.places
