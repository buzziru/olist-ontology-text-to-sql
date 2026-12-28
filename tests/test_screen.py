"""결과의 모양마다 무엇으로 그리는지."""

from typing import Any

import pytest

from text_to_sql.compiler import NO_DATA
from text_to_sql.screen import MAX_BARS, MAX_LINES, messages
from text_to_sql.service import Answered, Cell, Clarified, Column, Failed, Reaction, Rejected, Table, TermToClarify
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
    assert root["children"] + inner == [part["id"] for part in parts]
    assert all(part["id"].isidentifier() for part in parts)
    return {part["component"]: part for part in parts}


def cells(parts: dict[str, dict[str, Any]]) -> list[list[Cell]]:
    return [list(row.values()) for row in parts["DataTable"]["rows"]]


def points(chart: dict[str, Any]) -> list[tuple[str, str, Cell]]:
    return [(point["series"], point["x"], point["y"]) for point in chart["data"]]


def test_one_number_is_a_figure() -> None:
    parts = drawn(answered([ORDERS], [[7]]))
    assert parts["StatGroup"]["items"] == [{"label": "주문 수", "unit": "건", "value": 7}]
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
        [str(i), month, 1] for i in range(MAX_LINES + 1) for month in ("2017-01-01", "2017-02-01")]),
    "차원 셋": answered([STATE, MONTH, WEEKDAY, ORDERS], [["SP", "2017-01-01", "월", 1], ["SP", "2017-02-01", "화", 2]]),
    "행이 잘림": answered([STATE, ORDERS], [["SP", 1], ["RJ", 2]], row_count=2000),
    "범주 하나": answered([STATE, ORDERS], [["SP", 1]]),
    "기간 하나": answered([STATE, MONTH, ORDERS], [["SP", "2017-01-01", 1], ["RJ", "2017-01-01", 1]]),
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
