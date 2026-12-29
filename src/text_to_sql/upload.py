"""DuckDB의 bronze, silver, gold를 BigQuery에 올린다. 있던 테이블은 바꿔 싣는다.

    scripts/with_bigquery_key.sh uv run python -m text_to_sql.upload
"""

import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

import duckdb
from google.cloud import bigquery
from google.oauth2 import service_account

from text_to_sql.config import DB_PATH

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


def _load(client: bigquery.Client, table: Table, file: Path) -> int:
    config = bigquery.LoadJobConfig(
        schema=table.schema(), source_format="PARQUET", write_disposition="WRITE_TRUNCATE")
    with file.open("rb") as opened:
        job = client.load_table_from_file(opened, f"{table.layer}.{table.name}", job_config=config)
    job.result()
    return job.output_rows or 0


if __name__ == "__main__":
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        for name, count in upload(connection, client_from_environment()).items():
            print(f"{name}: {count:,}행")
