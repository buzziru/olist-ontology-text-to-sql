"""결과의 모양마다 무엇으로 그리는지."""

from typing import Any, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED

from text_to_sql.compiler import NO_DATA
from text_to_sql.config import DB_PATH
from text_to_sql.ontology import CategoryDimension
from text_to_sql.screen import MAX_BARS, MAX_HEATMAP, MAX_STEPS, MAX_TRENDS, TONES, messages
from text_to_sql.service import (
    Across,
    Answered,
    Cell,
    Clarified,
    Column,
    Failed,
    Reaction,
    Rejected,
    Table,
    TermToClarify,
)
from text_to_sql.values import Grain

STATE = Column(title="고객 주(State)", kind="dimension", empty="주 없음")
MONTH = Column(title="구매 월", kind="dimension", grain=Grain.MONTH)
WEEKDAY = Column(title="구매 요일", kind="dimension", grain=Grain.DAY_OF_WEEK)
ORDERS = Column(title="주문 수(단위: 건)", kind="metric")


def answered(
    columns: list[Column],
    rows: list[list[Cell]],
    row_count: int | None = None,
    total: list[Cell] | None = None,
    ir: dict[str, Any] | None = None,
) -> Answered:
    table = Table(columns=columns, rows=rows, row_count=row_count or len(rows), total=total)
    return Answered(dialog=None, ir=ir or {}, sql="SELECT 1", table=table, basis=[], conditions=[], notes=[])


def drawn(reaction: Reaction) -> dict[str, dict[str, Any]]:
    [message] = messages(reaction, "s")
    created = message["createSurface"]
    root, *parts = created["components"]
    inner = [item["child"] for part in parts if part["component"] == "Accordion" for item in part["items"]]
    inner += [child for part in parts if part["component"] == "Grid" for child in part["children"]]
    assert sorted(root["children"] + inner) == sorted(part["id"] for part in parts)
    assert all(part["id"].isidentifier() for part in parts)
    return {part["component"]: part for part in parts}


def cells(parts: dict[str, dict[str, Any]]) -> list[list[Cell]]:
    return [list(row.values()) for row in parts["DataTable"]["rows"]]


def points(chart: dict[str, Any]) -> list[tuple[str, str, Cell]]:
    return [(point["series"], point["x"], point["y"]) for point in chart["data"]]


def test_one_number_is_a_figure() -> None:
    parts = drawn(answered([ORDERS], [[7]]))
    assert parts["StatGroup"]["items"] == [{"label": "주문 수", "unit": "건", "value": 7, "signed": False}]
    assert "DataTable" not in parts


def test_periods_are_a_line_in_time_order() -> None:
    parts = drawn(answered([MONTH, ORDERS], [["2017-02-01", 2], ["2017-01-01", 1], [None, None]]))
    assert parts["LineChart"]["data"] == [{"x": "2017-01", "y": 1}, {"x": "2017-02", "y": 2}]
    assert cells(parts) == [["2017-01", 1], ["2017-02", 2], ["값 없음", None]]
    assert [column["label"] for column in parts["DataTable"]["columns"]] == ["구매 월", "주문 수 (건)"]


def test_categories_are_bars_in_the_given_order() -> None:
    parts = drawn(answered([STATE, ORDERS], [["SP", 2], [None, 1]]))
    assert parts["BarChart"]["data"] == [{"x": "SP", "y": 2}, {"x": "주 없음", "y": 1}]


@pytest.mark.parametrize("columns", [[STATE, MONTH, ORDERS], [MONTH, STATE, ORDERS]], ids=["주가 앞", "월이 앞"])
def test_periods_of_a_few_categories_are_lines(columns: list[Column]) -> None:
    found: list[list[Cell]] = [["SP", "2017-02-01", 5], ["RJ", "2017-01-01", 1], ["SP", "2017-01-01", 4]]
    rows = found if columns[0] is STATE else [[row[1], row[0], row[2]] for row in found]
    chart = drawn(answered(columns, rows))["LineChart"]
    assert points(chart) == [("SP", "2017-01", 4), ("SP", "2017-02", 5), ("RJ", "2017-01", 1), ("RJ", "2017-02", None)]


def test_period_without_data_is_a_gap_and_not_a_line() -> None:
    rows: list[list[Cell]] = [["SP", "2017-01-01", 4], [NO_DATA, "2017-02-01", 0], ["SP", "2017-03-01", 5]]
    chart = drawn(answered([STATE, MONTH, ORDERS], rows))["LineChart"]
    assert points(chart) == [("SP", "2017-01", 4), ("SP", "2017-02", None), ("SP", "2017-03", 5)]


ONLY_TABLES: dict[str, Answered] = {
    "범주가 많음": answered([STATE, ORDERS], [[str(i), i] for i in range(MAX_BARS + 1)]),
    "선이 많음": answered([STATE, MONTH, ORDERS], [
        [str(i), month, 1] for i in range(MAX_HEATMAP[0] + 1) for month in ("2017-01-01", "2017-02-01")]),
    "차원 셋": answered([STATE, MONTH, WEEKDAY, ORDERS], [["SP", "2017-01-01", "월", 1], ["RJ", "2017-02-01", "화", 2]]),
    "행이 잘림": answered([STATE, ORDERS], [["SP", 1], ["RJ", 2]], row_count=2000),
    "범주 하나": answered([STATE, ORDERS], [["SP", 1]]),
    "기간 하나": answered([STATE, MONTH, ORDERS], [["SP", "2017-01-01", 1]]),
    "글인 지표": answered([STATE, ORDERS], [["SP", "가"], ["RJ", "나"]]),
}


@pytest.mark.parametrize("reply", ONLY_TABLES.values(), ids=ONLY_TABLES.keys())
def test_other_shapes_are_only_a_table(reply: Answered) -> None:
    assert set(drawn(reply)) == {"Scope", "DataTable", "Accordion", "CodeBlock"}


def test_empty_result_is_told() -> None:
    assert set(drawn(answered([STATE, ORDERS], []))) == {"Scope", "Alert", "Accordion", "CodeBlock"}


def test_weekdays_keep_their_order() -> None:
    rows: list[list[Cell]] = [["월요일", 1], ["화요일", 2], ["금요일", 3]]
    assert cells(drawn(answered([WEEKDAY, ORDERS], rows))) == rows


def test_asked_order_is_kept() -> None:
    rows: list[list[Cell]] = [["2017-02-01", 2], ["2017-01-01", 1]]
    parts = drawn(answered([MONTH, ORDERS], rows, ir={"order_by": [{"by": "order_count"}]}))
    assert cells(parts) == [["2017-02", 2], ["2017-01", 1]]


def test_total_has_no_label_of_an_empty_value() -> None:
    parts = drawn(answered([STATE, ORDERS], [["SP", 1], ["RJ", 2]], total=[None, 3]))
    assert parts["DataTable"]["total"] == {"c0": None, "c1": 3}


def test_quarters_are_named() -> None:
    quarter = Column(title="구매 분기", kind="dimension", grain=Grain.QUARTER)
    parts = drawn(answered([quarter, ORDERS], [["2017-01-01", 1], ["2017-10-01", 2]]))
    assert [point["x"] for point in parts["LineChart"]["data"]] == ["2017 1분기", "2017 4분기"]


def test_other_replies() -> None:
    terms = [TermToClarify(term="매출", question="무엇으로 볼까요?", options=["상품 매출"])]
    assert drawn(Clarified(dialog=None, terms=terms))["Clarify"]["terms"] == [term.model_dump() for term in terms]
    assert drawn(Rejected(dialog=None, missing=["광고비"], reason="없다"))["Alert"]["message"] == "없다"
    assert drawn(Failed(message="잠시 뒤에"))["Alert"]["message"] == "잠시 뒤에"


STATUS = Column(title="주문 상태", kind="dimension", dimension="order_status")
ELAPSED = Column(title="경과 개월", kind="dimension", elapsed="month")
SALES = Column(title="상품 매출(단위: 헤알)", kind="metric", makes_whole=True)


def steps(parts: dict[str, dict[str, Any]]) -> list[tuple[str, float, float, str]]:
    return [(step["label"], step["from"], step["to"], step["kind"]) for step in parts["Waterfall"]["steps"]]


def test_status_is_a_badge_with_its_tone() -> None:
    parts = drawn(answered([STATUS, ORDERS], [["canceled", 1], ["delivered", 9]]))
    [status, orders] = parts["DataTable"]["columns"]
    assert (status["format"], status["tones"]["delivered"], status["tones"]["canceled"]) == (
        "badge", "positive", "negative")
    assert (orders["format"], orders["tones"]) == ("number", {})


def test_every_value_with_a_badge_has_a_tone() -> None:
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        statuses = con.execute("SELECT DISTINCT order_status FROM gold.fact_orders").fetchall()
    assert TONES["order_status"].keys() == {value for value, in statuses}
    late = LOADED.dimensions["late_delivery_status"]
    assert isinstance(late, CategoryDimension) and late.labels
    assert TONES["late_delivery_status"].keys() == set(late.labels.values())


def test_categories_without_an_asked_order_are_largest_first() -> None:
    parts = drawn(answered([STATUS, ORDERS], [["canceled", 1], ["delivered", 9]]))
    assert cells(parts) == [["delivered", 9], ["canceled", 1]]
    assert [point["x"] for point in parts["BarChart"]["data"]] == ["delivered", "canceled"]


def test_weekday_by_hour_is_a_heatmap_in_time_order() -> None:
    hour = Column(title="시간대", kind="dimension", grain=Grain.HOUR)
    rows: list[list[Cell]] = [[day, hours, 1] for day in ("일요일", "월요일") for hours in (10, 9, 2)]
    chart = drawn(answered([WEEKDAY, hour, ORDERS], rows))["Heatmap"]
    assert (chart["ys"], chart["xs"]) == (["월요일", "일요일"], ["2", "9", "10"])


def test_cohort_is_shaded_without_its_first_month() -> None:
    table = Table(
        columns=[MONTH, *(Column(title=str(month), kind="metric", is_ratio=True) for month in range(3))],
        rows=[["2018-06-01", 1.0, 0.004, 0.002], ["2018-07-01", 1.0, 0.003, 0.0], ["2018-08-01", 1.0, 0.0, 0.0]],
        row_count=3, total=None, across=Across(by=ELAPSED, metric=Column(title="리텐션", kind="metric", is_ratio=True)),
    )
    reply = Answered(dialog=None, ir={}, sql="", table=table, basis=[], conditions=[], notes=[])
    chart = drawn(reply)["Heatmap"]
    assert (chart["title"], chart["xs"], chart["ys"]) == (
        "리텐션 (%)", ["0개월", "1개월", "2개월"], ["2018-06", "2018-07", "2018-08"])
    assert [column["label"] for column in drawn(reply)["DataTable"]["columns"]] == [
        "구매 월", "0개월", "1개월", "2개월"]
    assert chart["values"] == [[100, 0.4, 0.2], [100, 0.3, None], [100, None, None]]
    assert (chart["low"], chart["high"], chart["clipped"]) == (0.2, 0.4, True)


def test_several_metrics_over_time_have_small_trends() -> None:
    rate = Column(title="지연율", kind="metric", is_ratio=True)
    [message] = messages(answered([MONTH, ORDERS, rate], [["2017-01-01", 100, 0.1], ["2017-02-01", 90, 0.12]]), "s")
    parts = message["createSurface"]["components"]
    orders, late = [part for part in parts if part["component"] == "Sparkline"]
    assert (orders["values"], orders["delta"], orders["deltaUnit"], orders["against"]) == (
        [100, 90], -10.0, "%", "전월 대비")
    assert (late["value"], late["delta"], late["deltaUnit"]) == (12, 2, "%p")
    assert parts[0]["children"][1:3] == ["trends", "part_4"]


def test_growth_is_marked_with_its_direction_instead_of_a_second_change() -> None:
    growth = Column(title="증감률", kind="metric", is_ratio=True, is_signed=True)
    [message] = messages(answered([MONTH, ORDERS, growth], [["2017-01-01", 100, 0.2], ["2017-02-01", 90, -0.1]]), "s")
    orders, shown = [part for part in message["createSurface"]["components"] if part["component"] == "Sparkline"]
    assert (orders["signed"], orders["delta"]) == (False, -10.0)
    assert (shown["signed"], shown["value"], shown["delta"]) == (True, -10, None)
    [figure] = drawn(answered([growth], [[-0.1]]))["StatGroup"]["items"]
    assert (figure["value"], figure["signed"]) == (-10, True)


def test_change_from_the_previous_period_is_a_waterfall() -> None:
    change = Column(title="증감", kind="metric", role="difference", of=1)
    rows: list[list[Cell]] = [["2017-01-01", 10, 4], ["2017-02-01", 7, -3], ["2017-03-01", 9, 2]]
    assert steps(drawn(answered([MONTH, SALES, change], rows))) == [
        ("2017-01", 0, 10, "total"), ("2017-02", 10, 7, "down"), ("2017-03", 7, 9, "up"),
        ("2017-03 값", 0, 9, "total")]


def test_change_from_last_year_is_not_joined() -> None:
    change = Column(title="증감", kind="metric", role="difference", of=1)
    parts = drawn(answered([MONTH, SALES, change], [["2017-01-01", 10, 4], ["2017-02-01", 7, 5]]))
    assert "Waterfall" not in parts
    assert "LineChart" in parts


class Compared(NamedTuple):
    column: Column
    sp: int
    rj: int


@pytest.mark.parametrize("other", [
    Compared(Column(title="증감", kind="metric", role="difference", of=1), 2, -1),
    Compared(Column(title="작년", kind="metric", role="previous", of=1), 8, 6),
])
def test_change_by_category_joins_the_two_periods(other: Compared) -> None:
    parts = drawn(answered([STATE, SALES, other.column], [["SP", 10, other.sp], ["RJ", 5, other.rj]]))
    assert steps(parts) == [
        ("비교 기간", 0, 14, "total"), ("SP", 14, 16, "up"), ("RJ", 16, 15, "down"), ("이번 기간", 0, 15, "total")]


def test_only_the_change_is_stacked_from_zero() -> None:
    change = Column(title="매출 증감", kind="metric", makes_whole=True, is_change=True)
    assert steps(drawn(answered([STATE, change], [["SP", 3], ["RJ", -1]]))) == [
        ("SP", 0, 3, "up"), ("RJ", 3, 2, "down"), ("전체 증감", 0, 2, "total")]


def test_running_total_is_a_waterfall() -> None:
    running = Column(title="누적", kind="metric", role="running_total", of=1)
    assert steps(drawn(answered([MONTH, SALES, running], [["2017-01-01", 1, 1], ["2017-02-01", 2, 3]]))) == [
        ("2017-01", 0, 1, "up"), ("2017-02", 1, 3, "up"), ("누적", 0, 3, "total")]


def test_shares_are_parts_of_the_whole() -> None:
    share = Column(title="매출 비중", kind="metric", is_ratio=True, makes_whole=True)
    parts = drawn(answered([STATE, share], [["SP", 0.7], ["RJ", 0.3]]))
    assert steps(parts) == [("SP", 0, 70, "part"), ("RJ", 70, 100, "part"), ("전체", 0, 100, "total")]
    assert cells(parts) == [["SP", 70], ["RJ", 30]]


def test_two_shares_are_not_one_whole() -> None:
    share = Column(title="비중", kind="metric", is_ratio=True, makes_whole=True)
    assert "Waterfall" not in drawn(answered([STATE, share, share], [["SP", 0.7, 0.5], ["RJ", 0.3, 0.5]]))


def test_rows_that_overlap_are_not_a_whole() -> None:
    parts = drawn(answered([STATE, SALES], [["SP", 6], ["RJ", 6]], total=[None, 10]))
    assert "Waterfall" not in parts


def test_small_parts_are_one_step() -> None:
    count = MAX_STEPS + 3
    state = STATE.model_copy(update={"dimension": "customer_state"})
    rows: list[list[Cell]] = [[f"주{i}", count - i] for i in range(count)]
    found = steps(drawn(answered([state, SALES], rows, total=[None, sum(range(count + 1))])))
    assert len(found) == MAX_STEPS + 1
    assert found[-2][0] == "그 밖 4개"
    assert found[-1][2] == sum(range(count + 1))


def test_many_periods_or_ranges_are_not_a_waterfall() -> None:
    count = MAX_STEPS + 2
    change = Column(title="증감", kind="metric", role="difference", of=1)
    months: list[list[Cell]] = [[f"2017-{i:02}-01", i, 1] for i in range(1, count + 1)]
    assert {"LineChart", "Sparkline"} <= drawn(answered([MONTH, SALES, change], months)).keys()
    ranges = Column(title="구간", kind="dimension")
    rows: list[list[Cell]] = [[f"{i} 이상", 1] for i in range(count)]
    parts = drawn(answered([ranges, SALES], rows, total=[None, count]))
    assert "BarChart" in parts
    assert "Waterfall" not in parts


def test_many_alike_metrics_by_month_are_a_heatmap() -> None:
    columns = [Column(title=f"{i}개월 내 재구매율", kind="metric", is_ratio=True) for i in range(1, 13)]
    rows: list[list[Cell]] = [[f"2017-{month:02}-01", *(i / 100 for i in range(1, 13))] for month in (1, 2, 3)]
    parts = drawn(answered([MONTH, *columns], rows))
    assert "Sparkline" not in parts
    chart = parts["Heatmap"]
    assert (chart["title"], chart["ys"]) == ("재구매율 (%)", ["2017-01", "2017-02", "2017-03"])
    assert chart["xs"] == [f"{i}개월 내" for i in range(1, 13)]
    assert chart["values"][0] == list(range(1, 13))


def test_many_unlike_metrics_by_month_are_a_few_trends() -> None:
    columns = [Column(title=f"지표{i}(단위: 건)", kind="metric") for i in range(MAX_TRENDS + 2)]
    rows: list[list[Cell]] = [[f"2017-0{month}-01", *range(1, MAX_TRENDS + 3)] for month in (1, 2)]
    parts = drawn(answered([MONTH, *columns], rows))
    assert "Heatmap" not in parts
    assert len(parts["Grid"]["children"]) == MAX_TRENDS


def test_dimension_with_one_value_is_left_out_of_the_picture() -> None:
    parts = drawn(answered([MONTH, STATE, ORDERS], [["2017-01-01", "SP", 2], ["2017-01-01", "RJ", 1]]))
    assert parts["BarChart"]["data"] == [{"x": "SP", "y": 2}, {"x": "RJ", "y": 1}]
    assert len(parts["DataTable"]["columns"]) == 3


def tables(reaction: Reaction) -> list[dict[str, Any]]:
    [message] = messages(reaction, "s")
    return [part for part in message["createSurface"]["components"] if part["component"] == "DataTable"]


PAYMENT = Column(title="결제 수단", kind="dimension", dimension="payment.type")
PAID = Column(title="결제 금액(단위: 헤알)", kind="metric")
BY_PAYMENT: list[list[Cell]] = [
    ["boleto", "2017-01-01", 3], ["boleto", "2017-02-01", 4],
    ["credit_card", "2017-02-01", 9], ["credit_card", "2017-01-01", 8],
    ["voucher", "2017-02-01", 1],
]


def test_months_go_down_and_categories_across() -> None:
    [table] = tables(answered([PAYMENT, MONTH, ORDERS], BY_PAYMENT, total=[None, None, 25]))
    assert [column["label"] for column in table["columns"]] == ["구매 월", "credit_card", "boleto", "voucher"]
    assert [list(row.values()) for row in table["rows"]] == [["2017-01", 8, 3, None], ["2017-02", 9, 4, 1]]
    assert (table["title"], table["whole"], table["total"]) == ("주문 수 (건) · 결제 수단별", 25, None)


def test_each_metric_has_its_own_wide_table() -> None:
    rows: list[list[Cell]] = [[*row, 10] for row in BY_PAYMENT]
    shown = tables(answered([PAYMENT, MONTH, ORDERS, PAID], rows))
    assert [table["title"] for table in shown] == ["주문 수 (건) · 결제 수단별", "결제 금액 (헤알) · 결제 수단별"]


def test_too_many_categories_go_down_instead() -> None:
    many: list[list[Cell]] = [[f"c{n:02}", month, 100 - n] for n in range(13) for month in ("2017-01-01", "2017-02-01")]
    [table] = tables(answered([PAYMENT, MONTH, ORDERS], many))
    assert [column["label"] for column in table["columns"]] == ["결제 수단", "2017-01", "2017-02"]
    assert len(table["rows"]) == 13


def test_result_stays_long_when_widening_would_lose_something() -> None:
    cut = answered([PAYMENT, MONTH, ORDERS], BY_PAYMENT, row_count=2000)
    sparse = answered([PAYMENT, MONTH, ORDERS], [[f"c{n}", f"2017-0{n}-01", n] for n in range(1, 7)])
    for reaction in (cut, sparse):
        [table] = tables(reaction)
        assert len(table["columns"]) == 3
