from typing import Any, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED

from text_to_sql.config import DB_PATH
from text_to_sql.dialog import turn_of
from text_to_sql.ir import IR
from text_to_sql.originals import compiled_with, with_originals
from text_to_sql.response import Answer
from text_to_sql.service import Table, finished, table_of
from text_to_sql.validate import Problems, validate

type Item = dict[str, Any]

STATE: Item = {"id": "customer_state"}
IN_2017: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
CANCELED: Item = {"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}
SHARE: Item = {"type": "share"}
LATE: Item = {"id": "late_delivery_rate"}
ORDERS: Item = {"id": "order_count"}
CANCEL_RATE: Item = {
    "id": "order_count", "orders": "all", "name": "취소율", "filters": [CANCELED],
    "calc": [{"type": "divide", "metric": "order_count", "orders": "all"}],
}
TOP: Item = {
    "id": "product_amount", "name": "상위 비중", "top": {"per": "seller", "n": 3},
    "calc": [{"type": "divide", "metric": "product_amount"}],
}
GRADE: Item = {"metric": "product_amount", "per": "seller", "ntile": 4, "filters": [IN_2017], "name": "등급"}


def asked(*metrics: Item, by: tuple[Item, ...] = (STATE,), **rest: object) -> Item:
    return {"metrics": [*metrics], "dimensions": [*by], **rest}


def answered(raw: Item) -> tuple[Table, list[str]]:
    ir = IR.model_validate(raw)
    assert validate(ir, LOADED) == Problems(missing=[], rejected=[])
    filled = with_originals(ir, LOADED)
    compiled = compiled_with(filled, ir, LOADED)
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        table, _, told = finished(table_of(compiled, con.execute(compiled.sql()).fetchall(), filled.ir, LOADED), filled, compiled, LOADED)
    return table, told


class Shown(NamedTuple):
    asked: Item
    titles: list[str]
    added: list[int]
    made_of: tuple[int, int] | None


@pytest.mark.parametrize("case", [
    Shown(asked(TOP), ["상품 매출", "상위 판매자 3개의 상품 매출", "상위 비중"], [1, 2], (2, 1)),
    Shown(asked(LATE), ["배송일 기록 주문 수", "지연 주문 수", "배송 지연율"], [1, 2], (2, 1)),
    Shown(asked({"id": "repeat_rate_within", "params": {"days": 90}}),
          ["90일 관측 가능 고객 수", "관측 가능 고객 중 90일 내 재구매 고객 수", "90일 내 재구매율"], [1, 2], (2, 1)),
    Shown(asked({"id": "customer_count", "calc": [SHARE], "name": "비중"}), ["고객 수", "비중"], [1], None),
    Shown(asked({"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}], "name": "배송비 비율"}),
          ["상품 매출", "배송비", "배송비 비율"], [1, 2], None),
    Shown(asked({"id": "customer_count", "calc": [{"type": "step", "along": "purchase_number", "to": "next"}], "name": "전환율"},
                by=({"id": "purchase_number"},)), ["고객 수", "전환율"], [1], None),
    Shown(asked({"id": "product_amount", "calc": [{"type": "divide", "metric": "customer_count"}], "name": "고객당 매출"}),
          ["고객당 매출"], [], None),
], ids=["조건이 다른 나눗셈", "온톨로지 비율", "파라미터가 있는 비율", "전체에서의 비중", "서로 다른 값의 비율", "단계별 전환율", "평균"])
def test_ratios_come_with_what_they_are_made_of(case: Shown) -> None:
    table, _ = answered(case.asked)
    titles = [column.title.partition("(단위: ")[0] for column in table.columns if column.kind == "metric"]
    assert titles == case.titles
    assert [place for place, column in enumerate(table.columns) if column.is_added] == case.added
    assert next((column.made_of for column in table.columns if column.made_of), None) == case.made_of


def test_what_the_question_already_shows_is_not_added_again() -> None:
    table, _ = answered(asked({**ORDERS, "orders": "all", "name": "주문"}, CANCEL_RATE))
    assert [column.title.partition("(단위: ")[0] for column in table.columns][1:2] == ["주문"]
    assert [column.is_added for column in table.columns] == [False, False, True, False]
    assert table.columns[3].made_of == (2, 1)


def test_a_hidden_metric_that_is_the_whole_is_shown() -> None:
    raw = asked(TOP, {"id": "product_amount", "hidden": True}, order_by=[{"by": "product_amount", "direction": "desc"}])
    table, _ = answered(raw)
    amounts = [row[1] for row in table.rows]
    assert [column.title.partition("(단위: ")[0] for column in table.columns][1] == "상품 매출"
    assert table.columns[1].asked == "desc" and table.columns[1].is_added
    assert amounts == sorted(amounts, key=lambda value: -float(value or 0))


def test_rows_without_an_asked_order_start_from_the_largest_whole() -> None:
    table, _ = answered(asked(TOP))
    amounts = [row[1] for row in table.rows]
    assert amounts == sorted(amounts, key=lambda value: -float(value or 0))
    asked_order, _ = answered(asked(TOP, order_by=[{"by": "상위 비중", "direction": "desc"}]))
    ratios = [row[3] for row in asked_order.rows]
    assert ratios == sorted(ratios, key=lambda value: -float(value or 0))


def test_the_whole_of_a_share_is_told_once() -> None:
    table, told = answered(asked({"id": "order_count", "calc": [SHARE], "name": "비중"}))
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        [(count,)] = con.sql("SELECT count(*) FROM gold.fact_orders WHERE order_status = 'delivered'").fetchall()
    assert told == [f"전체 주문 수: {count:,}건"]
    assert len(table.columns) == 3 and all(len(row) == 3 for row in table.rows)


def test_the_whole_is_not_told_beside_a_total_row() -> None:
    metrics: list[Item] = [{"id": "order_count"}, {"id": "order_count", "calc": [SHARE], "name": "비중"}]
    table, told = answered(asked(*metrics, totals="all"))
    assert table.total is not None and told == []


def test_the_whole_of_a_share_of_pairs_is_not_told() -> None:
    raw = {"metrics": [{"id": "order_count", "calc": [SHARE], "name": "비중"}],
           "dimensions": [{"pair": "product_category", "name": "하나"}]}
    _, told = answered(raw)
    assert told == []


def test_grades_are_named_by_the_values_they_hold() -> None:
    table, _ = answered(asked({"id": "seller_count"}, by=(GRADE,), filters=[IN_2017]))
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.sql("""
            SELECT grade, min(amount), max(amount) FROM (
                SELECT ntile(4) OVER (ORDER BY amount DESC, seller_id) AS grade, amount FROM (
                    SELECT seller_id, sum(price) AS amount FROM gold.fact_order_items
                    WHERE order_status = 'delivered' AND purchased_at >= '2017-01-01' AND purchased_at < '2018-01-01'
                    GROUP BY 1)) GROUP BY 1 ORDER BY 1""").fetchall()
    ends = [[f"{value:,.0f}" if value >= 100 else f"{value:,.2f}".rstrip("0").rstrip(".") for value in row[1:]] for row in rows]
    assert [row[0] for row in table.rows] == [f"{n}등급 ({low}~{high}헤알)" for n, (low, high) in enumerate(ends, 1)]
    assert table.columns[0].names == [row[0] for row in table.rows]
    assert len(table.columns) == 2


def test_ranks_written_as_grades_keep_their_numbers() -> None:
    table, _ = answered(asked({"id": "seller_count"}, by=({**GRADE, "ntile": 100000},), filters=[IN_2017]))
    assert [row[0] for row in table.rows[:3]] == [1, 2, 3]


def test_groups_in_one_row_become_rows_with_their_parts() -> None:
    late: Item = {"kind": "segment", "rule": "late_delivery"}
    low: Item = {"kind": "dimension", "dimension": {"id": "review_score"}, "op": "<=", "value": 2}
    metrics: list[Item] = []
    for name, group in (("늦은 주문", late), ("제때 온 주문", {**late, "negate": True})):
        divide = {"type": "divide", "metric": "order_count", "filters": [group]}
        metrics += [{**ORDERS, "filters": [group], "name": f"{name} 수"},
                    {**ORDERS, "filters": [group, low], "name": f"{name} 낮은 점수 비율", "calc": [divide]}]
    table, _ = answered(asked(*metrics, by=()))
    assert [row[0] for row in table.rows] == ["늦은 주문", "제때 온 주문"] and table.row_count == 2
    assert [column.made_of for column in table.columns] == [None, None, None, (2, 1)]
    for _, whole, part, ratio in table.rows:
        assert isinstance(whole, int) and isinstance(part, int) and ratio == pytest.approx(part / whole)


@pytest.mark.parametrize("raw", [asked(LATE), asked(LATE, order_by=[{"by": "late_delivery_rate"}]), asked(CANCEL_RATE, totals="all")],
                         ids=["순서를 묻지 않음", "순서를 물음", "합계 행"])
def test_the_next_turn_sees_the_asked_columns_in_the_shown_order(raw: Item) -> None:
    table, _ = answered(raw)
    ir = IR.model_validate(raw)
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        turn = turn_of("질문", "글", Answer(kind="answer", ir=ir), lambda sql: con.execute(sql).fetchall(), LOADED)
    assert turn.result is not None
    own = [place for place, column in enumerate(table.columns) if not column.is_added]
    assert turn.result.columns == [ref.ref for ref in (*ir.dimensions, *ir.shown_metrics)]
    assert [row[0] for row in turn.result.rows] == [row[0] for row in table.rows]
    assert [row[1] for row in turn.result.rows] == pytest.approx([row[own[1]] for row in table.rows], nan_ok=True)
    assert (turn.result.total is None) == (table.total is None)
