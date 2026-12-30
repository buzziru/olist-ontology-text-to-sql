"""서버가 분자와 분모를 더해도 질문이 받을 행과 값이 그대로인지 실제 DB에서 본다."""

import math
from typing import Any

import duckdb
import pytest
from rule_sql import LOADED

from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.originals import compiled_with, with_originals
from text_to_sql.service import Cell, Table, finished, table_of
from text_to_sql.validate import Problems, validate

type Item = dict[str, Any]

STATE: Item = {"id": "customer_state"}
SELLER_STATE: Item = {"id": "seller_state"}
MONTH: Item = {"id": "purchase_date", "grain": "month"}
Y17: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
Y18: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}
VOUCHER: Item = {"kind": "dimension", "dimension": {"id": "payment_type"}, "op": "=", "value": "voucher"}
SP: Item = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
RR: Item = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "RR"}
CANCELED: Item = {"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}
GRADE: Item = {"per": "seller", "metric": "product_amount", "ntile": 4, "filters": [Y17], "name": "grade"}
ORDER_GRADE: Item = {"per": "seller", "metric": "order_count", "ntile": 10, "filters": [Y17], "name": "order_grade"}
RATE_GRADE: Item = {"per": "seller", "metric": "late_delivery_rate", "ntile": 4, "name": "rate_grade"}
ORDERS: Item = {"id": "order_count"}
AMOUNT: Item = {"id": "product_amount"}
LATE: Item = {"id": "late_delivery_rate"}


def over(metric: str, **rest: object) -> list[Item]:
    return [{"type": "divide", "metric": metric, **rest}]


def ir_of(metrics: list[Item], by: list[Item], **rest: object) -> Item:
    return {"metrics": metrics, "dimensions": by, **rest}


BY_DAY: Item = {"dimension": "purchase_date", "grain": "day"}

RATIOS: dict[str, Item] = {
    "기간마다 구한 비율의 평균": ir_of([{**LATE, "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}}], [STATE], filters=[Y17]),
    "분자만 다른 차원으로 나눔": ir_of(
        [{**AMOUNT, "name": "r", "split_by": {"customer_state": "seller_state"}, "calc": over("product_amount")}], [STATE]),
    "분모만 다른 차원으로 나눔": ir_of(
        [{**AMOUNT, "name": "r", "calc": over("product_amount", split_by={"customer_state": "seller_state"})}], [STATE]),
    "SP의 몇 배": ir_of([{**AMOUNT, "name": "r", "calc": over("product_amount", filters=[SP], split_by={"customer_state": None})}], [STATE]),
    "한 해의 앞 해 대비": ir_of([{**ORDERS, "name": "r", "filters": [Y18], "calc": over("order_count", filters=[Y17])}], [STATE]),
    "하루 최대의 하루 평균 대비": ir_of(
        [{**ORDERS, "name": "r", "each": {**BY_DAY, "stat": "max"}, "calc": over("order_count", each={**BY_DAY, "stat": "avg"})}], [STATE], filters=[Y17]),
    "늦은 주문의 평균 점수 대비": ir_of(
        [{"id": "average_review_score", "name": "r", "filters": [{"kind": "segment", "rule": "late_delivery"}],
          "calc": over("average_review_score")}], [STATE]),
    "배송비 비율": ir_of([{"id": "freight_amount", "name": "r", "calc": over("product_amount")}], [STATE]),
    "순서를 정한 상위": ir_of(
        [{**ORDERS, "name": "r", "orders": "all", "filters": [CANCELED], "calc": over("order_count", orders="all")}], [{"id": "customer_city"}],
        order_by=[{"by": "r", "direction": "desc"}], limit={"n": 10}),
    "작은 쪽부터의 상위": ir_of(
        [{**ORDERS, "name": "r", "filters": [VOUCHER], "calc": over("order_count")}], [{"id": "customer_city"}],
        order_by=[{"by": "r", "direction": "asc"}], limit={"n": 10}),
    "결과를 고른 비중": ir_of(
        [{**ORDERS, "name": "r", "filters": [VOUCHER], "calc": [{"type": "share"}]}], [STATE], having=[{"metric": "order_count", "op": ">=", "value": 500}]),
    "묶음 안의 비중": ir_of([{**ORDERS, "name": "r", "calc": [{"type": "share", "within": ["customer_state"]}]}], [STATE, SELLER_STATE]),
    "차원 없는 비율": ir_of([LATE], []),
    "두 차원의 비율과 합계": ir_of([LATE], [STATE, MONTH], filters=[Y17], totals="all"),
}

GRADES: dict[str, Item] = {
    "다른 차원과 함께": ir_of([ORDERS], [GRADE, STATE], filters=[Y17]),
    "등급 둘": ir_of([{"id": "seller_count"}], [GRADE, ORDER_GRADE], filters=[Y17]),
    "개체와 함께": ir_of([ORDERS], [{"id": "seller"}, GRADE], filters=[Y17]),
    "다른 기간의 결과": ir_of([AMOUNT], [GRADE], filters=[Y18]),
    "행이 적은 결과": ir_of([ORDERS], [GRADE], filters=[RR]),
    "없는 조합이 있는 상위": ir_of(
        [{**ORDERS, "name": "v", "filters": [VOUCHER]}], [GRADE, {"id": "product_category"}],
        order_by=[{"by": "v", "direction": "asc"}], limit={"n": 10}),
    "모든 상태의 주문": ir_of([{**ORDERS, "orders": "all"}], [GRADE, STATE]),
    "비율로 매긴 등급": ir_of([ORDERS], [RATE_GRADE]),
    "합계 행이 있음": ir_of([ORDERS], [GRADE], filters=[Y17], totals="all"),
}


def compared(raw: Item) -> tuple[Table, Table]:
    """원래 IR의 표와 화면에 보일 표."""
    ir = IR.model_validate(raw)
    assert validate(ir, LOADED) == Problems(missing=[], rejected=[])
    filled = with_originals(ir, LOADED)
    plain, compiled = compile_ir(ir, LOADED), compiled_with(filled, ir, LOADED)
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        before = table_of(plain, con.execute(plain.sql()).fetchall(), ir, LOADED)
        table, _, _ = finished(con.execute(compiled.sql()).fetchall(), filled, compiled, LOADED)
    return before, table


def is_same(one: Cell, other: Cell) -> bool:
    if isinstance(one, float) and isinstance(other, int | float):
        return math.isclose(one, other, rel_tol=1e-9)
    return one == other


@pytest.mark.parametrize("name", RATIOS)
def test_rows_and_values_stay(name: str) -> None:
    before, table = compared(RATIOS[name])
    own = [place for place, column in enumerate(table.columns) if not column.is_added]
    rows = sorted(([row[place] for place in own] for row in table.rows), key=lambda row: str(row[:2]))
    assert len(rows) == len(before.rows)
    for row, old in zip(rows, sorted(before.rows, key=lambda row: str(row[:2])), strict=True):
        assert all(is_same(one, other) for one, other in zip(row, old, strict=True)), (row, old)


@pytest.mark.parametrize("name", sorted(RATIOS.keys() - {"기간마다 구한 비율의 평균", "결과를 고른 비중", "묶음 안의 비중"}))
def test_the_shown_parts_make_the_ratio(name: str) -> None:
    _, table = compared(RATIOS[name])
    assert [column.is_added for column in table.columns[-3:]] == [True, True, False]
    for row in table.rows:
        whole, part, ratio = row[-3:]
        if isinstance(ratio, float):
            assert isinstance(whole, int | float) and isinstance(part, int | float)
            assert ratio == pytest.approx(part / whole)


def test_an_average_of_monthly_ratios_has_no_parts() -> None:
    _, table = compared(RATIOS["기간마다 구한 비율의 평균"])
    assert not any(column.is_added for column in table.columns)


@pytest.mark.parametrize("name", [
    "분자만 다른 차원으로 나눔", "분모만 다른 차원으로 나눔", "SP의 몇 배", "한 해의 앞 해 대비",
    "하루 최대의 하루 평균 대비", "늦은 주문의 평균 점수 대비", "배송비 비율",
])
def test_only_a_part_of_the_whole_is_drawn_in_it(name: str) -> None:
    _, table = compared(RATIOS[name])
    assert [column.made_of for column in table.columns if column.made_of] == []


def test_rows_start_from_the_largest_denominator_that_differs() -> None:
    _, freight = compared(RATIOS["배송비 비율"])
    amounts = [row[1] for row in freight.rows if isinstance(row[1], float)]
    assert freight.columns[1].title.startswith("상품 매출") and amounts == sorted(amounts, reverse=True)
    _, times = compared(RATIOS["SP의 몇 배"])
    ratios = [row[-1] for row in times.rows if isinstance(row[-1], float)]
    assert ratios == sorted(ratios, reverse=True)


@pytest.mark.parametrize("name", GRADES)
def test_grades_only_change_their_names(name: str) -> None:
    before, table = compared(GRADES[name])
    grades = [place for place, item in enumerate(GRADES[name]["dimensions"]) if "ntile" in item]
    assert [column.title for column in table.columns] == [column.title for column in before.columns]
    assert len(table.rows) == len(before.rows) and table.total == before.total
    for row, old in zip(table.rows, before.rows, strict=True):
        for place, (value, number) in enumerate(zip(row, old, strict=True)):
            assert is_same(value, number) if place not in grades or number is None else str(value).startswith(f"{number}등급 (")


@pytest.mark.parametrize("name", ["다른 차원과 함께", "다른 기간의 결과", "행이 적은 결과", "없는 조합이 있는 상위", "개체와 함께"])
def test_the_range_is_of_the_grade_and_not_of_the_rows(name: str) -> None:
    _, table = compared(GRADES[name])
    place = next(place for place, item in enumerate(GRADES[name]["dimensions"]) if "ntile" in item)
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        ends = con.execute("""
            WITH s AS (SELECT seller_id, SUM(price) AS v FROM gold.fact_order_items
                       WHERE order_status = 'delivered' AND YEAR(purchased_at) = 2017 GROUP BY 1),
            g AS (SELECT v, NTILE(4) OVER (ORDER BY v DESC, seller_id) AS n FROM s)
            SELECT n, MIN(v), MAX(v) FROM g GROUP BY 1 ORDER BY 1""").fetchall()

    def told(value: float) -> str:
        return f"{value:,.0f}" if value >= 100 else f"{value:,.2f}".rstrip("0").rstrip(".")

    names = {f"{number}등급 ({told(low)}~{told(high)}헤알)" for number, low, high in ends}
    assert {row[place] for row in table.rows if row[place] is not None} <= names


def test_the_names_of_ten_grades_are_in_order() -> None:
    _, table = compared(GRADES["등급 둘"])
    assert [name.partition("등급")[0] for name in table.columns[1].names] == [str(number) for number in range(1, 11)]


def test_the_range_of_a_ratio_is_in_percent() -> None:
    _, table = compared(GRADES["비율로 매긴 등급"])
    assert all(str(row[0]).endswith("%)") for row in table.rows if row[0] is not None)
