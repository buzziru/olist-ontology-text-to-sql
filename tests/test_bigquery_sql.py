"""컴파일한 질의를 BigQuery의 SQL로 적기. 실행한 결과는 `scripts/compare_bigquery.py`가 DuckDB와 견준다."""

from collections.abc import Iterator
from typing import NamedTuple

import pytest
import sqlglot
from compare_bigquery import is_answered
from compiled_snapshot import irs
from eval_rows import gold_ir
from rule_sql import LOADED
from sqlglot import exp
from sqlglot.errors import UnsupportedError
from sqlglot.optimizer.scope import traverse_scope

from text_to_sql.bigquery_sql import bigquery_sql
from text_to_sql.compiler import Compiled, compile_ir


@pytest.fixture(scope="module")
def compiled() -> dict[str, Compiled]:
    return {
        name: compile_ir(gold_ir(raw, before, LOADED), LOADED)
        for name, raw, before in irs() if is_answered((name, raw, before), LOADED)
    }


def test_every_answer_is_written_for_bigquery(compiled: dict[str, Compiled]) -> None:
    assert compiled
    for each in compiled.values():
        sqlglot.parse(each.sql("bigquery"), dialect="bigquery")


def rerun_for_each_row(query: exp.Expr) -> Iterator[str]:
    """바깥 행마다 값을 다시 구하는 하위 질의.

    이어진 행이 있는지만 보는 `EXISTS`와, 앞뒤 구매 하나를 찾는 식(`neighbor_purchase`)은 뺀다.
    """
    for scope in traverse_scope(query):
        outside = [column for column in scope.external_columns if column.table and column.table not in scope.sources]
        is_lookup = isinstance(scope.expression.parent, exp.Exists) or "neighbor_purchase" in scope.sources
        if outside and not is_lookup:
            yield scope.expression.sql()


def test_no_value_is_aggregated_again_for_each_row(compiled: dict[str, Compiled]) -> None:
    assert not [name for name, each in compiled.items() if any(rerun_for_each_row(each.query))]


def test_a_value_aggregated_for_each_row_is_found() -> None:
    query = sqlglot.parse_one("SELECT a FROM t WHERE (SELECT SUM(b) FROM u WHERE u.a = t.a) > 1")
    assert any(rerun_for_each_row(query))


class Written(NamedTuple):
    duckdb: str
    bigquery: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            Written("SELECT a / b FROM t", "SELECT CAST(a AS FLOAT64) / b FROM t"), id="numeric_division"),
        pytest.param(
            Written("SELECT AVG(a) FROM t", "SELECT (CAST(SUM(a) AS FLOAT64) / NULLIF(COUNT(a), 0)) FROM t"),
            id="average"),
        pytest.param(
            Written(
                "SELECT AVG(a) OVER (PARTITION BY b) FROM t",
                "SELECT (CAST(SUM(a) OVER (PARTITION BY b) AS FLOAT64) "
                "/ NULLIF(COUNT(a) OVER (PARTITION BY b), 0)) FROM t"),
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
                "SELECT `__name0` AS `Sales` FROM (SELECT 1 AS `__name0`, 2 AS __name1)"),
            id="names"),
    ],
)
def test_expressions_that_mean_something_else(case: Written) -> None:
    written = bigquery_sql(sqlglot.parse_one(case.duckdb, dialect="duckdb"))
    assert " ".join(written.split()).replace("( ", "(").replace(" )", ")") == case.bigquery


@pytest.mark.parametrize(("collect", "share"), [("MEDIAN(a)", "0.5"), ("QUANTILE_CONT(a, 0.9)", "0.9")])
def test_percentiles_are_collected_into_a_function(collect: str, share: str) -> None:
    function, query = bigquery_sql(sqlglot.parse_one(f"SELECT {collect} FROM t", dialect="duckdb")).split(";\n")
    assert function.startswith("CREATE TEMP FUNCTION PERCENTILE_OF(")
    assert " ".join(query.split()) == f"SELECT PERCENTILE_OF(ARRAY_AGG(CAST(a AS FLOAT64) IGNORE NULLS), {share}) FROM t"


def test_an_expression_bigquery_lacks_is_refused() -> None:
    with pytest.raises(UnsupportedError):
        bigquery_sql(sqlglot.parse_one("SELECT FIRST(a ORDER BY b NULLS LAST) FROM t", dialect="duckdb"))


def test_writing_leaves_the_query_as_it_was() -> None:
    query = sqlglot.parse_one("SELECT MEDIAN(a) / 2 FROM t", dialect="duckdb")
    before = query.sql()
    bigquery_sql(query)
    assert query.sql() == before
