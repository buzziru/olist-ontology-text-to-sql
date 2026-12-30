"""지표 열의 관계를 IR에서 구한 결과."""

from typing import Any, NamedTuple

import pytest
from rule_sql import LOADED

from text_to_sql.adds_up import makes_whole
from text_to_sql.ir import IR
from text_to_sql.roles import compared_with, has_mean, is_change, is_signed, parts_of, role_of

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


DAYS = {"id": "average_delivery_days"}
PREVIOUS = {**SALES, "name": "previous", "calc": [{**CHANGE, "output": "previous"}]}
GROWTH = {**SALES, "name": "growth", "calc": [{**CHANGE, "output": "pct_change"}]}


def within(start: str, end: str) -> dict[str, Any]:
    return {"kind": "time_range", "dimension": "purchase_date", "start": start, "end": end}


def score(op: str, value: object) -> dict[str, Any]:
    return {"kind": "dimension", "dimension": {"id": "review_score"}, "op": op, "value": value}


def split(metric: dict[str, Any], *conditions: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**metric, "name": f"part_{place}", "filters": [one]} for place, one in enumerate(conditions)]


YEAR = {**CHANGE, "unit": "year"}
LAST_YEAR = {**SALES, "name": "last_year", "calc": [{**YEAR, "output": "previous"}]}
YEAR_GROWTH = {**SALES, "name": "year_growth", "calc": [{**YEAR, "output": "pct_change"}]}
WHOLE = {"split_by": {"customer_state": None}}
LATE = [{"kind": "segment", "rule": "late_delivery"}]
IN_TIME = [{**LATE[0], "negate": True}]
RATE = {"id": "order_count", "filters": LATE, "calc": [{"type": "divide", "metric": "order_count"}]}
WHOLE_RATE = {**RATE, **WHOLE, "name": "all", "calc": [{"type": "divide", "metric": "order_count", **WHOLE}]}
PART = {**RATE, "name": "part", "calc": [{"type": "divide", "metric": "order_count", **WHOLE}]}
MIDDLE = {"aggregate": "median", "per": "order", "of": {"metric": "freight_amount"}, "name": "middle"}


def state(op: str, value: object) -> dict[str, Any]:
    return {"kind": "dimension", "dimension": {"id": "seller_state"}, "op": op, "value": value}


def rate_of(name: str, condition: dict[str, Any]) -> dict[str, Any]:
    divide = {"type": "divide", "metric": "order_count", "filters": [condition]}
    return {"id": "order_count", "name": name, "filters": [*LATE, condition], "calc": [divide]}


FIRST, SECOND = within("2018-01-01", "2018-01-16"), within("2018-01-16", "2018-02-01")


class Compared(NamedTuple):
    metrics: list[dict[str, Any]]
    place: int
    found: tuple[int, int] | None


@pytest.mark.parametrize("case", [
    Compared([PREVIOUS, SALES], 0, (1, 0)),
    Compared([PREVIOUS, SALES, GROWTH], 2, (1, 0)),
    Compared([SALES, GROWTH], 1, None),
    Compared([DAYS, {**DAYS, "name": "all", "split_by": {"customer_state": None}}], 0, (0, 1)),
    Compared([DAYS, {**DAYS, "name": "all", "split_by": {"customer_state": None}}], 1, (0, 1)),
    Compared([SALES, {**SALES, "name": "all", "split_by": {"customer_state": None}}], 0, None),
    Compared([PREVIOUS, LAST_YEAR, SALES, YEAR_GROWTH], 3, (2, 1)),
    Compared([LAST_YEAR, PREVIOUS, SALES, GROWTH], 3, (2, 1)),
    Compared([LAST_YEAR, PREVIOUS, SALES], 1, (2, 1)),
    Compared([PREVIOUS, SALES, YEAR_GROWTH], 2, None),
    Compared([{**RATE, "name": "rate"}, WHOLE_RATE], 0, (0, 1)),
    Compared([{**RATE, "name": "rate"}, WHOLE_RATE], 1, (0, 1)),
    Compared([PART, WHOLE_RATE], 0, None),
    Compared([rate_of("one", FIRST), rate_of("other", SECOND)], 0, (1, 0)),
    Compared([rate_of("one", state("=", "SP")), rate_of("other", state("=", "RJ"))], 1, (0, 1)),
    Compared([rate_of("one", FIRST), {**rate_of("other", SECOND), "calc": [{"type": "divide", "metric": "order_count"}]}], 0, None),
    Compared([MIDDLE, {**MIDDLE, **WHOLE, "name": "all"}], 0, (0, 1)),
    Compared(split(MIDDLE, state("=", "SP"), state("=", "RJ")), 0, (0, 1)),
    Compared(split(DAYS, state("=", "SP"), state("!=", "SP")), 0, (0, 1)),
    Compared(split(DAYS, state("in", ["SP", "RJ"]), state("not_in", ["SP", "RJ", "MG"])), 1, (0, 1)),
    Compared(split(DAYS, state("=", "SP"), state("!=", "RJ")), 0, None),
    Compared(split(DAYS, state("!=", "SP"), state("!=", "RJ")), 0, None),
    Compared(split(DAYS, *LATE, *IN_TIME), 0, (0, 1)),
    Compared(split(SALES, FIRST, SECOND), 0, (1, 0)),
    Compared(split(SALES, SECOND, FIRST), 0, (0, 1)),
    Compared(split(SALES, FIRST, within("2018-01-10", "2018-02-01")), 0, None),
    Compared(split(DAYS, score("<=", 2), score(">", 2)), 0, (0, 1)),
    Compared(split(DAYS, score("<=", 2), score(">=", 2)), 0, None),
    Compared(split(SALES, score("<=", 2), score(">", 2)), 0, None),
    Compared([SALES, DAYS], 0, None),
])
def test_values_that_are_read_side_by_side(case: Compared) -> None:
    assert compared_with(by("customer_state", *case.metrics), case.place, LOADED) == case.found


class Parted(NamedTuple):
    metrics: list[dict[str, Any]]
    found: tuple[int, ...]


ORDERED = {"id": "order_count"}
HOUR = {"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "hour"}, "op": "between"}


@pytest.mark.parametrize("case", [
    Parted(split(ORDERED, score("<", 3), score("=", 3), score(">", 3)), (0, 1, 2)),
    Parted(split(ORDERED, score("in", [1, 2]), score("between", [3, 5])), (0, 1)),
    Parted(split(ORDERED, score("=", 5), score("!=", 5)), (0, 1)),
    Parted(split(ORDERED, score("<=", 3), score("=", 3), score(">", 3)), ()),
    Parted(split(DAYS, score("<", 3), score(">=", 3)), ()),
    Parted(split(ORDERED, FIRST, SECOND), ()),
    Parted(split(ORDERED, {**HOUR, "value": [0, 11]}, {**HOUR, "value": [12, 23]}), (0, 1)),
    Parted(split({"id": "customer_count"}, {**HOUR, "value": [0, 11]}, {**HOUR, "value": [12, 23]}), ()),
    Parted([ORDERED, *split(ORDERED, score("<", 3))], ()),
])
def test_parts_do_not_overlap(case: Parted) -> None:
    assert parts_of(by("customer_state", *case.metrics), 0, LOADED) == case.found
