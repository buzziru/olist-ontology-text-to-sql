"""결과의 모양마다 무엇으로 그리는지."""

from typing import Any, Literal, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED

from text_to_sql.config import DB_PATH
from text_to_sql.ontology import CategoryDimension
from text_to_sql.screen import (
    MAX_BARS,
    MAX_FIGURES,
    MAX_HEATMAP,
    MAX_RINGS,
    MAX_STEPS,
    MAX_TOP,
    MAX_TRENDS,
    TONES,
    messages,
)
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
from text_to_sql.values import NO_DATA, Grain

STATE = Column(title="고객 주(State)", kind="dimension", empty="주 없음")
MONTH = Column(title="구매 월", kind="dimension", grain=Grain.MONTH)
WEEKDAY = Column(title="구매 요일", kind="dimension", grain=Grain.DAY_OF_WEEK)
ORDERS = Column(title="주문 수(단위: 건)", kind="metric")
ELAPSED = Column(title="경과 개월", kind="dimension", elapsed="month")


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
    parts = drawn(answered([MONTH, ORDERS], [["2017-01-01", 1], ["2017-02-01", 2], [None, None]]))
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
    "순서가 있는 값이 많음": answered([STATE, ORDERS], [[str(i), i] for i in range(MAX_HEATMAP[0] + 1)]),
    "경과 기간별로 성긴 범주": answered([STATE, ELAPSED, ORDERS], [[f"주{i}", i, 1] for i in range(1, 11)]),
    "기간끼리 성김": answered([MONTH, MONTH, ORDERS], [
        [f"2017-{i:02}-01", f"2017-{i + step:02}-01", 1] for i in range(1, 9) for step in (0, 1)]),
    "차원 셋": answered([STATE, MONTH, WEEKDAY, ORDERS], [["SP", "2017-01-01", "월", 1], ["RJ", "2017-02-01", "화", 2]]),
    "행이 잘림": answered([STATE, ORDERS], [["SP", 1], ["RJ", 2]], row_count=2000),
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
    assert parts["DataTable"]["total"] == {"c0": "합계", "c1": 3}


def test_quarters_are_named() -> None:
    quarter = Column(title="구매 분기", kind="dimension", grain=Grain.QUARTER)
    parts = drawn(answered([quarter, ORDERS], [["2017-01-01", 1], ["2017-10-01", 2]]))
    assert [point["x"] for point in parts["LineChart"]["data"]] == ["2017 1분기", "2017 4분기"]


def test_other_replies() -> None:
    terms = [TermToClarify(term="매출", question="무엇으로 볼까요?", options=["상품 매출"])]
    assert drawn(Clarified(dialog=None, terms=terms))["Clarify"]["terms"] == [term.model_dump() for term in terms]
    assert drawn(Rejected(dialog=None, missing=["광고비"], reason="없다"))["Alert"]["message"] == "없다"
    assert drawn(Failed(cause="llm", message="잠시 뒤에"))["Alert"]["message"] == "잠시 뒤에"


STATUS = Column(title="주문 상태", kind="dimension", dimension="order_status")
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


def test_weekday_by_hour_is_a_heatmap_in_time_order() -> None:
    hour = Column(title="시간대", kind="dimension", grain=Grain.HOUR)
    rows: list[list[Cell]] = [[day, hours, 1] for day in ("일요일", "월요일") for hours in (10, 9, 2)]
    chart = drawn(answered([WEEKDAY, hour, ORDERS], rows))["Heatmap"]
    assert (chart["ys"], chart["xs"]) == (["월요일", "일요일"], ["2", "9", "10"])


def test_cohort_is_shaded_without_its_first_month() -> None:
    table = Table(
        columns=[MONTH, *(Column(title=str(month), kind="metric", is_ratio=True) for month in range(3))],
        rows=[["2018-06-01", 1.0, 0.004, 0.002], ["2018-07-01", 1.0, 0.0, None], ["2018-08-01", 1.0, None, None]],
        row_count=3, total=None, across=Across(by=ELAPSED, metric=Column(title="리텐션", kind="metric", is_ratio=True)),
    )
    reply = Answered(dialog=None, ir={}, sql="", table=table, basis=[], conditions=[], notes=[])
    chart = drawn(reply)["Heatmap"]
    assert (chart["title"], chart["xs"], chart["ys"]) == (
        "리텐션 (%)", ["0개월", "1개월", "2개월"], ["2018-06", "2018-07", "2018-08"])
    assert [column["label"] for column in drawn(reply)["DataTable"]["columns"]] == [
        "구매 월", "0개월", "1개월", "2개월"]
    assert chart["values"] == [[100, 0.4, 0.2], [100, 0, None], [100, None, None]]
    assert (chart["low"], chart["high"], chart["clipped"]) == (0, 0.4, True)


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
    state = STATE.model_copy(update={"dimension": "customer_state"})
    for key in (STATE, state):
        parts = drawn(answered([key, SALES], [["SP", 6], ["RJ", 5]], total=[None, 10]))
        assert "BarChart" in parts
        assert not {"Waterfall", "Donut"} & parts.keys()
    assert "Donut" in drawn(answered([state, SALES], [["SP", 6], ["RJ", 4]], total=[None, 10]))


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
    rows: list[list[Cell]] = [[f"{i} 이상", i + 1] for i in range(count)]
    parts = drawn(answered([ranges, SALES], rows, total=[None, sum(range(count + 1))]))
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
    ["credit_card", "2017-01-01", 8], ["credit_card", "2017-02-01", 9],
    ["boleto", "2017-01-01", 3], ["boleto", "2017-02-01", 4],
    ["voucher", "2017-02-01", 1],
]


def test_months_go_down_and_categories_across() -> None:
    [table] = tables(answered([PAYMENT, MONTH, ORDERS], BY_PAYMENT, total=[None, None, 25]))
    assert [column["label"] for column in table["columns"]] == ["구매 월", "credit_card", "boleto", "voucher"]
    assert [list(row.values()) for row in table["rows"]] == [["2017-01", 8, 3, None], ["2017-02", 9, 4, 1]]
    assert (table["title"], table["whole"], table["total"]) == ("주문 수 (건) · 결제 수단별", 25, None)


class Absent(NamedTuple):
    zero_within: tuple[int, ...] | None
    shown: Cell


@pytest.mark.parametrize("case", [Absent(None, None), Absent((), 0), Absent((0,), 0), Absent((1,), 0)])
def test_a_missing_pair_is_zero_only_when_the_metric_counts_or_sums(case: Absent) -> None:
    metric = ORDERS.model_copy(update={"zero_within": case.zero_within})
    [table] = tables(answered([PAYMENT, MONTH, metric], BY_PAYMENT))
    assert list(table["rows"][0].values()) == ["2017-01", 8, 3, case.shown]


def test_a_share_is_blank_in_a_month_without_any_orders() -> None:
    share = ORDERS.model_copy(update={"is_ratio": True, "zero_within": (1,)})
    rows: list[list[Cell]] = [["credit_card", "2017-01-01", 0.6], ["boleto", "2017-01-01", 0.4],
                              [NO_DATA, "2017-02-01", None], ["credit_card", "2017-03-01", 1]]
    parts = drawn(answered([PAYMENT, MONTH, share], rows))
    assert [list(row.values())[:3] for row in parts["DataTable"]["rows"]] == [
        ["2017-01", 60, 40], ["2017-02", None, None], ["2017-03", 100, 0]]
    assert [value for _, month, value in points(parts["LineChart"]) if month == "2017-02"] == [None, None]


def test_a_missing_pair_is_the_same_in_the_picture_and_the_table() -> None:
    states = [STATE.model_copy(update={"title": title}) for title in ("고객 주", "판매자 주")]
    rows: list[list[Cell]] = [["SP", "SP", 5], ["SP", "RJ", 2], ["RJ", "SP", 3]]
    parts = drawn(answered([*states, ORDERS.model_copy(update={"zero_within": ()})], rows))
    assert sorted(value for row in parts["Heatmap"]["values"] for value in row) == [0, 2, 3, 5]
    assert sorted(value for row in cells(parts) for value in row[1:] if isinstance(value, int)) == [0, 2, 3, 5]


def test_a_total_that_is_not_the_sum_of_the_rows_has_another_name() -> None:
    reaction = answered([PAYMENT, MONTH, ORDERS], BY_PAYMENT, total=[None, None, 20])
    table = reaction.table.model_copy(update={"total_name": "전체"})
    [wide] = tables(reaction.model_copy(update={"table": table}))
    assert (wide["whole"], wide["wholeName"]) == (20, "전체")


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


APPROVED = "승인 기록 없음"


class Spread(NamedTuple):
    grain: Grain
    names: list[str]
    shown: list[str]


@pytest.mark.parametrize("case", [
    Spread(Grain.QUARTER, ["2017-01-01", "2017-04-01", APPROVED], ["2017 1분기", "2017 2분기", APPROVED]),
    Spread(Grain.MONTH, ["2017-01-01", "2017-02-01", APPROVED], ["2017-01", "2017-02", APPROVED]),
    Spread(Grain.YEAR, ["2017-01-01", "2018-01-01", "값 없음"], ["2017", "2018", "값 없음"]),
])
def test_column_without_a_date_keeps_its_name(case: Spread) -> None:
    by = Column(title="승인 시점", kind="dimension", grain=case.grain, empty=APPROVED)
    columns = [STATE, *(Column(title=name, kind="metric") for name in case.names)]
    reply = answered(columns, [["SP", 3, 2, 1], ["RJ", 3, 2, 1]])
    reply.table.across = Across(by=by, metric=ORDERS)
    [table] = tables(reply)
    assert [column["label"] for column in table["columns"][1:]] == case.shown


class Neighbors(NamedTuple):
    grain: Grain
    before: str
    after: str
    delta: float | None


@pytest.mark.parametrize("case", [
    Neighbors(Grain.MONTH, "2017-12-01", "2018-01-01", 50.0),
    Neighbors(Grain.MONTH, "2017-11-01", "2018-05-01", None),
    Neighbors(Grain.QUARTER, "2017-10-01", "2018-01-01", 50.0),
    Neighbors(Grain.QUARTER, "2017-07-01", "2018-01-01", None),
    Neighbors(Grain.YEAR, "2016-01-01", "2018-01-01", None),
    Neighbors(Grain.WEEK, "2017-12-25", "2018-01-01", 50.0),
    Neighbors(Grain.WEEK, "2017-12-18", "2018-01-01", None),
    Neighbors(Grain.DAY, "2018-02-28", "2018-03-01", 50.0),
    Neighbors(Grain.DAY, "2018-02-28", "2018-03-02", None),
])
def test_only_neighboring_periods_are_compared(case: Neighbors) -> None:
    time = Column(title="기간", kind="dimension", grain=case.grain)
    [message] = messages(answered([time, ORDERS, SALES], [[case.before, 10, 2], [case.after, 15, 3]]), "s")
    sparks = [part for part in message["createSurface"]["components"] if part["component"] == "Sparkline"]
    assert [(spark["delta"], bool(spark["against"])) for spark in sparks] == [(case.delta, case.delta is not None)] * 2


def test_wide_table_keeps_the_order_the_question_asked_for() -> None:
    dimensions = [{"id": "purchase_date", "grain": "month"}, {"id": "payment.type", "name": "수단"}]
    rows: list[list[Cell]] = [[month, kind, 1] for month in ("2017-02-01", "2017-01-01") for kind in ("b", "a")]
    ir = {"dimensions": dimensions, "order_by": [{"by": "purchase_date", "direction": "desc"}]}
    [table] = tables(answered([MONTH, PAYMENT, ORDERS], rows, ir=ir))
    assert [row["c0"] for row in table["rows"]] == ["2017-02", "2017-01"]
    assert [column["label"] for column in table["columns"]] == ["구매 월", "b", "a"]


@pytest.mark.parametrize("chosen", [
    {"order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 5}},
    {"having": [{"metric": "order_count", "op": ">", "value": 1}]},
])
def test_chosen_rows_stay_long_because_blanks_would_look_like_no_data(chosen: dict[str, Any]) -> None:
    [table] = tables(answered([PAYMENT, MONTH, ORDERS], BY_PAYMENT, ir=chosen))
    assert len(table["columns"]) == 3


class InOrder(NamedTuple):
    column: Column
    values: list[Cell]


@pytest.mark.parametrize("direction", ["asc", "desc"])
@pytest.mark.parametrize("case", [
    InOrder(Column(title="할부 횟수", kind="dimension", dimension="payment_installments"), [2, 9, 10]),
    InOrder(Column(title="상품 금액 구간", kind="dimension", names=["소액", "중간", "고액"]), ["소액", "중간", "고액"]),
    InOrder(Column(title="고객마다 센 주문 수", kind="dimension"), [1, 2, 11]),
])
def test_wide_table_keeps_the_asked_direction(direction: str, case: InOrder) -> None:
    asked = case.values if direction == "asc" else case.values[::-1]
    states: list[Cell] = ["SP", "RJ", "MG", "BA"]
    rows: list[list[Cell]] = [[value, state, 1] for value in asked for state in states]
    ir = {"dimensions": [{"id": "one", "name": "one"}, {"id": "customer_state"}],
          "order_by": [{"by": "one", "direction": direction}]}
    state = STATE.model_copy(update={"dimension": "customer_state"})
    parts = drawn(answered([case.column, state, ORDERS], rows, ir=ir))
    shown = cells(parts)
    headings = [column["label"] for column in parts["DataTable"]["columns"][1:]]
    assert [str(value) for value in asked] in ([str(row[0]) for row in shown], headings)


def test_period_without_data_does_not_add_a_group() -> None:
    hour = Column(title="시간대", kind="dimension", grain=Grain.HOUR)
    rows: list[list[Cell]] = [
        [0, "2017-01-01", 1], [1, "2017-01-01", 2], [None, "2017-02-01", 0], [0, "2017-03-01", 3], [1, "2017-03-01", 4],
    ]
    [table] = tables(answered([hour, MONTH, ORDERS], rows))
    assert [list(row.values()) for row in table["rows"]] == [["2017-01", 1, 2], ["2017-02", None, None], ["2017-03", 3, 4]]
    assert {series for series, _, _ in points(drawn(answered([hour, MONTH, ORDERS], rows))["LineChart"])} == {"0", "1"}


def test_group_without_a_name_stays_when_it_has_data() -> None:
    hour = Column(title="할부 횟수", kind="dimension", empty="결제 기록 없음", dimension="payment_installments")
    rows: list[list[Cell]] = [
        [1, "2017-01-01", 1], [None, "2017-01-01", 2], [1, "2017-02-01", 0], [None, "2017-02-01", 5],
    ]
    [table] = tables(answered([hour, MONTH, ORDERS], rows))
    assert [column["label"] for column in table["columns"]] == ["구매 월", "1", "결제 기록 없음"]


def counted(values: list[Cell], *, makes_whole: bool = True) -> dict[str, dict[str, Any]]:
    status = Column(title="주문 상태", kind="dimension", dimension="order_status")
    metric = ORDERS.model_copy(update={"makes_whole": makes_whole})
    return drawn(answered([status, metric], [[f"s{place}", value] for place, value in enumerate(values)]))


def test_few_parts_of_a_whole_are_a_donut() -> None:
    donut = counted([1, 7, None, 2])["Donut"]
    assert [(part["label"], part["value"]) for part in donut["slices"]] == [("s1", 7), ("s3", 2), ("s0", 1), ("s2", 0)]
    assert donut["total"] == 10


def test_small_parts_are_gathered() -> None:
    parts = counted([8, 7, 6, 5, 4, 3, 2, 1])
    assert [part["label"] for part in parts["Donut"]["slices"]] == ["s0", "s1", "s2", "s3", "s4", "그 밖 3개"]
    assert (parts["Donut"]["slices"][-1]["value"], parts["Donut"]["slices"][-1]["rest"]) == (6, True)
    assert len(parts["DataTable"]["rows"]) == 8


def test_only_parts_of_a_whole_are_a_donut() -> None:
    for parts in (counted([3, 2], makes_whole=False), counted([2, *[1] * 8]), counted([3, -1]), counted([3, 0])):
        assert "Donut" not in parts
        assert "BarChart" in parts


def mean_of(values: list[Cell], metric: Column) -> object:
    rows: list[list[Cell]] = [[f"2017-0{place}-01", value] for place, value in enumerate(values, start=1)]
    return drawn(answered([MONTH, metric], rows))["LineChart"].get("mean")


def test_single_line_has_the_mean_of_its_periods() -> None:
    counts = ORDERS.model_copy(update={"has_mean": True})
    assert mean_of([10, None, 20, 60], counts) == {"label": "월평균", "value": 30}
    assert mean_of([10, 20], counts) is None
    assert mean_of([10, 20, 60], ORDERS) is None


def test_lines_of_groups_have_no_mean() -> None:
    counts = ORDERS.model_copy(update={"has_mean": True})
    assert "mean" not in drawn(answered([PAYMENT, MONTH, counts], BY_PAYMENT))["LineChart"]


@pytest.mark.parametrize("groups", [3, 9])
def test_asked_shares_are_a_donut_until_there_are_many(groups: int) -> None:
    kind = Column(title="결제 수단", kind="dimension", dimension="payment_type")
    share = Column(title="비중(단위: %)", kind="metric", makes_whole=True)
    parts = drawn(answered([kind, share], [[f"k{place}", 100 / groups] for place in range(groups)]))
    assert ("Donut" in parts, "Waterfall" in parts) == (groups == 3, groups == 9)


def test_wide_tables_carry_the_rows_as_queried() -> None:
    rows: list[list[Cell]] = [
        ["card", "2017-01-01", 3, 30], ["boleto", "2017-01-01", 2, 20], ["card", "2017-02-01", 4, 40],
    ]
    reply = answered([PAYMENT, MONTH, ORDERS, SALES], rows, total=[None, None, 9, 90])
    for table in tables(reply):
        assert table["file"]["columns"] == ["결제 수단", "구매 월", "주문 수 (건)", "상품 매출 (헤알)"]
        assert sorted(table["file"]["rows"][:-1]) == [
            ["boleto", "2017-01", 2, 20], ["card", "2017-01", 3, 30], ["card", "2017-02", 4, 40]]
        assert table["file"]["rows"][-1] == ["합계", None, 9, 90]


def test_table_as_queried_needs_no_other_file() -> None:
    [table] = tables(answered([STATE, ORDERS], [["SP", 2], ["RJ", 1]]))
    assert table["file"] is None
    assert table["saveAs"] == "조회 결과"


def test_file_of_a_cut_result_says_so() -> None:
    rows: list[list[Cell]] = [["SP", 1, 2], ["RJ", 1, 1]]
    [table] = tables(answered([STATE, PAYMENT, ORDERS], rows, row_count=2000, total=["합계", "합계", 5000]))
    assert table["saveAs"] == "조회 결과(앞 2행)"
    assert table["total"] == {"c0": "전체 합계", "c1": None, "c2": 5000}


def test_file_of_a_spread_result_is_named_after_the_metric() -> None:
    reply = answered([STATE, Column(title="2017-01-01", kind="metric"), Column(title="2017-02-01", kind="metric")],
                     [["SP", 1, 2], ["RJ", 1, 1]])
    reply.table.across = Across(by=MONTH, metric=ORDERS)
    [table] = tables(reply)
    assert (table["saveAs"], table["file"]) == (table["title"], None)
    assert "주문 수" in table["saveAs"]


def test_pair_of_one_dimension_is_not_a_heatmap() -> None:
    def columns(tied: str | None) -> list[Column]:
        return [Column(title=f"카테고리 {place}", kind="dimension", tied=tied) for place in (1, 2)] + [ORDERS]

    rows: list[list[Cell]] = [["a", "b", 3], ["a", "c", 2], ["b", "b", 1], ["b", "c", 4]]
    crossed = drawn(answered(columns(None), rows))
    pair = drawn(answered(columns("category"), rows))
    assert "Heatmap" in crossed
    assert "Heatmap" not in pair
    assert cells(pair) == rows


NAMES = [f"주{place:02}" for place in range(MAX_BARS + 1)]
AVERAGE = Column(title="평균 리뷰 점수(단위: 점)", kind="metric")


LARGEST = [20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6]
MIXED = [*range(0, MAX_BARS + 1, 2), *range(1, MAX_BARS + 1, 2)]


class Asked(NamedTuple):
    direction: Literal["asc", "desc"] | None
    shown: list[int]
    told: str


@pytest.mark.parametrize("case", [
    Asked(None, LARGEST, "상위"), Asked("desc", LARGEST, "상위"), Asked("asc", list(range(MAX_TOP)), "하위"),
])
def test_many_categories_are_the_first_bars(case: Asked) -> None:
    rows: list[list[Cell]] = [[name, value, 5] for name, value in zip(NAMES, MIXED, strict=True)]
    metric = ORDERS.model_copy(update={"asked": case.direction})
    parts = drawn(answered([STATE, metric, AVERAGE], [*rows, ["빈 주", None, 5]]))
    assert [point["y"] for point in parts["BarChart"]["data"]] == case.shown
    assert parts["BarChart"]["subtitle"] == f"{MAX_BARS + 2}개 가운데 {case.told} {MAX_TOP}개"
    assert len(parts["DataTable"]["rows"]) == MAX_BARS + 2


@pytest.mark.parametrize("keys", [[STATE], [STATE, PAYMENT]], ids=["기준 하나", "성긴 두 기준"])
def test_the_metric_the_question_sorted_by_is_drawn(keys: list[Column]) -> None:
    rows: list[list[Cell]] = [[*["SP"] * len(keys), 1, 5], [*["RJ"] * len(keys), 9, 4], [*["MG"] * len(keys), 3, 2]]
    chart = drawn(answered([*keys, ORDERS, AVERAGE.model_copy(update={"asked": "desc"})], rows))["BarChart"]
    assert (chart["title"], [point["y"] for point in chart["data"]]) == ("평균 리뷰 점수 (점)", [5, 4, 2])


def test_a_row_without_the_first_metric_is_still_drawn() -> None:
    names = [*NAMES, "주끝"]
    rows: list[list[Cell]] = [[name, name, 5, value] for name, value in zip(NAMES, MIXED, strict=True)]
    metrics = [AVERAGE, ORDERS.model_copy(update={"asked": "desc"})]
    chart = drawn(answered([STATE, PAYMENT, *metrics], [*rows, ["주끝", "주끝", None, 99]]))["BarChart"]
    assert chart["data"][0] == {"x": "주끝 · 주끝", "y": 99}
    assert chart["subtitle"] == f"{len(names)}개 가운데 상위 {MAX_TOP}개"


NOW, BEFORE = (Column(title=f"{name}(단위: 건)", kind="metric", compared=(1, 2)) for name in ("올해", "작년"))


def test_two_values_to_compare_are_side_by_side() -> None:
    chart = drawn(answered([STATE, NOW, BEFORE], [["SP", 5, 3], ["RJ", 2, None]]))["PairedBars"]
    assert (chart["title"], chart["series"], chart["base"], chart["subtitle"]) == ("올해 · 작년 (건)", ["올해", "작년"], 1, "")
    assert chart["data"] == [{"x": "SP", "values": [5, 3]}, {"x": "RJ", "values": [2, None]}]


WHOLE = Column(title="고객 수(단위: 명)", kind="metric", is_added=True)
SOME = Column(title="다시 산 고객 수(단위: 명)", kind="metric", is_added=True)
RATIO = Column(title="재구매율", kind="metric", is_ratio=True, made_of=(2, 1))


def test_a_part_is_drawn_in_the_whole_beside_their_ratio() -> None:
    chart = drawn(answered([STATE, WHOLE, SOME, RATIO], [["SP", 10, 1, 0.1], ["RJ", 5, 1, 0.2]]))["PartBars"]
    assert (chart["title"], chart["unit"]) == ("재구매율", "명")
    assert chart["series"] == ["고객 수", "다시 산 고객 수", "재구매율"]
    assert chart["data"][0] == {"x": "SP", "whole": 10, "part": 1, "ratio": 10}


class Share(NamedTuple):
    shares: list[float | None]
    picture: str


@pytest.mark.parametrize("case", [
    Share([0.5, 0.1], "Rings"),
    Share([1, *[0.1] * (MAX_RINGS - 1)], "Rings"),
    Share([0.2, 0.1], "PartBars"),
    Share([0.5, *[0.1] * MAX_RINGS], "PartBars"),
    Share([0.5, None, 0.1], "PartBars"),
])
def test_rings_are_for_a_few_shares_that_are_not_all_small(case: Share) -> None:
    rows: list[list[Cell]] = [
        [f"주{n}", 0 if share is None else 100, 0 if share is None else share * 100, share]
        for n, share in enumerate(case.shares)
    ]
    assert case.picture in drawn(answered([STATE, WHOLE, SOME, RATIO], rows))


def test_a_ring_tells_its_part_and_whole() -> None:
    chart = drawn(answered([STATE, WHOLE, SOME, RATIO], [["SP", 10, 5, 0.5], ["RJ", 4, 1, 0.25]]))["Rings"]
    assert (chart["title"], chart["subtitle"], chart["unit"]) == ("재구매율", "다시 산 고객 수 / 고객 수", "명")
    assert chart["data"][0] == {"x": "SP", "ratio": 50, "parts": [5, 10]}


def test_rates_to_the_next_step_are_rings_and_other_ratios_are_bars() -> None:
    rows: list[list[Cell]] = [["SP", 0.5], ["RJ", 0.25]]
    ratio = Column(title="비율", kind="metric", is_ratio=True)
    chart = drawn(answered([STATE, ratio.model_copy(update={"is_step": True})], rows))["Rings"]
    assert (chart["subtitle"], chart["data"][0]) == ("고객 주(State)별", {"x": "SP", "ratio": 50, "parts": []})
    assert "BarChart" in drawn(answered([STATE, ratio], rows))


class Scores(NamedTuple):
    scores: list[float | None]
    full: int
    axis: tuple[float, float]


@pytest.mark.parametrize("case", [
    Scores([4.13, 4.18], 5, (3.5, 4.5)),
    Scores([4.2, 4.4], 5, (4, 5)),
    Scores([4.8, 5], 5, (4, 5)),
    Scores([2.5, None, 3.92], 5, (2.5, 4)),
    Scores([1, 5], 5, (1, 5)),
    Scores([0, 0.1], 5, (0, 1)),
    Scores([1.2, 1.3], 2, (1, 2)),
])
def test_scores_are_stars_with_a_dot_on_a_narrowed_axis(case: Scores) -> None:
    score = AVERAGE.model_copy(update={"full_marks": case.full})
    rows: list[list[Cell]] = [[f"주{n}", value] for n, value in enumerate(case.scores)]
    chart = drawn(answered([STATE, score], rows))["Ratings"]
    assert (chart["title"], chart["full"], chart["low"], chart["high"]) == ("평균 리뷰 점수", case.full, *case.axis)
    assert [point["values"] for point in chart["data"]] == [[value] for value in case.scores]


@pytest.mark.parametrize("count", [2, MAX_BARS + 1])
@pytest.mark.parametrize("columns", [
    [ORDERS], [AVERAGE.model_copy(update={"full_marks": 5})],
    [NOW, BEFORE], [AVERAGE.model_copy(update={"full_marks": 5, "compared": (1, 2)})] * 2,
])
def test_values_that_are_all_missing_are_only_a_table(columns: list[Column], count: int) -> None:
    rows: list[list[Cell]] = [[name, *([None] * len(columns))] for name in NAMES[:count]]
    parts = drawn(answered([STATE, *columns], rows))
    assert "DataTable" in parts
    assert not {"BarChart", "PairedBars", "Ratings"} & parts.keys()


@pytest.mark.parametrize("count", [2, MAX_BARS + 1])
def test_an_empty_ratio_leaves_the_whole_to_draw(count: int) -> None:
    rows: list[list[Cell]] = [[name, place + 1, None, None] for place, name in enumerate(NAMES[:count])]
    ratio = RATIO.model_copy(update={"asked": "desc"})
    asked = drawn(answered([STATE, WHOLE.model_copy(update={"is_added": False}), SOME, ratio], rows))
    assert asked["BarChart"]["title"] == "고객 수 (명)"
    assert "lead" not in asked["BarChart"]
    assert not {"BarChart", "PartBars", "Rings"} & drawn(answered([STATE, WHOLE, SOME, ratio], rows)).keys()


@pytest.mark.parametrize("count", [2, MAX_BARS + 1])
def test_an_empty_change_leaves_the_values_to_compare(count: int) -> None:
    growth = Column(title="증감률", kind="metric", is_ratio=True, asked="desc", compared=(1, 2))
    rows: list[list[Cell]] = [[name, place + 1, place, None] for place, name in enumerate(NAMES[:count])]
    assert "PairedBars" in drawn(answered([STATE, NOW, BEFORE, growth], rows))


@pytest.mark.parametrize("count", [2, MAX_BARS + 1])
def test_an_empty_base_leaves_the_other_value_to_draw(count: int) -> None:
    rows: list[list[Cell]] = [[name, None, place + 1] for place, name in enumerate(NAMES[:count])]
    columns = [column.model_copy(update={"compared": (2, 1)}) for column in (BEFORE, NOW)]
    assert drawn(answered([STATE, *columns], rows))["BarChart"]["title"] == "올해 (건)"


def test_two_scores_to_compare_share_the_axis() -> None:
    own, base = (
        AVERAGE.model_copy(update={"title": f"{name}(단위: 점)", "full_marks": 5, "compared": (1, 2)}) for name in ("주", "전국")
    )
    chart = drawn(answered([STATE, own, base], [["SP", 4.2, 4.1], ["RJ", 3.8, 4.1]]))["Ratings"]
    assert (chart["series"], chart["base"], chart["low"], chart["high"]) == (["주", "전국"], 1, 3.5, 4.5)
    assert chart["data"][0] == {"x": "SP", "values": [4.2, 4.1]}


class Chosen(NamedTuple):
    asked: int | None
    direction: Literal["asc", "desc"] | None
    first: str
    subtitle: str


@pytest.mark.parametrize("case", [
    Chosen(None, None, "큼", f"{MAX_BARS + 1}개 가운데 고객 수 상위 {MAX_TOP}개"),
    Chosen(3, "desc", "작음", f"{MAX_BARS + 1}개 가운데 재구매율 상위 {MAX_TOP}개"),
    Chosen(1, "asc", "작음", f"{MAX_BARS + 1}개 가운데 고객 수 하위 {MAX_TOP}개"),
])
def test_the_whole_picks_the_rows_unless_the_question_did(case: Chosen) -> None:
    rows: list[list[Cell]] = [["큼", 1000, 1, 0.001], ["작음", 1, 1, 1.0]]
    rows += [[f"주{n}", 10 + n, 5, 5 / (10 + n)] for n in range(MAX_BARS - 1)]
    columns = [STATE, WHOLE, SOME, RATIO]
    if case.asked is not None:
        columns[case.asked] = columns[case.asked].model_copy(update={"asked": case.direction})
    chart = drawn(answered(columns, rows))["PartBars"]
    assert (chart["data"][0]["x"], chart["subtitle"]) == (case.first, case.subtitle)


def test_only_many_figures_come_with_a_table() -> None:
    few, many = (drawn(answered([ORDERS] * count, [[*range(count)]])) for count in (MAX_FIGURES, MAX_FIGURES + 1))
    assert "DataTable" not in few and "DataTable" in many


def test_added_values_do_not_replace_what_other_pictures_draw() -> None:
    month = Column(title="구매 월", kind="dimension", grain=Grain.MONTH)
    rows: list[list[Cell]] = [["2017-01-01", 10, 5, 0.5], ["2017-02-01", 4, 1, 0.25]]
    line = drawn(answered([month, WHOLE, SOME, RATIO], rows))["LineChart"]
    assert [point["y"] for point in line["data"]] == [50, 25]
    figures = drawn(answered([WHOLE, SOME, RATIO.model_copy(update={"made_of": (1, 0)})], [[10, 5, 0.5]]))["StatGroup"]
    assert [item["value"] for item in figures["items"]] == [50, 10, 5]


def test_growth_picks_the_rows_of_the_two_values() -> None:
    growth = Column(title="증감률", kind="metric", is_ratio=True, compared=(1, 2), asked="asc")
    rows: list[list[Cell]] = [[name, 5, 3, value / 100] for name, value in zip(NAMES, MIXED, strict=True)]
    chart = drawn(answered([STATE, NOW, BEFORE, growth], rows))["PairedBars"]
    assert chart["subtitle"] == f"{len(NAMES)}개 가운데 증감률 하위 {MAX_TOP}개"
    assert chart["data"][0] == {"x": "주00", "values": [5, 3]}
    assert [point["x"] for point in chart["data"][:2]] == ["주00", NAMES[MIXED.index(1)]]


def part_columns(first: int) -> list[Column]:
    parts = tuple(range(first, first + 3))
    return [Column(title=f"{name}(단위: 건)", kind="metric", parts=parts) for name in ("일찍", "당일", "늦게")]


def test_parts_of_each_row_are_stacked() -> None:
    rows: list[list[Cell]] = [["SP", 8, None, 2], ["RJ", 1, 1, 2], ["MG", 0, 0, 0]]
    chart = drawn(answered([STATE, *part_columns(1)], rows))["StackedBars"]
    assert (chart["title"], chart["series"]) == ("일찍 · 당일 · 늦게 구성", ["일찍", "당일", "늦게"])
    assert chart["data"] == [{"x": "SP", "values": [8, 0, 2]}, {"x": "RJ", "values": [1, 1, 2]}]
    many: list[list[Cell]] = [[name, value, 1, 1] for name, value in zip(NAMES, MIXED, strict=True)]
    chart = drawn(answered([STATE, *part_columns(1)], many))["StackedBars"]
    assert chart["subtitle"] == "행마다 합을 100%로 봄 · 21개 가운데 합 상위 15개"
    assert [point["values"][0] for point in chart["data"]] == LARGEST


def test_columns_keep_their_partners_when_a_fixed_dimension_is_left_out() -> None:
    parts = drawn(answered([PAYMENT, STATE, *part_columns(2)], [["card", "SP", 8, 1, 2], ["card", "RJ", 1, 1, 2]]))
    assert [point["values"] for point in parts["StackedBars"]["data"]] == [[8, 1, 2], [1, 1, 2]]


class Same(NamedTuple):
    metric: Column
    value: float
    told: str


@pytest.mark.parametrize("columns", [[STATE], [STATE, PAYMENT]], ids=["기준 하나", "성긴 두 기준"])
@pytest.mark.parametrize("case", [
    Same(ORDERS, 1, "주문 수: 21개 모두 1건"), Same(ORDERS, 1200, "주문 수: 21개 모두 1,200건"), Same(ORDERS, 0, "주문 수: 21개 모두 0건"),
    Same(Column(title="비중", kind="metric", is_ratio=True), 0.5, "비중: 21개 모두 50%"),
    Same(Column(title="비중", kind="metric", is_ratio=True), 0.00001234, "비중: 21개 모두 0.0012%"),
    Same(SALES, 0.1 + 0.2, "상품 매출: 21개 모두 0.3헤알"),
])
def test_bars_of_one_size_are_told_in_a_line(columns: list[Column], case: Same) -> None:
    rows: list[list[Cell]] = [[*[name] * len(columns), case.value] for name in NAMES]
    parts = drawn(answered([*columns, case.metric], rows))
    assert "BarChart" not in parts
    assert parts["Alert"]["title"] == case.told
    assert len(parts["DataTable"]["rows"]) == len(NAMES)


def test_a_missing_value_is_not_the_same_value() -> None:
    parts = drawn(answered([STATE, ORDERS], [["SP", 1], ["RJ", 1], ["MG", None]]))
    assert "BarChart" in parts
    assert "Alert" not in parts


def test_a_few_categories_have_no_cut() -> None:
    rows: list[list[Cell]] = [[name, place] for place, name in enumerate(NAMES[:MAX_BARS])]
    chart = drawn(answered([STATE, ORDERS], rows))["BarChart"]
    assert len(chart["data"]) == MAX_BARS
    assert not {"subtitle", "upright"} & chart.keys()


@pytest.mark.parametrize("key", [
    Column(title="시간대", kind="dimension", grain=Grain.HOUR),
    Column(title="할부 횟수", kind="dimension", dimension="payment_installments", empty="결제 기록 없음"),
])
def test_many_numbers_are_columns_in_their_own_order(key: Column) -> None:
    rows: list[list[Cell]] = [[None, 1], *([value, value * 7 % 24] for value in range(23, -1, -1))]
    parts = drawn(answered([key, ORDERS.model_copy(update={"asked": "desc"})], rows))
    chart = parts["BarChart"]
    assert [point["x"] for point in chart["data"]] == [*map(str, range(24)), key.empty or "값 없음"]
    assert chart["upright"]
    assert "subtitle" not in chart


def test_scores_of_many_ordered_values_are_all_stars_in_that_order() -> None:
    hour = Column(title="시간대", kind="dimension", grain=Grain.HOUR)
    rows: list[list[Cell]] = [[value, 4 + value / 100] for value in range(23, -1, -1)]
    chart = drawn(answered([hour, AVERAGE.model_copy(update={"full_marks": 5, "asked": "desc"})], rows))["Ratings"]
    assert [point["x"] for point in chart["data"]] == [*map(str, range(24))]
    assert "가운데" not in chart["subtitle"]


def pair_of(tied: str | None) -> list[Column]:
    return [Column(title=title, kind="dimension", tied=tied) for title in ("도시", "주")]


def test_two_tied_columns_are_one_bar() -> None:
    parts = drawn(answered([*pair_of("customer_city"), ORDERS], [["a", "SP", 1], ["a", "RJ", 3], ["b", None, 2]]))
    assert [(point["x"], point["y"]) for point in parts["BarChart"]["data"]] == [
        ("a · SP", 1), ("a · RJ", 3), ("b · 값 없음", 2)]
    many: list[list[Cell]] = [[name, "SP" if place % 2 else "RJ", place] for place, name in enumerate(NAMES)]
    chart = drawn(answered([*pair_of("customer_city"), ORDERS], many))["BarChart"]
    assert (chart["data"][0]["x"], chart["subtitle"]) == ("주20 · RJ", "21개 가운데 상위 15개")


@pytest.mark.parametrize("other", [STATE, MONTH], ids=["범주", "기간"])
def test_mostly_empty_pairs_are_bars(other: Column) -> None:
    months = [f"2017-{place:02}" for place in range(1, 11)]
    rows: list[list[Cell]] = [[f"a{month}", f"{month}-01", place] for place, month in enumerate(months)]
    parts = drawn(answered([PAYMENT, other, ORDERS], rows))
    assert "Heatmap" not in parts
    ending = "" if other is MONTH else "-01"
    assert [point["x"] for point in parts["BarChart"]["data"]] == [f"a{month} · {month}{ending}" for month in months]


class Size(NamedTuple):
    states: int
    shown: tuple[int, int]


@pytest.mark.parametrize("is_spread", [True, False])
@pytest.mark.parametrize("case", [Size(5, (4, 5)), Size(27, (27, 4)), Size(40, (MAX_TOP, 4))])
def test_heatmap_keeps_its_columns_narrow_and_its_rows_few(case: Size, is_spread: bool) -> None:
    kinds = ["card", "boleto", "voucher", "debit"]
    if is_spread:
        reply = answered([STATE, *(Column(title=kind, kind="metric") for kind in kinds)],
                         [[f"주{place:02}", place, place, place, place] for place in range(case.states)])
        reply.table.across = Across(by=PAYMENT, metric=ORDERS)
    else:
        reply = answered([STATE, PAYMENT, ORDERS],
                         [[f"주{place:02}", kind, place] for place in range(case.states) for kind in kinds])
    chart = drawn(reply)["Heatmap"]
    assert (len(chart["ys"]), len(chart["xs"])) == case.shown
    if case.states == 40:
        assert chart["ys"][0] == "주39"
        assert chart["subtitle"].endswith("40개 가운데 평균이 큰 15개")


def test_rows_of_a_heatmap_that_are_periods_are_not_cut() -> None:
    days: list[list[Cell]] = [[f"2017-{month:02}-{day:02}", f"k{kind}", 1]
                              for month in (1, 2) for day in range(1, 29) for kind in range(7)]
    day = Column(title="구매 날짜", kind="dimension", grain=Grain.DAY)
    assert "Heatmap" not in drawn(answered([day, PAYMENT, ORDERS], days))


def test_cohort_by_calendar_month_is_counted_from_its_first_month() -> None:
    first = Column(title="첫 구매 월", kind="dimension", grain=Grain.MONTH)
    customers = ORDERS.model_copy(update={"zero_within": ()})
    rows: list[list[Cell]] = [
        [f"2017-{start:02}-01", f"2017-{month:02}-01", 1]
        for start in range(1, 10) for month in range(start, 10) if (start, month) != (1, 3)]
    parts = drawn(answered([first, MONTH, customers], rows))
    assert parts["Heatmap"]["values"][0] == [1, 1, 0, *[1] * 6]
    assert parts["Heatmap"]["values"][8] == [*[None] * 8, 1]
    assert [row[1:] for row in cells(parts)] == parts["Heatmap"]["values"]


@pytest.mark.parametrize("is_start", [True, False])
def test_only_a_starting_month_is_left_out_of_the_shades(is_start: bool) -> None:
    first = Column(title="첫 달", kind="dimension", grain=Grain.MONTH, is_start=is_start)
    rows: list[list[Cell]] = [
        ["2017-01-01", "2017-01-01", 900], ["2017-01-01", "2017-02-01", 5], ["2017-01-01", "2017-03-01", 2],
        ["2017-02-01", "2017-02-01", 800], ["2017-02-01", "2017-03-01", 7]]
    chart = drawn(answered([first, MONTH, ORDERS], rows))["Heatmap"]
    assert (chart["low"], chart["high"], chart["clipped"]) == ((2, 7, True) if is_start else (2, 900, False))


def test_long_cohort_is_a_table_as_wide_as_its_heatmap() -> None:
    first = Column(title="첫 구매 월", kind="dimension", grain=Grain.MONTH)
    months = [f"{year}-{month:02}-01" for year in (2017, 2018) for month in range(1, 13)]
    rows: list[list[Cell]] = [[start, month, 1] for start in months for month in months if start <= month]
    parts = drawn(answered([first, MONTH, ORDERS], rows))
    columns = [column["label"] for column in parts["DataTable"]["columns"]]
    assert columns == ["첫 구매 월", *(month[:7] for month in months)]
    assert [row[1:] for row in cells(parts)] == parts["Heatmap"]["values"]


class OneRow(NamedTuple):
    keys: list[Column]
    names: list[Cell]
    told: str


@pytest.mark.parametrize("case", [
    OneRow([MONTH], ["2017-11-01"], " · 2017-11"),
    OneRow(pair_of("customer_city"), ["sao paulo", "SP"], " · sao paulo · SP"),
    OneRow([STATE], [None], " · 주 없음"),
    OneRow([STATE], [True], ""),
])
def test_one_row_is_a_figure_with_its_name(case: OneRow) -> None:
    parts = drawn(answered([*case.keys, ORDERS, SALES], [[*case.names, 7, 90.5]]))
    assert [(item["label"], item["value"], item["unit"]) for item in parts["StatGroup"]["items"]] == [
        (f"주문 수{case.told}", 7, "건"), (f"상품 매출{case.told}", 90.5, "헤알")]
    assert len(parts["DataTable"]["rows"]) == 1


@pytest.mark.parametrize("is_start", [True, False])
def test_a_spread_cohort_is_blank_before_its_first_value(is_start: bool) -> None:
    months = [f"2017-{month:02}-01" for month in range(1, 5)]
    first = Column(title="첫 달", kind="dimension", grain=Grain.MONTH, is_start=is_start)
    metric = ORDERS.model_copy(update={"zero_within": ()})
    across = Across(by=Column(title="구매 월", kind="dimension", grain=Grain.MONTH), metric=metric)
    rows: list[list[Cell]] = [
        [months[0], 900, 5, 0, 6], [months[1], 0, 800, 7, 2], [months[2], 0, 0, 700, 3], [months[3], 0, 0, 0, 600],
    ]
    reply = answered([first, *(Column(title=f"{month}(단위: 건)", kind="metric") for month in months)], rows)
    reply = reply.model_copy(update={"table": reply.table.model_copy(update={"across": across})})
    parts = drawn(reply)
    chart = parts["Heatmap"]
    expected = [[900, 5, 0, 6], [None, 800, 7, 2], [None, None, 700, 3], [None, None, None, 600]]
    assert chart["values"] == expected
    assert (chart["low"], chart["high"]) == ((0, 7) if is_start else (0, 900))
    assert [row[1:] for row in cells(parts)] == expected


def test_days_of_a_month_by_hour_keep_the_hours_across() -> None:
    day = Column(title="구매일", kind="dimension", grain=Grain.DAY)
    hour = Column(title="구매 시간대", kind="dimension", grain=Grain.HOUR)
    rows: list[list[Cell]] = [[f"2018-01-{d:02}", h, d + h] for d in range(1, 32) for h in range(24)]
    chart = drawn(answered([day, hour, ORDERS], rows))["Heatmap"]
    assert (len(chart["ys"]), len(chart["xs"])) == (31, 24)


class Ranking(NamedTuple):
    asked: Literal["asc", "desc"] | None
    counts: list[int | None]
    is_led: bool


@pytest.mark.parametrize(
    "case",
    [
        Ranking("desc", [9, 5, 2], True),
        Ranking("asc", [2, 5, 9], True),
        Ranking("desc", [9, 9, 2], False),
        Ranking(None, [9, 5, 2], False),
        Ranking("desc", [5, 3, 9, 2], False),
        Ranking("desc", [9, 3, 5, 2], False),
        Ranking("asc", [2, 5, 3], False),
        Ranking("desc", [9, 5, None], True),
        Ranking("desc", [None, 5, 2], False),
    ],
    ids=str,
)
def test_only_a_ranking_with_one_first_place_marks_the_first_bar(case: Ranking) -> None:
    orders = ORDERS.model_copy(update={"asked": case.asked})
    chart = drawn(answered([STATE, orders], [[f"s{at}", count] for at, count in enumerate(case.counts)]))["BarChart"]
    assert chart.get("lead", False) is case.is_led
