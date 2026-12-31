from typing import Any, NamedTuple, get_args

import duckdb
import pytest
from rule_sql import LOADED

from text_to_sql.config import DB_PATH
from text_to_sql.dialog import turn_of
from text_to_sql.ir import IR, Calc
from text_to_sql.originals import compiled_with, with_originals
from text_to_sql.response import Answer
from text_to_sql.screen import messages
from text_to_sql.service import Answered, Table, finished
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
        table, _, told = finished(con.execute(compiled.sql()).fetchall(), filled, compiled, LOADED)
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
          ["고객당 매출", "고객 수"], [2], None),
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


HALF: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}
AMOUNT: Item = {"id": "product_amount"}
CATEGORY: Item = {"id": "product_category"}
MONTH: Item = {"id": "purchase_date", "grain": "month"}


def change(output: str) -> Item:
    return {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year", "output": output}


def grown(output: str, name: str = "변화") -> Item:
    return asked(AMOUNT | {"calc": [change(output)], "name": name}, by=(CATEGORY,), filters=[HALF])


def metric_titles(table: Table) -> list[str]:
    return [column.title.partition("(단위: ")[0] for column in table.columns if column.kind == "metric"]


def pictures(table: Table) -> list[Item]:
    screen = messages(Answered(dialog=None, ir=asked(AMOUNT), sql="", table=table, basis=[], conditions=[], notes=[]), "s")
    return [part for part in screen[0]["createSurface"]["components"] if part["component"] in ("Waterfall", "PairedBars", "BarChart", "Ratings")]


class Added(NamedTuple):
    metric: Item
    titles: list[str]
    by: tuple[Item, ...] = (MONTH,)


CALCULATED = {
    "share": Added(AMOUNT | {"calc": [SHARE], "name": "값"}, ["상품 매출", "값"]),
    "running_total": Added(AMOUNT | {"calc": [{"type": "running_total", "along": "purchase_date"}], "name": "누적"}, ["상품 매출", "누적"]),
    "moving_average": Added(AMOUNT | {"calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}], "name": "평균"}, ["상품 매출", "평균"]),
    "change": Added(
        AMOUNT | {"calc": [change("difference")], "name": "증감"}, ["2017년 1~6월 상품 매출", "2018년 1~6월 상품 매출", "증감"], (CATEGORY,),
    ),
    "minus": Added(
        ORDERS | {"calc": [{"type": "minus", "metric": "customer_count"}], "name": "차이"}, ["주문 수", "고객 수", "차이"], (CATEGORY,),
    ),
    "divide": Added(AMOUNT | {"calc": [{"type": "divide", "metric": "order_count"}], "name": "객단가"}, ["객단가", "주문 수"], (STATE,)),
    "step": Added(
        {"id": "customer_count", "calc": [{"type": "step", "along": "purchase_number", "to": "next"}], "name": "전환율"},
        ["고객 수", "전환율"], ({"id": "purchase_number"},),
    ),
    "rank": Added(AMOUNT | {"calc": [{"type": "rank"}], "name": "순위"}, ["상품 매출", "순위"], (STATE,)),
}


def test_every_calculation_says_what_it_is_made_of() -> None:
    [union, *_] = get_args(Calc)
    assert {get_args(kind.model_fields["type"].annotation)[0] for kind in get_args(union)} == CALCULATED.keys()


@pytest.mark.parametrize("kind", CALCULATED)
def test_calculated_values_come_with_the_values_before_the_calculation(kind: str) -> None:
    case = CALCULATED[kind]
    table, _ = answered(asked(case.metric, by=case.by, filters=[HALF]))
    assert metric_titles(table) == case.titles
    assert [column.is_added for column in table.columns if column.kind == "metric"].count(False) == 1


def test_a_difference_is_drawn_from_the_total_before_to_the_total_after() -> None:
    table, _ = answered(grown("difference"))
    rows = [[value if isinstance(value, float) else 0.0 for value in row[1:]] for row in table.rows]
    assert all(now - before == pytest.approx(difference, abs=0.01) for before, now, difference in rows)
    [picture] = pictures(table)
    first, last = picture["steps"][0], picture["steps"][-1]
    assert (first["label"], last["label"]) == ("2017년 1~6월", "2018년 1~6월")
    assert (first["to"], last["to"]) == pytest.approx((sum(row[0] for row in rows), sum(row[1] for row in rows)))


@pytest.mark.parametrize("output", ["pct_change", "previous"])
def test_a_change_of_two_periods_is_drawn_side_by_side(output: str) -> None:
    table, _ = answered(grown(output))
    assert [picture["component"] for picture in pictures(table)] == ["PairedBars"]


def test_a_changed_share_is_drawn_side_by_side() -> None:
    share = {"id": "payment_amount", "calc": [SHARE, change("difference")], "name": "비중 변화"}
    table, _ = answered(asked(share, by=({"id": "payment_type"},), filters=[HALF]))
    assert [picture["component"] for picture in pictures(table)] == ["PairedBars"]


def test_a_rank_is_drawn_with_the_ranked_values() -> None:
    table, _ = answered(asked(CALCULATED["rank"].metric))
    [picture] = pictures(table)
    assert picture["title"].startswith("상품 매출")
    assert picture["data"][0]["x"] == table.rows[0][0]


def test_growth_rates_are_listed_from_the_largest_value_before() -> None:
    table, _ = answered(grown("pct_change"))
    before = [row[1] for row in table.rows if isinstance(row[1], (int, float))]
    assert before == sorted(before, reverse=True)


def test_an_average_comes_with_how_many_values_it_took() -> None:
    table, _ = answered(asked({"id": "average_delivery_days"}))
    assert metric_titles(table) == ["평균 배송 일수", "집계한 주문 수"]
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        counted = dict(con.execute(
            "SELECT customer_state, count(delivered_at) FROM silver.orders JOIN silver.customers USING (customer_id)"
            " WHERE order_status = 'delivered' GROUP BY 1"
        ).fetchall())
    assert {row[0]: row[2] for row in table.rows} == counted


def test_an_average_asked_with_its_count_gets_no_second_count() -> None:
    table, _ = answered(asked({"id": "average_delivery_days"}, ORDERS))
    assert metric_titles(table) == ["평균 배송 일수", "주문 수"]


@pytest.mark.parametrize(("other", "average"), [
    ("order_count", "average_delay_days"), ("customer_count", "median_days_to_second_purchase"),
], ids=["지연 주문만의 평균", "재구매 고객만의 중앙값"])
def test_a_count_of_other_rows_does_not_stand_for_the_averaged_rows(other: str, average: str) -> None:
    table, _ = answered(asked({"id": other}, {"id": average}))
    assert table.columns[-1].is_added
    assert all(isinstance(row[1], int) and isinstance(row[-1], int) and row[-1] < row[1] for row in table.rows[:5])


def test_an_average_of_averages_comes_with_how_many_it_took() -> None:
    per_seller = {"aggregate": "avg", "per": "seller", "of": {"metric": "product_amount"}, "name": "판매자당 매출"}
    table, _ = answered(asked(per_seller, by=({"id": "seller_state"},)))
    plain, _ = answered(asked({"id": "seller_count"}, by=({"id": "seller_state"},)))
    assert metric_titles(table) == ["판매자당 매출", "집계한 판매자 수"]
    assert {row[0]: row[2] for row in table.rows if row[2]} == {row[0]: row[1] for row in plain.rows}


def test_originals_are_shown_in_the_asked_unit() -> None:
    difference = AMOUNT | {"name": "증감", "calc": [change("difference")], "display": {"unit": "thousand", "decimals": 0}}
    table, _ = answered(asked(difference, filters=[HALF]))
    assert all("천 헤알" in column.title for column in table.columns if column.kind == "metric")


def test_the_subtracted_rate_is_divided_over_the_same_rows() -> None:
    gap = {
        "id": "order_count", "orders": "all", "filters": [CANCELED], "name": "차이",
        "calc": [
            {"type": "divide", "metric": "order_count", "orders": "all"},
            {"type": "minus", "metric": "order_count", "orders": "all", "filters": [CANCELED], "split_by": {"customer_state": None}},
        ],
    }
    table, _ = answered(asked(gap))
    assert metric_titles(table) == ["주문 수 (주문 상태: canceled) ÷ 주문 수", "차이의 뺀 값", "차이"]
    for _, rate, whole, difference in table.rows:
        assert isinstance(rate, float) and isinstance(whole, float)
        assert rate - whole == pytest.approx(difference)


class Criterion(NamedTuple):
    rest: Item
    title: str


@pytest.mark.parametrize("case", [
    Criterion({"having": [{"metric": "order_count", "op": ">=", "value": 500}]}, "주문 수"),
    Criterion({"order_by": [{"by": "product_amount", "direction": "desc"}], "limit": {"n": 5}}, "상품 매출"),
], ids=["고른 기준", "놓은 기준"])
def test_what_rows_were_picked_by_is_shown_last(case: Criterion) -> None:
    metrics = [{"id": "average_delivery_days"}, *([AMOUNT | {"hidden": True}] if "order_by" in case.rest else [])]
    table, _ = answered(asked(*metrics, **case.rest))
    assert metric_titles(table)[-1] == case.title
    assert table.columns[-1].is_added


class Picked(NamedTuple):
    condition: Item
    title: str


@pytest.mark.parametrize("case", [
    Picked({"metric": "order_count", "op": ">=", "value": 100}, "주문 수"),
    Picked({"metric": "product_amount", "divide": {"metric": "order_count"}, "op": ">", "value": 500}, "상품 매출 ÷ 주문 수"),
    Picked({"metric": "freight_amount", "minus": {"metric": "product_amount"}, "op": ">", "value": 0}, "배송비 - 상품 매출"),
], ids=["지표", "나눈 값", "뺀 값"])
def test_the_value_that_picked_the_sellers_is_shown(case: Picked) -> None:
    condition = {"kind": "metric", "per": "seller", **case.condition}
    table, _ = answered(asked({"id": "average_review_score"}, by=({"id": "seller"},), filters=[condition]))
    assert metric_titles(table)[-1] == case.title
    limit, is_least = case.condition["value"], case.condition["op"] == ">="
    values = [row[-1] for row in table.rows]
    assert all(isinstance(value, int | float) and (value >= limit if is_least else value > limit) for value in values)


MANY: Item = {"kind": "metric", "per": "seller", "metric": "order_count", "op": ">=", "value": 100}
COSTLY: Item = {
    "kind": "metric", "per": "seller", "metric": "product_amount", "divide": {"metric": "order_count"}, "op": ">", "value": 200,
}
IN_SP: Item = {"kind": "dimension", "dimension": {"id": "seller_state"}, "op": "=", "value": "SP"}


def in_states(*names: str) -> Item:
    return {"kind": "dimension", "dimension": STATE, "op": "in", "value": [*names]}


class Together(NamedTuple):
    filters: list[Item]
    titles: list[str]


@pytest.mark.parametrize("case", [
    Together([MANY, COSTLY], ["주문 수", "상품 매출 ÷ 주문 수"]),
    Together([IN_SP, COSTLY], ["상품 매출 ÷ 주문 수"]),
    Together([HALF, MANY | {"filters": [HALF]}, COSTLY | {"filters": [HALF]}], ["주문 수", "상품 매출 ÷ 주문 수"]),
    Together([HALF, in_states("SP", "RJ"), MANY | {"filters": [in_states("SP", "RJ"), HALF]}], ["주문 수"]),
    Together([HALF, in_states("SP", "RJ"), MANY | {"filters": [HALF, in_states("RJ", "SP")]}], ["주문 수"]),
    Together([HALF, in_states("SP", "RJ"), MANY | {"filters": [in_states("SP", "MG"), HALF]}], []),
    Together([HALF, MANY], []),
    Together([HALF, MANY | {"filters": [IN_2017]}], []),
    Together([{"kind": "dimension", "dimension": STATE, "op": "=", "value": "SP"}, MANY], []),
], ids=[
    "조건 둘", "판매자의 주", "같은 기간의 조건 둘", "순서가 다른 조건", "목록의 순서가 다른 조건", "목록이 다른 조건",
    "기간이 없는 조건", "다른 기간의 조건", "고객의 주",
])
def test_criteria_are_shown_when_they_count_the_shown_rows(case: Together) -> None:
    table, _ = answered(asked({"id": "average_review_score"}, by=({"id": "seller"},), filters=case.filters))
    assert metric_titles(table)[2:] == case.titles
    assert table.rows
    for row in table.rows:
        for title, value in zip(case.titles, row[3:], strict=True):
            assert isinstance(value, int | float)
            assert value >= 100 if title == "주문 수" else value > 200


def test_a_count_asked_with_reordered_conditions_is_not_added_again() -> None:
    score = {"id": "average_review_score", "filters": [HALF, in_states("SP", "RJ")]}
    count = {"id": "order_count", "filters": [in_states("RJ", "SP"), HALF]}
    table, _ = answered(asked(score, count, by=({"id": "product_category"},)))
    assert len(metric_titles(table)) == 2


def test_a_criterion_of_repeat_customers_is_shown() -> None:
    often: Item = {"kind": "metric", "per": "customer", "metric": "order_count", "op": ">=", "value": 5}
    repeat: Item = {"kind": "segment", "rule": "repeat_customer"}
    table, _ = answered(asked(AMOUNT, by=({"id": "customer"},), filters=[repeat, often]))
    assert metric_titles(table) == ["상품 매출", "주문 수"]
    assert all(isinstance(row[-1], int) and row[-1] >= 5 for row in table.rows)


def test_a_criterion_that_does_not_add_up_is_blank_in_the_total_row() -> None:
    table, _ = answered(asked(
        AMOUNT, {"id": "average_review_score", "hidden": True}, by=({"id": "product_category"},),
        order_by=[{"by": "average_review_score", "direction": "asc"}], limit={"n": 10}, totals="shown",
    ))
    assert metric_titles(table) == ["상품 매출", "평균 리뷰 점수"]
    assert table.total is not None
    assert table.total[1] == pytest.approx(sum(row[1] for row in table.rows if isinstance(row[1], float)))
    assert table.total[2] is None


def test_the_difference_of_cities_in_one_state_is_a_waterfall() -> None:
    difference = AMOUNT | {"name": "증감", "calc": [change("difference")]}
    in_sp = {"kind": "dimension", "dimension": STATE, "op": "=", "value": "SP"}
    table, _ = answered(asked(difference, by=({"id": "customer_city"},), filters=[HALF, in_sp]))
    assert [picture["component"] for picture in pictures(table)] == ["Waterfall"]


def test_growth_rates_of_two_groups_are_drawn_with_both_periods() -> None:
    growth = [
        AMOUNT | {"name": name, "calc": [change("pct_change")],
                  "filters": [{"kind": "dimension", "dimension": STATE, "op": op, "value": "SP"}]}
        for name, op in (("SP", "="), ("그 밖", "!="))
    ]
    table, _ = answered(asked(*growth, by=(), filters=[HALF]))
    assert [picture["component"] for picture in pictures(table)] == ["PairedBars"]


class Against(NamedTuple):
    metric: str
    is_difference: bool
    chart: str


@pytest.mark.parametrize("case", [
    Against("average_delivery_days", True, "BarChart"), Against("average_delivery_days", False, "BarChart"),
    Against("late_delivery_rate", False, "BarChart"), Against("average_review_score", True, "Ratings"),
], ids=["차이만", "두 값", "비율", "점수"])
def test_the_value_of_all_rows_is_a_line(case: Against) -> None:
    whole = {"split_by": {"customer_state": None}}
    minus = {"type": "minus", "metric": case.metric, **whole}
    metrics = [{"id": case.metric, "name": "차이", "calc": [minus]}] if case.is_difference else [
        {"id": case.metric}, {"id": case.metric, "name": "전국", **whole}]
    table, _ = answered(asked(*metrics))
    [picture] = pictures(table)
    names = {column.title.partition("(단위: ")[0].strip() for column in table.columns if column.is_repeated}
    assert (picture["component"], len(picture["data"])) == (case.chart, len(table.rows))
    assert picture["mean"]["label"] in names


def test_a_spread_share_shows_the_size_of_each_row_once() -> None:
    share = {"id": "payment_amount", "calc": [{"type": "share", "within": ["customer_state"]}], "name": "비중"}
    table, _ = answered(asked(share, by=(STATE, {"id": "payment_type"}), spread={"dimension": "payment_type"}))
    plain, _ = answered(asked({"id": "payment_amount"}))
    assert [column.is_added for column in table.columns].count(True) == 1
    assert {row[0]: row[1] for row in table.rows} == {row[0]: pytest.approx(row[1]) for row in plain.rows}
