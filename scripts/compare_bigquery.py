"""정답 IR과 질문 점검의 IR을 DuckDB와 BigQuery에서 돌려 결과가 같은지 본다. 행의 순서도 본다.

    scripts/with_bigquery_key.sh uv run python scripts/compare_bigquery.py [이름에 든 글] [--neighbors]

`--neighbors`면 정답 IR 대신, 거기서 한 가지만 바꾼 이웃을 돌린다. 온톨로지로 검증을 통과하는 IR만 돌린다.
"""

import argparse
import math
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from statistics import median
from typing import NamedTuple

import duckdb
from compiled_snapshot import Named, irs
from eval_rows import gold_ir
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery
from neighbors import neighbors
from sqlglot import exp
from sqlglot.errors import UnsupportedError

from text_to_sql.aggregate import DIALECT
from text_to_sql.bigquery_sql import bigquery_sql
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.service import MAX_SECONDS, table_of
from text_to_sql.upload import client_from_environment
from text_to_sql.validate import Problems, validate

type Row = tuple[object, ...]


class Compared(NamedTuple):
    name: str
    problem: str | None
    billed: int = 0
    seconds: float = 0


def difference(here: Sequence[Row], there: Sequence[Row]) -> str | None:
    """두 결과가 처음 어긋난 곳. 수가 같은 행끼리 자리만 바뀐 것은 어긋난 것으로 보지 않는다.

    실수의 평균은 끝자리가 실행마다 달라, 값이 같은 행의 순서가 그 끝자리로 갈린다.
    """
    if len(here) != len(there):
        return f"행 수 {len(here)} / {len(there)}"
    for n, (left, right) in enumerate(zip(here, there, strict=True)):
        if len(left) != len(right) or not all(map(_same, left, right)):
            moved = sorted(map(_key, here)) == sorted(map(_key, there))
            if moved and all(_same(a, b) for a, b in zip(left, right, strict=True) if isinstance(a, int | float | Decimal)):
                continue
            return f"{n}행{' (순서만 다름)' if moved else ''} {left} / {right}"
    return None


def _same(left: object, right: object) -> bool:
    if isinstance(left, int | float | Decimal) and isinstance(right, int | float | Decimal):
        return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)
    return _plain(left) == _plain(right)


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, date | datetime) else value


def _key(row: Row) -> str:
    return repr([float(f"{value:.9g}") if isinstance(value, int | float | Decimal) else _plain(value) for value in row])


def counts_beside(compiled: Compiled) -> list[exp.Expr]:
    """결과와 함께 알리는, 빠진 대상과 빈 값의 수를 세는 질의."""
    return [item.query for item in (*compiled.left_out, *compiled.without_values)]


def compare(client: bigquery.Client, name: str, compiled: Compiled, here: Sequence[Row], beside: Row) -> Compared:
    started = time.monotonic()
    try:
        job = client.query(compiled.sql("bigquery"), job_config=bigquery.QueryJobConfig(use_query_cache=False))
        there = compiled.shown([row.values() for row in job.result()])[1]
        seconds = time.monotonic() - started
        jobs = [client.query(bigquery_sql(query)) for query in counts_beside(compiled)]
        found = tuple(row.values() for each in jobs for row in each.result())
    except (GoogleAPICallError, UnsupportedError) as error:
        return Compared(name, f"오류 {error}")
    problem = difference(here, there) or (None if found == beside else f"함께 알리는 수 {beside} / {found}")
    return Compared(name, problem, sum(each.total_bytes_billed or 0 for each in (job, *jobs)), seconds)


def neighbors_of(named: Named, con: duckdb.DuckDBPyConnection, ontology: Ontology) -> Iterator[Named]:
    name, raw, before = named
    ir = gold_ir(raw, before, ontology)
    compiled = compile_ir(ir, ontology)
    table = table_of(compiled, con.execute(compiled.sql()).fetchall(), ir, ontology)
    for number, each in enumerate(neighbors(raw, table, ontology)):
        yield f"{name} 이웃 {number} ({each.kind}, {each.changed})", each.ir, before


def is_answered(named: Named, ontology: Ontology) -> bool:
    _, raw, before = named
    try:
        return validate(gold_ir(raw, before, ontology), ontology) == Problems(missing=[], rejected=[])
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wanted", nargs="?", default="")
    parser.add_argument("--neighbors", action="store_true")
    args = parser.parse_args()
    ontology, client = load_ontology(), client_from_environment()
    with duckdb.connect(str(DB_PATH), read_only=True) as con, ThreadPoolExecutor(16) as pool:
        waiting = []
        asked = [item for item in irs() if args.wanted in item[0] and is_answered(item, ontology)]
        if args.neighbors:
            near = [each for item in asked if item[0].startswith("eval/") for each in neighbors_of(item, con, ontology)]
            asked = [item for item in near if is_answered(item, ontology)]
        for name, raw, before in asked:
            compiled = compile_ir(gold_ir(raw, before, ontology), ontology)
            here = compiled.shown(con.execute(compiled.sql()).fetchall())[1]
            beside = tuple(
                row for query in counts_beside(compiled) for row in con.execute(query.sql(dialect=DIALECT)).fetchall())
            waiting.append(pool.submit(compare, client, name, compiled, here, beside))
        found = [item.result() for item in waiting]
    for item in found:
        if item.problem:
            print(f"{item.name}: {item.problem[:400]}")
    seconds = [item.seconds for item in found if item.seconds]
    slow = sorted((item for item in found if item.seconds > MAX_SECONDS / 2), key=lambda item: -item.seconds)
    print("오래 걸린 것:", ", ".join(f"{item.name} {item.seconds:.1f}초" for item in slow) or "없음")
    print(f"{len(found)}개 가운데 다른 것 {sum(item.problem is not None for item in found)}개, "
          f"조회량 {sum(item.billed for item in found) / 1e9:.2f}GB, "
          f"걸린 시간 중앙값 {median(seconds or [0]):.2f}초, 최대 {max(seconds, default=0):.2f}초")


if __name__ == "__main__":
    main()
