"""DuckDB의 bronze, silver, gold를 BigQuery에 올린다. 버전 표시를 비우고 테이블을 바꿔 실은 뒤 다시 적는다.

    scripts/with_bigquery_key.sh uv run python -m text_to_sql.upload [--version-only]

`--version-only`면 테이블은 두고 버전 표시만 적는다.
"""

import argparse
import json
import os
import re
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

import duckdb
from google.cloud import bigquery
from google.oauth2 import service_account

from text_to_sql.config import DB_PATH
from text_to_sql.version import BUILT, MARKER, sql_version

LOCATION = "us-central1"
LAYERS = ("bronze", "silver", "gold")
_TYPES = {
    "VARCHAR": ("VARCHAR", "STRING"), "BOOLEAN": ("BOOLEAN", "BOOL"), "DATE": ("DATE", "DATE"),
    "TIMESTAMP": ("TIMESTAMP", "DATETIME"), "DOUBLE": ("DOUBLE", "FLOAT64"), "DECIMAL": ("DECIMAL(38, 9)", "NUMERIC"),
    "TINYINT": ("BIGINT", "INT64"), "INTEGER": ("BIGINT", "INT64"), "BIGINT": ("BIGINT", "INT64"),
}


class Table(NamedTuple):
    """`columns`는 컬럼 이름과 DuckDB의 자료형이다."""

    layer: str
    name: str
    columns: list[tuple[str, str]]

    def select(self) -> str:
        """BigQuery가 받는 자료형으로 바꿔 읽는 SQL."""
        columns = ", ".join(f'"{name}"::{_types(kind)[0]} AS "{name}"' for name, kind in self.columns)
        return f'SELECT {columns} FROM {self.layer}."{self.name}"'

    def schema(self) -> list[bigquery.SchemaField]:
        return [bigquery.SchemaField(name, _types(kind)[1]) for name, kind in self.columns]


def _types(kind: str) -> tuple[str, str]:
    return _TYPES[re.sub(r"\(.*", "", kind)]


def client_from_environment() -> bigquery.Client:
    """`BIGQUERY_KEY` 환경 변수의 서비스 계정 키로 연 연결."""
    key = json.loads(os.environ["BIGQUERY_KEY"])
    credentials = service_account.Credentials.from_service_account_info(key)
    return bigquery.Client(project=key["project_id"], credentials=credentials, location=LOCATION)


def tables(con: duckdb.DuckDBPyConnection) -> list[Table]:
    """세 층의 테이블과 뷰. 뷰는 결과를 테이블로 올린다."""
    rows = con.execute(
        "SELECT schema_name, table_name, column_name, data_type FROM duckdb_columns() "
        "WHERE schema_name IN ? ORDER BY schema_name, table_name, column_index", [LAYERS]).fetchall()
    return [
        Table(layer, name, [(column, kind) for *_, column, kind in columns])
        for (layer, name), columns in groupby(rows, key=lambda row: row[:2])
    ]


def upload(con: duckdb.DuckDBPyConnection, client: bigquery.Client) -> dict[str, int]:
    """테이블마다 올린 행 수."""
    for layer in LAYERS:
        client.create_dataset(layer, exists_ok=True)
    found = tables(con)
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
        files = [Path(folder) / f"{table.layer}.{table.name}.parquet" for table in found]
        for table, file in zip(found, files, strict=True):
            con.execute(f"COPY ({table.select()}) TO '{file}' (FORMAT parquet)")
        counts = list(pool.map(lambda pair: _load(client, *pair), zip(found, files, strict=True)))
    return {f"{table.layer}.{table.name}": count for table, count in zip(found, counts, strict=True)}


def built_version(con: duckdb.DuckDBPyConnection) -> str:
    """DuckDB의 테이블을 만든 SQL의 버전. 지금 `sql/`과 다르면 `ValueError`를 낸다."""
    [(version,)] = con.execute(f"SELECT version FROM {BUILT}").fetchall()
    if version != sql_version():
        raise ValueError("DuckDB의 테이블이 지금 sql/로 만든 것이 아니다. text_to_sql.build를 먼저 돌린다.")
    return version


@contextmanager
def marked(client: bigquery.Client, version: str) -> Iterator[None]:
    """테이블을 바꾸는 동안 버전 표시를 비운다. 멈추면 비운 채로 남아 어느 서버도 뜨지 않는다."""
    client.delete_table(MARKER, not_found_ok=True)
    yield
    mark_version(client, version)


def mark_version(client: bigquery.Client, version: str) -> None:
    config = bigquery.LoadJobConfig(
        schema=[bigquery.SchemaField("version", "STRING")], write_disposition="WRITE_TRUNCATE")
    client.load_table_from_json([{"version": version}], MARKER, job_config=config).result()


def _load(client: bigquery.Client, table: Table, file: Path) -> int:
    config = bigquery.LoadJobConfig(
        schema=table.schema(), source_format="PARQUET", write_disposition="WRITE_TRUNCATE")
    with file.open("rb") as opened:
        job = client.load_table_from_file(opened, f"{table.layer}.{table.name}", job_config=config)
    job.result()
    return job.output_rows or 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BigQuery에 테이블 올리기")
    parser.add_argument("--version-only", action="store_true")
    only_version = parser.parse_args().version_only
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        built = built_version(connection)
        remote = client_from_environment()
        with marked(remote, built):
            for name, count in ({} if only_version else upload(connection, remote)).items():
                print(f"{name}: {count:,}행")
    print(f"{MARKER}: {built}")
