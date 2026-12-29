"""집계할 행이 없는 경과 개월을 채운 결과를, IR을 보지 않고 쓴 정답 SQL과 대조한다."""

from collections.abc import Iterator
from typing import Any, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.dialog import resolve
from text_to_sql.ir import IR
from text_to_sql.validate import validate

type Item = dict[str, Any]

COHORT = {"id": "first_purchase_date", "grain": "month", "name": "cohort"}
BY_MONTH = [{"by": "cohort"}, {"by": "months"}]


def months(end: str = "purchase_date") -> Item:
    return {"elapsed": {"start": "first_purchase_date", "end": end, "unit": "month"}, "name": "months"}


def between(start: str, end: str, dimension: str = "first_purchase_date") -> Item:
    return {"kind": "time_range", "dimension": dimension, "start": start, "end": end}


IN_2017 = between("2017-01-01", "2018-01-01")
BUYERS = {"id": "customer_count"}
RATE = {"id": "customer_count", "name": "rate", "calc": [{"type": "share", "within": ["cohort"]}]}
SO_FAR = {"type": "running_total", "along": "months"}
OF_COHORT = {"type": "divide", "metric": "customer_count", "split_by": {"months": None}}


class Asked(NamedTuple):
    ir: Item
    sql: str


BY_MONTHS_SINCE = Asked(
    {"metrics": [BUYERS, RATE], "dimensions": [COHORT, months()], "filters": [IN_2017], "order_by": BY_MONTH}, """
    WITH last_month AS (
        SELECT CAST(DATE_TRUNC('month', MAX(purchased_at)) AS DATE) AS m
        FROM gold.fact_orders
        WHERE order_status = 'delivered'
    ),
    members AS (
        SELECT customer_unique_id,
               CAST(DATE_TRUNC('month', first_purchase_at) AS DATE) AS cohort
        FROM gold.dim_customers
        WHERE first_purchase_at >= TIMESTAMP '2017-01-01'
          AND first_purchase_at < TIMESTAMP '2018-01-01'
    ),
    sizes AS (
        SELECT cohort, COUNT(*) AS cohort_size
        FROM members
        GROUP BY cohort
    ),
    grid AS (
        SELECT s.cohort, s.cohort_size,
               UNNEST(GENERATE_SERIES(0, DATE_DIFF('month', s.cohort, l.m))) AS months
        FROM sizes s CROSS JOIN last_month l
    ),
    active AS (
        SELECT m.cohort,
               DATE_DIFF('month', m.cohort, CAST(o.purchased_at AS DATE)) AS months,
               COUNT(DISTINCT m.customer_unique_id) AS customers
        FROM members m
        JOIN gold.fact_orders o
          ON o.customer_unique_id = m.customer_unique_id
         AND o.order_status = 'delivered'
        GROUP BY 1, 2
    )
    SELECT g.cohort, g.months,
           COALESCE(a.customers, 0) AS customers,
           COALESCE(a.customers, 0) / CAST(g.cohort_size AS DOUBLE) AS rate
    FROM grid g
    LEFT JOIN active a ON a.cohort = g.cohort AND a.months = g.months
    ORDER BY g.cohort, g.months
""")
RUNNING = Asked(
    {
        "metrics": [
            {"id": "repeat_customer_count", "name": "so_far", "calc": [SO_FAR]},
            {"id": "repeat_customer_count", "name": "rate", "calc": [SO_FAR, OF_COHORT]},
        ],
        "dimensions": [COHORT, months("second_purchase_date")],
        "filters": [between("2016-10-01", "2018-01-01")],
        "order_by": BY_MONTH,
    }, """
    WITH last_month AS (
        SELECT CAST(DATE_TRUNC('month', MAX(purchased_at)) AS DATE) AS m
        FROM gold.fact_orders
        WHERE order_status = 'delivered'
    ),
    members AS (
        SELECT customer_unique_id,
               CAST(DATE_TRUNC('month', first_purchase_at) AS DATE) AS cohort,
               DATE_DIFF('month', CAST(first_purchase_at AS DATE),
                         CAST(second_purchase_at AS DATE)) AS months_to_second
        FROM gold.dim_customers
        WHERE first_purchase_at >= TIMESTAMP '2016-10-01'
          AND first_purchase_at < TIMESTAMP '2018-01-01'
    ),
    sizes AS (
        SELECT cohort, COUNT(*) AS cohort_size
        FROM members
        GROUP BY cohort
    ),
    grid AS (
        SELECT s.cohort, s.cohort_size,
               UNNEST(GENERATE_SERIES(0, DATE_DIFF('month', s.cohort, l.m))) AS months
        FROM sizes s CROSS JOIN last_month l
    )
    SELECT g.cohort, g.months,
           COUNT(m.customer_unique_id) AS repeat_customers,
           COUNT(m.customer_unique_id) / CAST(g.cohort_size AS DOUBLE) AS rate
    FROM grid g
    LEFT JOIN members m
      ON m.cohort = g.cohort
     AND m.months_to_second <= g.months
    GROUP BY g.cohort, g.months, g.cohort_size
    ORDER BY g.cohort, g.months
""")
IN_ONE_GROUP = Asked(
    {"metrics": [BUYERS], "dimensions": [months()], "filters": [between("2016-01-01", "2017-01-01")],
     "order_by": [{"by": "months"}]}, """
    WITH active AS (
        SELECT DATE_DIFF('month', CAST(c.first_purchase_at AS DATE),
                         CAST(o.purchased_at AS DATE)) AS months,
               COUNT(DISTINCT c.customer_unique_id) AS customers
        FROM gold.dim_customers c
        JOIN gold.fact_orders o
          ON o.customer_unique_id = c.customer_unique_id
         AND o.order_status = 'delivered'
        WHERE c.first_purchase_at >= TIMESTAMP '2016-01-01'
          AND c.first_purchase_at < TIMESTAMP '2017-01-01'
        GROUP BY 1
    ),
    grid AS (
        SELECT UNNEST(GENERATE_SERIES(0, (
            SELECT DATE_DIFF('month', MIN(c.first_purchase_at), MAX(o.purchased_at))
            FROM gold.dim_customers c CROSS JOIN (
                SELECT MAX(purchased_at) AS purchased_at FROM gold.fact_orders WHERE order_status = 'delivered'
            ) o
            WHERE c.first_purchase_at >= TIMESTAMP '2016-01-01'
        ))) AS months
    )
    SELECT g.months, COALESCE(a.customers, 0) AS customers
    FROM grid g
    LEFT JOIN active a ON a.months = g.months
    ORDER BY g.months
""")
IN_THREE_MONTHS = Asked(
    {
        "metrics": [BUYERS], "dimensions": [COHORT, months()], "order_by": BY_MONTH,
        "filters": [IN_2017, between("2018-01-01", "2018-04-01", "purchase_date")],
    }, """
    WITH members AS (
        SELECT customer_unique_id,
               CAST(DATE_TRUNC('month', first_purchase_at) AS DATE) AS cohort
        FROM gold.dim_customers
        WHERE first_purchase_at >= TIMESTAMP '2017-01-01'
          AND first_purchase_at < TIMESTAMP '2018-01-01'
    ),
    purchase_months AS (
        SELECT UNNEST([DATE '2018-01-01', DATE '2018-02-01', DATE '2018-03-01']) AS purchase_month
    ),
    grid AS (
        SELECT c.cohort,
               DATE_DIFF('month', c.cohort, p.purchase_month) AS months
        FROM (SELECT DISTINCT cohort FROM members) c
        CROSS JOIN purchase_months p
    ),
    active AS (
        SELECT m.cohort,
               DATE_DIFF('month', m.cohort, CAST(o.purchased_at AS DATE)) AS months,
               COUNT(DISTINCT m.customer_unique_id) AS customers
        FROM members m
        JOIN gold.fact_orders o
          ON o.customer_unique_id = m.customer_unique_id
         AND o.order_status = 'delivered'
         AND o.purchased_at >= TIMESTAMP '2018-01-01'
         AND o.purchased_at < TIMESTAMP '2018-04-01'
        GROUP BY 1, 2
    )
    SELECT g.cohort, g.months, COALESCE(a.customers, 0) AS customers
    FROM grid g
    LEFT JOIN active a ON a.cohort = g.cohort AND a.months = g.months
    ORDER BY g.cohort, g.months
""")

BY_STATE = Asked(
    {
        "metrics": [
            {"id": "repeat_customer_count", "name": "so_far", "calc": [SO_FAR]},
        ],
        "dimensions": [{"id": "customer_state", "name": "state"}, months("second_purchase_date")],
        "filters": [IN_2017], "order_by": [{"by": "state"}, {"by": "months"}],
    }, """
    WITH last_day AS (
        SELECT MAX(second_purchase_at) AS day FROM gold.dim_customers
    ),
    members AS (
        SELECT DISTINCT o.customer_state AS state, c.customer_unique_id, c.first_purchase_at,
               DATE_DIFF('month', c.first_purchase_at, c.second_purchase_at) AS months
        FROM gold.dim_customers c JOIN gold.fact_orders o USING (customer_unique_id)
        WHERE o.order_status = 'delivered'
          AND c.first_purchase_at >= TIMESTAMP '2017-01-01' AND c.first_purchase_at < TIMESTAMP '2018-01-01'
    ),
    grid AS (
        SELECT state, UNNEST(GENERATE_SERIES(0, DATE_DIFF('month', MIN(first_purchase_at), ANY_VALUE(day)))) AS months
        FROM members CROSS JOIN last_day GROUP BY state HAVING COUNT(months) > 0
    )
    SELECT g.state, g.months, COUNT(m.customer_unique_id)
    FROM grid g LEFT JOIN members m ON m.state = g.state AND m.months <= g.months
    GROUP BY 1, 2 ORDER BY 1, 2
""")


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def run(raw: Item, con: duckdb.DuckDBPyConnection) -> list[tuple[Any, ...]]:
    ir = IR.model_validate(raw)
    problems = validate(ir, ONTOLOGY)
    assert not problems.missing and not problems.rejected
    return con.execute(compile_ir(ir, ONTOLOGY).sql()).fetchall()


@pytest.mark.parametrize("asked", [BY_MONTHS_SINCE, RUNNING, IN_ONE_GROUP, IN_THREE_MONTHS, BY_STATE])
def test_months_without_a_purchase_match_the_written_sql(asked: Asked, con: duckdb.DuckDBPyConnection) -> None:
    rows = [row for row in run(asked.ir, con) if row[1] is not None]
    expected = con.execute(asked.sql).fetchall()
    assert len(rows) == len(expected)
    for row, wanted in zip(rows, expected, strict=True):
        assert row == pytest.approx(wanted)


def test_spread_months_are_zero_until_the_data_ends(con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [BUYERS], "dimensions": [COHORT, months()], "filters": [between("2018-04-01", "2018-09-01")]}
    long = {(cohort, month): value for cohort, month, value in run(raw, con)}
    assert {month: max(m for c, m in long if c == cohort) for cohort, _ in long for month in [cohort.month]} == {
        4: 4, 5: 3, 6: 2, 7: 1, 8: 0}
    small = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "AC"}
    wide = raw | {"filters": [IN_2017, small], "spread": {"dimension": "months"}, "order_by": [{"by": "cohort"}]}
    ir = IR.model_validate(wide)
    compiled = compile_ir(ir, ONTOLOGY)
    rows = compiled.shown(con.execute(compiled.sql()).fetchall())[1]
    assert 0 in rows[0] and None not in rows[0]
    assert [sum(value is None for value in row) for row in rows] == list(range(12))


class Kept(NamedTuple):
    op: str
    value: int | list[int] | None
    months: set[int]


@pytest.mark.parametrize("case", [
    Kept("between", [1, 3], {1, 2, 3}),
    Kept("in", [1, 2, 5], {1, 2, 5}),
    Kept("not_in", [0, 2], {1, *range(3, 20)}),
    Kept("=", 2, {2}),
    Kept("!=", 0, set(range(1, 20))),
    Kept("<", 3, {0, 1, 2}),
    Kept("is_not_null", None, set(range(20))),
])
def test_months_left_out_by_a_condition_stay_out(case: Kept, con: duckdb.DuckDBPyConnection) -> None:
    asked = {} if case.value is None else {"value": case.value}
    later = {"kind": "dimension", "dimension": {"elapsed": months()["elapsed"]}, "op": case.op} | asked
    small = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "RJ"}
    raw = {"metrics": [BUYERS], "dimensions": [COHORT, months()], "filters": [IN_2017, small, later]}
    assert {month for _, month, _ in run(raw, con) if month is not None} == case.months


class Reached(NamedTuple):
    condition: Item
    months: list[int]


def since_first(unit: str, op: str, value: int | list[int], *, is_backwards: bool = False) -> Item:
    start, end = ("purchase_date", "first_purchase_date") if is_backwards else ("first_purchase_date", "purchase_date")
    return {"kind": "dimension", "dimension": {"elapsed": {"start": start, "end": end, "unit": unit}}, "op": op, "value": value}


@pytest.mark.parametrize("case", [
    Reached(since_first("full_month", "<", 6), [*range(7)]),
    Reached(since_first("day", "<=", 90), [*range(5)]),
    Reached(since_first("week", "<=", 3), [0, 1]),
    Reached({"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "month"},
             "op": "in", "value": ["2018-01-01", "2018-03-01"]}, [12, 14]),
    Reached({"kind": "dimension", "dimension": {"id": "purchase_date", "grain": "year"},
             "op": "=", "value": "2018-01-01"}, [*range(12, 20)]),
    Reached(since_first("day", ">=", -90, is_backwards=True), [*range(5)]),
    Reached(since_first("hour", ">=", -72, is_backwards=True), [0]),
    Reached(since_first("month", ">=", -3, is_backwards=True), [*range(4)]),
    Reached(since_first("week", ">=", -3, is_backwards=True), [0, 1]),
])
def test_only_months_the_condition_can_reach_are_filled(case: Reached, con: duckdb.DuckDBPyConnection) -> None:
    january = between("2017-01-01", "2017-02-01")
    raw = {"metrics": [BUYERS], "dimensions": [COHORT, months()], "filters": [january, case.condition]}
    assert sorted(row[1] for row in run(raw, con)) == case.months


class Narrowed(NamedTuple):
    dimension: str
    value: str
    since: str
    sql: str


@pytest.mark.parametrize("case", [
    Narrowed("customer_state", "AP", "first_purchase_date", """
        SELECT MIN(c.first_purchase_at) FROM gold.dim_customers c
        JOIN gold.fact_orders o ON o.customer_unique_id = c.customer_unique_id AND o.order_status = 'delivered'
        WHERE o.customer_state = 'AP'"""),
    Narrowed("seller_state", "PA", "seller_first_sale_date", """
        SELECT MIN(first_sale_at) FROM gold.dim_sellers WHERE seller_state = 'PA'"""),
])
def test_months_end_where_the_chosen_customers_or_sellers_can_reach(
    case: Narrowed, con: duckdb.DuckDBPyConnection
) -> None:
    since = {"elapsed": {"start": case.since, "end": "purchase_date", "unit": "month"}, "name": "months"}
    chosen = {"kind": "dimension", "dimension": {"id": case.dimension}, "op": "=", "value": case.value}
    rows = run({"metrics": [{"id": "order_count"}], "dimensions": [since], "filters": [chosen]}, con)
    [(last,)] = con.execute(f"""
        SELECT DATE_DIFF('month', ({case.sql}), MAX(purchased_at))
        FROM gold.fact_orders WHERE order_status = 'delivered'""").fetchall()
    assert sorted(row[0] for row in rows if row[0] is not None) == [*range(last + 1)]


def test_a_condition_on_products_does_not_shorten_the_months(con: duckdb.DuckDBPyConnection) -> None:
    bought = {"kind": "dimension", "dimension": {"id": "product_category"}, "op": "=", "value": "cds_dvds_musicals"}
    rows = run({"metrics": [BUYERS], "dimensions": [months()], "filters": [bought]}, con)
    assert sorted(row[0] for row in rows if row[0] is not None) == [*range(24)]


def test_quarter_reaches_the_months_of_its_later_customers(con: duckdb.DuckDBPyConnection) -> None:
    quarter = {"id": "first_purchase_date", "grain": "quarter", "name": "cohort"}
    small = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "RO"}
    raw = {
        "metrics": [BUYERS], "dimensions": [quarter, months()], "order_by": BY_MONTH,
        "filters": [IN_2017, small, between("2018-01-01", "2018-04-01", "purchase_date")],
    }
    first = [(month, value) for cohort, month, value in run(raw, con) if cohort.month == 1]
    assert first == [(10, 0), (11, 0), (12, 0), (13, 0), (14, 1)]


def test_months_outside_the_condition_are_not_filled(con: duckdb.DuckDBPyConnection) -> None:
    raw = {
        "metrics": [BUYERS], "dimensions": [COHORT, months()],
        "filters": [between("2017-01-01", "2017-02-01"), since_first("hour", "between", [0, 72])],
    }
    assert [row[1:] for row in run(raw, con)] == [(0, 717)]


@pytest.mark.parametrize("elapsed", [
    {"start": "purchase_date", "end": "delivered_date", "unit": "day"},
    {"start": "purchase_date", "end": "delivered_date", "unit": "hour"},
    {"start": "purchase_date", "end": "purchase_date", "unit": "day", "neighbor": "previous"},
])
def test_condition_on_another_span_keeps_every_month(elapsed: Item, con: duckdb.DuckDBPyConnection) -> None:
    other = {"kind": "dimension", "dimension": {"elapsed": elapsed}, "op": ">", "value": 30}
    january = between("2017-01-01", "2017-02-01")
    raw = {"metrics": [BUYERS], "dimensions": [COHORT, months()], "filters": [january, other]}
    rows = run(raw, con)
    assert sorted(row[1] for row in rows) == [*range(20)]
    assert 0 in {row[2] for row in rows}


@pytest.mark.parametrize("bins", [[], [3, 6]])
def test_months_of_an_earlier_answer_are_not_filled(bins: list[int], con: duckdb.DuckDBPyConnection) -> None:
    before = {
        "metrics": [BUYERS], "dimensions": [months() | ({"bins": bins} if bins else {})],
        "filters": [IN_2017, since_first("month", "<=", 7)],
    }
    asked = {"metrics": [BUYERS], "dimensions": [COHORT, months()], "filters": [
        between("2017-01-01", "2017-02-01"), {"kind": "from_result", "turn": 1, "column": "months"}]}
    ir, problems = resolve(IR.model_validate(asked), [IR.model_validate(before)], ONTOLOGY)
    assert not problems
    rows = con.execute(compile_ir(ir, ONTOLOGY).sql()).fetchall()
    assert rows and all(value > 0 for *_, value in rows)


@pytest.mark.parametrize("other", [
    {"id": "purchase_date", "grain": "month"}, {"id": "customer_city"}, {"id": "seller_state"},
    {"id": "product_category"},
])
def test_other_groups_leave_months_without_rows_blank(other: Item, con: duckdb.DuckDBPyConnection) -> None:
    raw = {"metrics": [BUYERS], "dimensions": [other, months()], "filters": [IN_2017]}
    rows = run(raw, con)
    assert all(row[-1] > 0 for row in rows)
    compiled = compile_ir(IR.model_validate(raw | {"spread": {"dimension": "months"}}), ONTOLOGY)
    names, shown = compiled.shown(con.execute(compiled.sql()).fetchall())
    cells = [cell for row in shown for name, cell in zip(names, row, strict=True) if name.isdigit()]
    assert None in cells and 0 not in cells


def test_other_order_statuses_reach_their_own_customers(con: duckdb.DuckDBPyConnection) -> None:
    orders = {"id": "order_count", "orders": "all", "name": "orders"}
    raw = {"metrics": [orders], "dimensions": [{"id": "customer_state", "name": "state"}, months()], "filters": [IN_2017]}
    of_state = [row[1] for row in run(raw, con) if row[0] == "RR"]
    assert [*range(max(of_state) + 1)] == [month for month in sorted(of_state) if month >= 0]


def test_time_an_order_took_is_not_filled(con: duckdb.DuckDBPyConnection) -> None:
    took = {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "month"}, "name": "months"}
    rows = run({"metrics": [{"id": "order_count"}], "dimensions": [took]}, con)
    assert all(value > 0 for _, value in rows)
