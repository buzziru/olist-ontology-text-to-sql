"""DuckDB의 테이블을 BigQuery가 받는 자료형으로 옮기기."""

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import bigquery

from text_to_sql.config import DB_PATH
from text_to_sql.upload import LAYERS, built_version, marked, tables
from text_to_sql.version import BUILT, MARKER, sql_version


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


def test_tables_of_another_sql_are_not_uploaded(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"CREATE TABLE {BUILT} AS SELECT ? AS version", [sql_version()])
    assert built_version(con) == sql_version()
    con.execute(f"UPDATE {BUILT} SET version = '옛 버전'")
    with pytest.raises(ValueError, match="build"):
        built_version(con)


def test_version_is_blank_until_every_table_is_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    client = bigquery.Client("p", AnonymousCredentials())
    done: list[str] = []
    monkeypatch.setattr(client, "delete_table", lambda name, not_found_ok: done.append(f"비움 {name}"))
    monkeypatch.setattr("text_to_sql.upload.mark_version", lambda _, version: done.append(f"적음 {version}"))
    with marked(client, "새 버전"):
        done.append("올림")
    assert done == [f"비움 {MARKER}", "올림", "적음 새 버전"]
    done.clear()
    with pytest.raises(OSError, match="끊김"), marked(client, "새 버전"):
        raise OSError("끊김")
    assert done == [f"비움 {MARKER}"]
