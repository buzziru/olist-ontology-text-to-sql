"""DuckDB의 테이블을 BigQuery가 받는 자료형으로 옮기기."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from text_to_sql.config import DB_PATH
from text_to_sql.upload import LAYERS, tables


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    for layer in (*LAYERS, "other"):
        con.execute(f"CREATE SCHEMA {layer}")
    return con


def test_values_survive_the_file_that_is_loaded(con: duckdb.DuckDBPyConnection, tmp_path: Path) -> None:
    con.execute("""CREATE TABLE gold.kinds AS SELECT 'a' AS "이름", TRUE AS b, DATE '2017-01-02' AS c,
        TIMESTAMP '2017-01-02 03:04:05' AS d, 0.1::DOUBLE AS e, 12.34::DECIMAL(10, 2) AS f, 5::TINYINT AS g,
        6::INTEGER AS h, 7::BIGINT AS i, NULL::DECIMAL(10, 2) AS j""")
    [table] = tables(con)
    file = tmp_path / "kinds.parquet"
    con.execute(f"COPY ({table.select()}) TO '{file}' (FORMAT parquet)")
    assert con.execute(f"SELECT * FROM '{file}'").fetchall() == [
        ("a", True, date(2017, 1, 2), datetime(2017, 1, 2, 3, 4, 5), 0.1, Decimal("12.34"), 5, 6, 7, None)]
    assert [(field.name, field.field_type) for field in table.schema()] == [
        ("이름", "STRING"), ("b", "BOOL"), ("c", "DATE"), ("d", "DATETIME"), ("e", "FLOAT64"), ("f", "NUMERIC"),
        ("g", "INT64"), ("h", "INT64"), ("i", "INT64"), ("j", "NUMERIC")]


def test_views_are_loaded_and_other_schemas_are_not(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE TABLE bronze.a AS SELECT 1 AS x")
    con.execute("CREATE VIEW silver.b AS SELECT * FROM bronze.a")
    con.execute("CREATE TABLE other.c AS SELECT 1 AS x")
    assert [(table.layer, table.name) for table in tables(con)] == [("bronze", "a"), ("silver", "b")]


def test_a_kind_without_a_match_is_refused(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("CREATE TABLE gold.a AS SELECT [1, 2] AS x")
    with pytest.raises(KeyError):
        tables(con)[0].schema()


def test_every_table_of_the_database_has_a_match() -> None:
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        found = tables(con)
    assert {table.layer for table in found} == set(LAYERS)
    assert all(table.schema() for table in found)
