"""컴파일한 질의를 BigQuery의 SQL로 적기. 실행한 결과는 `scripts/compare_bigquery.py`가 DuckDB와 견준다."""

from collections.abc import Iterator
from typing import Any, NamedTuple

import pytest
import sqlglot
from compare_bigquery import counts_beside, is_answered
from compiled_snapshot import irs
from eval_rows import gold_ir
from rule_sql import LOADED
from sqlglot import exp
from sqlglot.errors import UnsupportedError
from sqlglot.optimizer.scope import traverse_scope

from text_to_sql.bigquery_sql import bigquery_sql
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.ir import IR


@pytest.fixture(scope="module")
def compiled() -> dict[str, Compiled]:
    return {
        name: compile_ir(gold_ir(raw, before, LOADED), LOADED)
        for name, raw, before in irs() if is_answered((name, raw, before), LOADED)
    }


def test_every_answer_is_written_for_bigquery(compiled: dict[str, Compiled]) -> None:
    assert compiled
    for each in compiled.values():
        for written in (each.sql("bigquery"), *map(bigquery_sql, counts_beside(each))):
            sqlglot.parse(written, dialect="bigquery")


def cut_divisions(written: str) -> list[str]:
    """NUMERIC으로 나눠 소수 9자리에서 잘릴 수 있는 나눗셈."""
    exact = (exp.DataType.Type.DOUBLE, exp.DataType.Type.BIGDECIMAL)
    found = [node for query in sqlglot.parse(written, dialect="bigquery") if query for node in query.find_all(exp.Div)]
    return [node.sql() for node in found if not (isinstance(node.this, exp.Cast) and node.this.to.this in exact)]


def test_no_division_is_cut(compiled: dict[str, Compiled]) -> None:
    assert not {name: cut for name, each in compiled.items() if (cut := cut_divisions(each.sql("bigquery")))}
    assert cut_divisions("SELECT CAST(a / b AS FLOAT64) / c FROM t") == ["a / b"]


def rerun_for_each_row(query: exp.Expr) -> Iterator[str]:
    """바깥 행마다 값을 다시 구하는 하위 질의.

    이어진 행이 있는지만 보는 `EXISTS`는 조인의 조건에 바깥 컬럼이 있을 때만 낸다. 앞뒤 구매 하나를 찾는
    식(`neighbor_purchase`)은 뺀다.
    """
    for scope in traverse_scope(query):
        outside = [column for column in scope.external_columns if column.table and column.table not in scope.sources]
        if isinstance(scope.expression.parent, exp.Exists):
            outside = [column for column in outside if isinstance(column.find_ancestor(exp.Join, exp.Select), exp.Join)]
        if outside and "neighbor_purchase" not in scope.sources:
            yield scope.expression.sql()


def test_no_value_is_aggregated_again_for_each_row(compiled: dict[str, Compiled]) -> None:
    assert not [name for name, each in compiled.items() if any(rerun_for_each_row(each.query))]


class Condition(NamedTuple):
    sql: str
    is_found: bool


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(Condition("(SELECT SUM(b) FROM u WHERE u.a = t.a) > 1", True), id="value"),
        pytest.param(
            Condition("EXISTS (SELECT 1 FROM u LEFT JOIN v ON v.a = t.a WHERE u.a = t.a)", True), id="join_in_exists"),
        pytest.param(
            Condition("EXISTS (SELECT 1 FROM u LEFT JOIN v ON v.a = u.a WHERE u.a = t.a)", False), id="exists"),
    ],
)
def test_a_value_aggregated_for_each_row_is_found(case: Condition) -> None:
    assert any(rerun_for_each_row(sqlglot.parse_one(f"SELECT a FROM t WHERE {case.sql}"))) == case.is_found


def test_a_key_copied_into_the_outer_table_is_read_inside() -> None:
    often: dict[str, Any] = {
        "kind": "metric", "metric": "order_count", "per": ["customer", "product"], "op": ">=", "value": 3}
    ir = {"metrics": [{"id": "payment_amount"}], "dimensions": [{"id": "payment_type"}], "filters": [often]}
    assert not any(rerun_for_each_row(compile_ir(IR.model_validate(ir), LOADED).query))


class Written(NamedTuple):
    duckdb: str
    bigquery: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            Written("SELECT a / b, a / 3 FROM t", "SELECT CAST(a AS FLOAT64) / NULLIF(b, 0), CAST(a AS FLOAT64) / 3 FROM t"),
            id="numeric_division"),
        pytest.param(
            Written(
                "SELECT (a / b) / (c / d) FROM t",
                "SELECT CAST((CAST(a AS FLOAT64) / NULLIF(b, 0)) AS FLOAT64) "
                "/ NULLIF((CAST(c AS FLOAT64) / NULLIF(d, 0)), 0) FROM t"),
            id="ratio_of_ratios"),
        pytest.param(
            Written("SELECT AVG(a) FROM t", "SELECT CAST(CAST(SUM(a) AS BIGNUMERIC) / NULLIF(COUNT(a), 0) AS FLOAT64) FROM t"),
            id="average"),
        pytest.param(
            Written(
                "SELECT AVG(a) OVER (PARTITION BY b) FROM t",
                "SELECT CAST(CAST(SUM(a) OVER (PARTITION BY b) AS BIGNUMERIC) "
                "/ NULLIF(COUNT(a) OVER (PARTITION BY b), 0) AS FLOAT64) FROM t"),
            id="average_in_window"),
        pytest.param(
            Written("SELECT COUNT(DISTINCT (a, b)) FROM t", "SELECT COUNT(DISTINCT TO_JSON_STRING((a, b))) FROM t"),
            id="distinct_pairs"),
        pytest.param(
            Written(
                "SELECT 1 FROM t JOIN u ON t.a IS NOT DISTINCT FROM u.a",
                "SELECT 1 FROM t JOIN u ON TO_JSON_STRING(t.a) = TO_JSON_STRING(u.a)"),
            id="blank_matches_blank"),
        pytest.param(
            Written(
                "SELECT DATE_DIFF('WEEK', a, b) FROM t", "SELECT DATE_DIFF(b, a, ISOWEEK) FROM t"),
            id="week_starts_on_monday"),
        pytest.param(
            Written(
                "SELECT ROW_NUMBER() OVER (ORDER BY a NULLS LAST) FROM t",
                "SELECT ROW_NUMBER() OVER (ORDER BY (a) IS NULL, a) FROM t"),
            id="blank_last_in_window"),
        pytest.param(
            Written(
                "SELECT SUM(a) OVER (ORDER BY d RANGE BETWEEN INTERVAL 2 QUARTER PRECEDING AND CURRENT ROW) FROM t",
                "SELECT SUM(a) OVER (ORDER BY (EXTRACT(YEAR FROM d) * 12) + EXTRACT(MONTH FROM d) "
                "RANGE BETWEEN 6 PRECEDING AND CURRENT ROW) FROM t"),
            id="quarters_before"),
        pytest.param(
            Written(
                "SELECT SUM(a) OVER (ORDER BY d RANGE BETWEEN INTERVAL 2 WEEK PRECEDING AND CURRENT ROW) FROM t",
                "SELECT SUM(a) OVER (ORDER BY UNIX_DATE(d) RANGE BETWEEN 14 PRECEDING AND CURRENT ROW) FROM t"),
            id="weeks_before"),
        pytest.param(
            Written(
                'SELECT "매출" AS "Sales" FROM (SELECT 1 AS "매출", 2 AS sales)',
                "SELECT `__name1` AS `__name0` FROM (SELECT 1 AS `__name1`, 2 AS sales)"),
            id="names"),
        pytest.param(
            Written('SELECT SUM(price) AS "Price" FROM t', "SELECT SUM(price) AS `__name0` FROM t"),
            id="name_like_a_column"),
    ],
)
def test_expressions_that_mean_something_else(case: Written) -> None:
    written = bigquery_sql(sqlglot.parse_one(case.duckdb, dialect="duckdb"))
    assert " ".join(written.split()).replace("( ", "(").replace(" )", ")") == case.bigquery


@pytest.mark.parametrize(("collect", "share"), [("MEDIAN(a)", "0.5"), ("QUANTILE_CONT(a, 0.9)", "0.9")])
def test_percentiles_are_collected_into_a_function(collect: str, share: str) -> None:
    function, query = bigquery_sql(sqlglot.parse_one(f"SELECT {collect} FROM t", dialect="duckdb")).split(";\n")
    assert function.startswith("CREATE TEMP FUNCTION PERCENTILE_OF(")
    assert " ".join(query.split()) == f"SELECT PERCENTILE_OF(ARRAY_AGG(a IGNORE NULLS), {share}) FROM t"


def test_an_expression_bigquery_lacks_is_refused() -> None:
    with pytest.raises(UnsupportedError):
        bigquery_sql(sqlglot.parse_one("SELECT FIRST(a ORDER BY b NULLS LAST) FROM t", dialect="duckdb"))


def test_writing_leaves_the_query_as_it_was() -> None:
    query = sqlglot.parse_one("SELECT MEDIAN(a) / 2 FROM t", dialect="duckdb")
    before = query.sql()
    bigquery_sql(query)
    assert query.sql() == before
