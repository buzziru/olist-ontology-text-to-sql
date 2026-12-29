"""지표 열의 관계를 IR에서 구한 결과."""

from typing import Any, NamedTuple

import pytest
from rule_sql import LOADED

from text_to_sql.adds_up import makes_whole
from text_to_sql.ir import IR
from text_to_sql.roles import has_mean, is_change, is_signed, role_of

SALES = {"id": "product_amount"}
CHANGE = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month"}
ONLY_SP = [{"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}]


def by(dimension: str, *metrics: dict[str, Any], **rest: object) -> IR:
    dates = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-02-01"}
    return IR.model_validate({"metrics": metrics, "dimensions": [{"id": dimension}], "filters": [dates], **rest})


@pytest.mark.parametrize("output", ["difference", "previous"])
def test_change_belongs_to_the_same_metric(output: str) -> None:
    ir = by("product_category", {**SALES, "name": "change", "calc": [{**CHANGE, "output": output}]}, SALES)
    assert (role_of(ir, 0), role_of(ir, 1)) == ((output, 1), None)


def test_other_conditions_are_another_metric() -> None:
    change = {**SALES, "name": "change", "calc": [{**CHANGE, "output": "difference"}]}
    ir = by("product_category", {**SALES, "name": "sp", "filters": ONLY_SP}, change)
    assert role_of(ir, 1) is None


@pytest.mark.parametrize("output", ["difference", "pct_change", "previous"])
def test_difference_and_growth_rate_are_signed(output: str) -> None:
    ir = by("product_category", SALES, {**SALES, "name": "change", "calc": [{**CHANGE, "output": output}]})
    assert (is_signed(ir, 0), is_signed(ir, 1)) == (False, output != "previous")


def test_columns_shown_in_other_units_have_no_role() -> None:
    change = {**SALES, "name": "change", "calc": [{**CHANGE, "output": "difference"}], "display": {"unit": "thousand"}}
    assert role_of(by("product_category", SALES, change), 1) is None
    assert role_of(by("product_category", {**SALES, "display": {"unit": "thousand"}}, change), 1) == ("difference", 0)


def test_a_ratio_is_a_percentage_with_or_without_the_unit() -> None:
    late = {"id": "late_delivery_rate"}
    change = {**late, "name": "change", "calc": [{**CHANGE, "output": "difference"}], "display": {"unit": "percent"}}
    assert role_of(by("customer_state", late, change), 1) == ("difference", 0)
    assert role_of(by("customer_state", {**late, "display": {"decimals": 1}}, change), 1) == ("difference", 0)


def test_growth_rate_has_no_role() -> None:
    ir = by("product_category", SALES, {**SALES, "name": "rate", "calc": [{**CHANGE, "output": "pct_change"}]})
    assert (role_of(ir, 1), is_change(ir, 1), makes_whole(ir, 1, LOADED)) == (None, False, False)


BY_SELLER = {**SALES, "name": "sold", "split_by": {"customer_state": "seller_state"}}
ALL_STATES = {"id": "order_count", "name": "all", "split_by": {"customer_state": None}}


class Whole(NamedTuple):
    ir: IR
    whole: bool


@pytest.mark.parametrize("case", [
    Whole(by("product_category", SALES), True),
    Whole(by("product_category", {**SALES, "calc": [{"type": "share"}], "name": "share"}), True),
    Whole(by("product_category", {**SALES, "calc": [{**CHANGE, "output": "difference"}], "name": "change"}), True),
    Whole(by("product_category", SALES, order_by=[{"by": "product_amount"}], limit={"n": 3}), False),
    Whole(by("product_category", {"id": "order_count"}), False),
    Whole(by("customer_state", {"id": "order_count"}), True),
    Whole(by("customer_state", {"id": "average_order_value"}), False),
    Whole(by("customer_state", ALL_STATES, {"id": "order_count"}), False),
    Whole(by("customer_state", BY_SELLER, SALES), True),
])
def test_rows_add_up_only_when_none_is_missing_or_counted_twice(case: Whole) -> None:
    assert makes_whole(case.ir, 0, LOADED) is case.whole


@pytest.mark.parametrize("case", [
    Whole(by("customer_state", {"id": "customer_count"}), True),
    Whole(by("customer_state", {"id": "average_order_value"}), False),
    Whole(by("customer_state", {**SALES, "calc": [{"type": "running_total", "largest_first": True}], "name": "total"}), False),
    Whole(by("customer_state", SALES, order_by=[{"by": "product_amount"}], limit={"n": 3}), False),
    Whole(by("customer_state", SALES, having=[{"dimension": "customer_state", "op": "!=", "value": "SP"}]), True),
    Whole(by("customer_state", SALES, having=[{"metric": "product_amount", "op": ">", "value": 10}]), False),
    Whole(by("customer_state", ALL_STATES, {"id": "order_count"}), False),
])
def test_only_plain_sums_and_counts_have_a_mean(case: Whole) -> None:
    assert has_mean(case.ir, 0, LOADED) is case.whole
