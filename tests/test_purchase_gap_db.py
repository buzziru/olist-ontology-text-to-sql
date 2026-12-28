"""같은 고객의 이웃한 두 구매 사이의 기간을 창 함수로 따로 구한 값과 견준다."""

from collections.abc import Iterator
from typing import Any, NamedTuple

import duckdb
import pytest
from pydantic import ValidationError
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compare import same_result
from text_to_sql.compiler import compile_ir
from text_to_sql.conditions import conditions_of
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.notes import SAME_DAY_NOTE
from text_to_sql.validate import Problems, validate

GAPS = """
WITH days AS (
    SELECT customer_unique_id AS c, CAST(purchased_at AS DATE) AS d
    FROM gold.fact_orders WHERE order_status = 'delivered' GROUP BY ALL),
p AS (
    SELECT c, d, ROW_NUMBER() OVER w AS n, LEAD(d) OVER w - d AS next, d - LAG(d) OVER w AS previous
    FROM days WINDOW w AS (PARTITION BY c ORDER BY d)),
o AS (
    SELECT f.order_id, f.customer_state, p.* FROM gold.fact_orders f
    JOIN p ON p.c = f.customer_unique_id AND p.d = CAST(f.purchased_at AS DATE) WHERE f.order_status = 'delivered')
"""
NUMBER = "purchase_number"
IN_2018 = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-04-01"}


def gap(neighbor: str | None, unit: str = "day", start: str = "purchase_date") -> dict[str, Any]:
    return {"elapsed": {"start": start, "end": "purchase_date", "unit": unit, "neighbor": neighbor}}


def mean(neighbor: str, aggregate: str = "avg", unit: str = "day") -> dict[str, Any]:
    return {"aggregate": aggregate, "of": gap(neighbor, unit), "per": "order", "name": "gap"}


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


class Case(NamedTuple):
    name: str
    ir: dict[str, Any]
    sql: str


CASES = [
    Case("next_by_number", {"metrics": [mean("next")], "dimensions": [NUMBER]},
         "SELECT n, AVG(next) FROM p GROUP BY 1"),
    Case("previous_by_number", {"metrics": [mean("previous")], "dimensions": [NUMBER]},
         "SELECT n, AVG(previous) FROM p GROUP BY 1"),
    Case("overall", {"metrics": [mean("next")]}, "SELECT AVG(next) FROM p"),
    Case("median", {"metrics": [mean("previous", "median")]}, "SELECT MEDIAN(previous) FROM p"),
    Case("weeks", {"metrics": [mean("next", unit="week")]}, "SELECT AVG(next // 7) FROM p"),
    Case("neighbor_outside_the_period", {"metrics": [mean("next")], "filters": [IN_2018]},
         "SELECT AVG(next) FROM p WHERE d >= '2018-01-01' AND d < '2018-04-01'"),
    Case("by_state", {"metrics": [mean("next")], "dimensions": ["customer_state"]},
         "SELECT customer_state, AVG(next) FROM (SELECT DISTINCT c, n, customer_state, next FROM o) GROUP BY 1"),
    Case("as_groups", {"metrics": [{"id": "order_count"}],
                       "dimensions": [{**gap("previous"), "name": "gap", "bins": [30], "labels": ["a", "b"]}]},
         "SELECT IF(previous < 30, 'a', 'b'), COUNT(*) FROM o WHERE previous IS NOT NULL GROUP BY 1"),
    Case("as_filter", {"metrics": [{"id": "order_count"}],
                       "filters": [{"kind": "dimension", "dimension": gap("next"), "op": "<=", "value": 30}]},
         "SELECT COUNT(*) FROM o WHERE next <= 30"),
    Case("averaged_per_customer_first",
         {"metrics": [{"aggregate": "avg", "per": "customer", "name": "gap", "of": {
             "metric": {"aggregate": "avg", "per": "order", "of": gap("next")}}}]},
         "SELECT AVG(own) FROM (SELECT c, AVG(next) AS own FROM p GROUP BY 1)"),
    Case("inside_a_customer_filter",
         {"metrics": [{"id": "customer_count"}],
          "filters": [{"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 1,
                       "filters": [{"kind": "dimension", "dimension": gap("next"), "op": "<=", "value": 30}]}]},
         "SELECT COUNT(DISTINCT c) FROM p WHERE next <= 30"),
]


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_gap_matches_window_function(case: Case, con: duckdb.DuckDBPyConnection) -> None:
    ir = IR.model_validate({"dimensions": [], **case.ir})
    assert validate(ir, ONTOLOGY) == Problems(missing=[], rejected=[])
    compiled = compile_ir(ir, ONTOLOGY)
    expected = con.execute(GAPS + case.sql).fetchall()
    assert expected
    assert same_result(expected, con.sql(compiled.sql()).fetchall(), compiled.dimensions)
    assert SAME_DAY_NOTE in compiled.notes


def test_first_gap_matches_the_metric(con: duckdb.DuckDBPyConnection) -> None:
    first = {"kind": "dimension", "dimension": {"id": NUMBER}, "op": "=", "value": 1}
    metrics = [mean("next", "median"), {"id": "median_days_to_second_purchase"}]
    ir = IR.model_validate({"metrics": metrics, "dimensions": [], "filters": [first]})
    [(gap_median, metric)] = con.sql(compile_ir(ir, ONTOLOGY).sql()).fetchall()
    assert gap_median == metric


def test_same_day_orders_are_one_purchase(con: duckdb.DuckDBPyConnection) -> None:
    per_order, per_purchase = (con.sql(GAPS + f"SELECT AVG(next) FROM {table}").fetchall() for table in ("o", "p"))
    assert not same_result(per_purchase, per_order, 0)


def test_condition_says_which_purchases() -> None:
    within = {"kind": "dimension", "dimension": gap("next"), "op": "<=", "value": 30}
    ir = IR.model_validate({"metrics": [{"id": "order_count"}], "dimensions": [], "filters": [within]})
    assert any("이 구매부터 다음 구매까지" in text for text in conditions_of(ir, ONTOLOGY))


class Refused(NamedTuple):
    metric: dict[str, Any]
    reason: str


MALFORMED = [
    Refused({**mean("next"), "of": gap("next", start="delivered_date")}, "같은 차원"),
    Refused(mean("next", unit="hour"), "hour를 쓰지 않는다"),
    Refused({**mean("next"), "of": gap(None)}, "늘 0"),
]


@pytest.mark.parametrize("case", MALFORMED, ids=["different_ends", "hours", "always_zero"])
def test_schema_refuses(case: Refused) -> None:
    with pytest.raises(ValidationError, match=case.reason):
        IR.model_validate({"metrics": [case.metric], "dimensions": []})


DELIVERED = {"start": "delivered_date", "end": "delivered_date", "unit": "day", "neighbor": "next"}
REFUSED = [
    Refused({**mean("next"), "per": "customer"}, "EntityMetric"),
    Refused({**mean("next"), "of": {"elapsed": DELIVERED}}, "purchase_date"),
]


@pytest.mark.parametrize("case", REFUSED, ids=["per_customer", "other_date"])
def test_validation_refuses(case: Refused) -> None:
    ir = IR.model_validate({"metrics": [case.metric], "dimensions": []})
    assert any(case.reason in problem for problem in validate(ir, ONTOLOGY).rejected)
