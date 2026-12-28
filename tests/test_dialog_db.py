from collections.abc import Iterator
from typing import Any

import duckdb
import pytest
from eval_rows import eval_rows, gold_turns
from eval_set import EVAL
from evaluate import turns_before
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.dialog import dialog_messages, resolve
from text_to_sql.ir import IR
from text_to_sql.validate import Problems, validate

ORDERS = {"id": "order_count"}
JULY = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-07-01", "end": "2018-08-01"}
AUGUST = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-08-01", "end": "2018-09-01"}
GAP = {"start": "purchase_date", "end": "purchase_date", "unit": "day", "neighbor": "previous"}
DAYS = {"start": "purchase_date", "end": "delivered_date", "unit": "day"}

type Rows = list[tuple[Any, ...]]


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def run(raw: dict[str, Any], before: list[IR | None], con: duckdb.DuckDBPyConnection) -> tuple[IR, Compiled, Rows]:
    ir, problems = resolve(IR.model_validate(raw), before, ONTOLOGY)
    assert problems == []
    assert validate(ir, ONTOLOGY) == Problems([], [])
    compiled = compile_ir(ir, ONTOLOGY)
    return ir, compiled, con.sql(compiled.sql()).fetchall()


def from_result(column: str, turn: int = 1) -> dict[str, Any]:
    return {"kind": "from_result", "turn": turn, "column": column}


FIRST: dict[str, dict[str, Any]] = {
    "seller": {"dimensions": [{"id": "seller"}]},
    "city_with_its_state": {"dimensions": [{"id": "customer_city"}]},
    "category_with_empty_name": {"dimensions": [{"id": "product_category"}]},
    "empty_category": {
        "dimensions": [{"id": "product_category"}],
        "having": [{"dimension": "product_category", "op": "=", "value": "카테고리 없음"}]},
    "score_with_null": {"dimensions": [{"id": "review_score"}]},
    "day": {"dimensions": [{"id": "purchase_date", "grain": "day"}]},
    "weekday": {"dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]},
    "hour": {"dimensions": [{"id": "purchase_date", "grain": "hour"}]},
    "days_in_bins": {"dimensions": [{"name": "days", "elapsed": DAYS, "bins": [5, 10]}]},
    "days_since_the_previous_purchase": {"dimensions": [{"name": "gap", "elapsed": GAP, "bins": [30, 90]}]},
}


@pytest.mark.parametrize("name", FIRST)
def test_every_value_in_the_earlier_result_is_chosen(name: str, con: duckdb.DuckDBPyConnection) -> None:
    """앞 결과의 절반만 남긴 뒤 그 대상으로 다시 묻는다. 고른 것이 빠지거나 남으면 값이 다르다."""
    raw = {"metrics": [ORDERS], "filters": [JULY], **FIRST[name]}
    _, _, whole = run(raw, [], con)
    order = [{"by": "order_count", "direction": "desc"}]
    first, compiled, chosen = run(raw | {"order_by": order, "limit": {"n": max(1, len(whole) // 2)}}, [], con)
    column = compiled.columns[0]
    again = {"metrics": [ORDERS], "filters": [JULY, from_result(column)], "dimensions": raw["dimensions"]}
    _, _, rows = run(again, [first], con)
    assert sorted(map(repr, rows)) == sorted(map(repr, chosen))


def test_total_row_is_not_a_member(con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [ORDERS], "dimensions": [{"id": "customer_state"}], "filters": [JULY], "totals": "all",
        "order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 3}}
    first, _, chosen = run(raw, [], con)
    filters = [JULY, from_result("customer_state")]
    _, _, rows = run({"metrics": [ORDERS], "dimensions": [{"id": "customer_state"}], "filters": filters}, [first], con)
    assert len(chosen) == 4
    assert sorted(rows) == sorted(chosen[:3])


def test_only_columns_that_were_shown_are_members(con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [ORDERS], "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "customer_state"}],
        "filters": [JULY], "spread": {"dimension": "customer_state", "n": 3}}
    first, compiled, rows = run(raw, [], con)
    shown, _ = compiled.shown(rows)
    again = {"metrics": [ORDERS], "dimensions": [{"id": "customer_state"}], "filters": [from_result("customer_state")]}
    _, _, found = run(again, [first], con)
    assert {row[0] for row in found} == set(shown[1:])


AMOUNT = {"id": "product_amount"}
MONTH = {"id": "purchase_date", "grain": "month"}
YEAR_2018 = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}
BEST_MONTHS = {
    "metrics": [AMOUNT], "dimensions": [MONTH], "filters": [YEAR_2018],
    "order_by": [{"by": "product_amount", "direction": "desc"}], "limit": {"n": 3}}


@pytest.mark.parametrize("calc", [
    {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "difference"},
    {"type": "moving_average", "along": "purchase_date", "n": 3},
])
def test_periods_of_an_earlier_result_are_chosen_after_looking_back(
    con: duckdb.DuckDBPyConnection, calc: dict[str, Any]
) -> None:
    first, _, best = run(BEST_MONTHS, [], con)
    asked = {"metrics": [{**AMOUNT, "calc": [calc]}], "dimensions": [MONTH]}
    narrowed, problems = resolve(IR.model_validate({**asked, "filters": [from_result("purchase_date")]}), [first], ONTOLOGY)
    assert problems == []
    [reason] = validate(narrowed, ONTOLOGY).rejected
    assert "having" in reason

    months = [str(month) for month, _ in best]
    chosen = {**asked, "filters": [YEAR_2018], "having": [{"dimension": "purchase_date", "op": "in", "value": months}]}
    _, _, found = run(chosen, [first], con)
    _, _, every = run({**asked, "filters": [YEAR_2018]}, [], con)
    assert sorted(found) == sorted(row for row in every if str(row[0]) in months)
    assert len(found) == len(months)


def test_rows_of_a_spread_result_are_members_without_a_value_in_the_columns(con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [ORDERS], "dimensions": [{"id": "seller"}, {"id": "customer_state"}],
           "spread": {"dimension": "customer_state", "n": 3}}
    first, compiled, rows = run(raw, [], con)
    _, shown = compiled.shown(rows)
    _, _, found = run({"metrics": [{"id": "seller_count"}], "filters": [from_result("seller")]}, [first], con)
    assert found == [(len(shown),)]


def test_results_of_two_turns_meet_in_a_third(con: duckdb.DuckDBPyConnection) -> None:
    by_seller = {"metrics": [ORDERS], "dimensions": [{"id": "seller"}]}
    first, _, july = run(by_seller | {"filters": [JULY]}, [], con)
    second, _, august = run(by_seller | {"filters": [AUGUST, from_result("seller")]}, [first], con)
    _, _, rows = run(by_seller | {"filters": [from_result("seller", 2), from_result("seller")]}, [first, second], con)
    sellers = {row[0] for row in august}
    assert sellers < {row[0] for row in july}
    assert {row[0] for row in rows} == sellers


def test_members_narrow_one_metric_and_leave_the_total(con: duckdb.DuckDBPyConnection) -> None:
    by_state = {"metrics": [ORDERS], "dimensions": [{"id": "customer_state"}], "filters": [JULY]}
    order = {"order_by": [{"by": "order_count", "direction": "desc"}], "limit": {"n": 2}}
    first, _, top = run(by_state | order, [], con)
    _, _, whole = run({"metrics": [ORDERS], "filters": [JULY]}, [], con)
    share = {
        "metrics": [{"id": "order_count", "name": "part", "filters": [from_result("customer_state")]}, ORDERS],
        "filters": [JULY]}
    _, _, rows = run(share, [first], con)
    assert rows == [(sum(row[1] for row in top), whole[0][0])]


def test_empty_counts_read_the_earlier_result_too(con: duckdb.DuckDBPyConnection) -> None:
    first, _, _ = run({"metrics": [ORDERS], "dimensions": [{"id": "seller"}], "filters": [JULY]}, [], con)
    _, compiled, _ = run({
        "metrics": [{"aggregate": "count_distinct", "per": "product", "name": "categories",
                     "of": {"id": "product_category"}}],
        "filters": [from_result("seller")]}, [first], con)
    assert compiled.without_values
    for empty in compiled.without_values:
        assert len(con.sql(empty.query.sql(dialect="duckdb")).fetchall()) == 1


def test_every_dialog_turn_gets_its_earlier_dialog(con: duckdb.DuckDBPyConnection) -> None:
    graded = [row for name, row in eval_rows(EVAL) if name.startswith("dialogs/")]
    for row in graded:
        before = gold_turns(row["before"], lambda sql: con.sql(sql).fetchall(), ONTOLOGY)
        assert len(before) == len(row["before"])
        for turn, earlier in zip(before, row["before"], strict=True):
            assert (turn.result is None) == (earlier["kind"] == "ambiguous")
            if earlier["kind"] == "ambiguous":
                assert '"ir"' not in turn.text


def test_messages_of_a_turn_begin_those_of_the_next(con: duckdb.DuckDBPyConnection) -> None:
    calls: list[str] = []

    def shuffled(sql: str) -> Rows:
        calls.append(sql)
        return con.sql(sql).fetchall()[:: -1 if len(calls) % 2 else 1]

    rows = [row for name, row in eval_rows(EVAL) if name == "dialogs/dev"]
    before = turns_before(rows, shuffled, ONTOLOGY)
    sent = {row["id"]: dialog_messages("지시문", row["sentence"], before[row["id"]]) for row in rows}
    pairs = [(id_, f"{id_.partition('-')[0]}-{int(id_.partition('-')[2]) + 1}") for id_ in sent]
    followed = [(id_, after) for id_, after in pairs if after in sent]
    assert followed
    assert [after for id_, after in followed if sent[after][: len(sent[id_])] != sent[id_]] == []
