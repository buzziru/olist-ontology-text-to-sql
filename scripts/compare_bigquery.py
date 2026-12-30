"""정답 IR과 질문 점검의 IR을 DuckDB와 BigQuery에서 돌려 결과가 같은지 본다. 행의 순서도 본다.

    scripts/with_bigquery_key.sh uv run python scripts/compare_bigquery.py [이름에 든 글 ...] [--neighbors] [--count] [--all]

`--neighbors`면 정답 IR 대신, 거기서 한 가지만 바꾼 이웃을 돌린다. 온톨로지로 검증을 통과하는 IR만 돌린다.

조회량을 아끼려고, 같다고 확인한 것은 `bigquery_matched.txt`에 적고 BigQuery의 SQL과 DuckDB의 결과가 그대로면 다시
묻지 않는다. `--count`면 묻지 않고 물을 수만 센다. 물을 것이
`MOST_ASKED`개를 넘으면 `--all`이 있을 때만 묻는다. BigQuery에 올린 데이터만 바뀐 것은 알지 못하므로, 그때는
이 파일을 지우고 돌린다.
"""

import argparse
import hashlib
import math
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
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
MATCHED = Path(__file__).with_name("bigquery_matched.txt")
MOST_ASKED = 100


class Asked(NamedTuple):
    """`written`은 BigQuery에 물을 SQL이고 결과의 것이 먼저다. `here`와 `beside`는 DuckDB의 결과와 함께 알리는 수다."""

    name: str
    compiled: Compiled
    written: list[str]
    here: Sequence[Row]
    beside: Row

    def mark(self) -> str:
        """SQL과 DuckDB의 결과가 같으면 같은 글. 실수의 끝자리는 보지 않는다."""
        text = repr([self.written, [_key(row) for row in self.here], self.beside])
        return hashlib.sha256(text.encode()).hexdigest()[:16]


class Compared(NamedTuple):
    name: str
    problem: str | None
    billed: int = 0
    seconds: float = 0


def difference(here: Sequence[Row], there: Sequence[Row]) -> str | None:
    """두 결과가 처음 어긋난 곳. 실수의 끝자리만 다른 행끼리 자리가 바뀐 것은 어긋난 것으로 보지 않는다.

    실수의 평균은 끝자리가 실행마다 달라, 값이 같은 행의 순서가 그 끝자리로 갈린다. 수가 똑같은 행의 순서는 정해져 있어야 한다.
    """
    if len(here) != len(there):
        return f"행 수 {len(here)} / {len(there)}"
    for n, (left, right) in enumerate(zip(here, there, strict=True)):
        if len(left) != len(right) or not all(map(_same, left, right)):
            moved = sorted(map(_key, here)) == sorted(map(_key, there))
            if moved and _same_numbers(left, right):
                tied = [_numbers(row) for row in (*here, *there) if _same_numbers(left, row)]
                if any(numbers != tied[0] for numbers in tied):
                    continue
            return f"{n}행{' (순서만 다름)' if moved else ''} {left} / {right}"
    return None


def _numbers(row: Row) -> list[int | float | Decimal]:
    return [value for value in row if isinstance(value, int | float | Decimal)]


def _same_numbers(left: Row, right: Row) -> bool:
    ours, theirs = _numbers(left), _numbers(right)
    return len(ours) == len(theirs) and all(map(_same, ours, theirs))


def _same(left: object, right: object) -> bool:
    if isinstance(left, float) and isinstance(right, int | float | Decimal) or (
        isinstance(right, float) and isinstance(left, int | Decimal)
    ):
        return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-9)
    return _plain(left) == _plain(right)


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, date | datetime) else value


def _key(row: Row) -> str:
    return repr([_rounded(value) if isinstance(value, int | float | Decimal) else _plain(value) for value in row])


def _rounded(value: int | float | Decimal) -> str:
    """실수는 유효숫자 9자리, 정수와 금액은 그대로 적은 글. 값이 같으면 타입이 달라도 같은 글이다."""
    return f"{value:.9g}" if isinstance(value, float) else f"{Decimal(value).normalize():f}"


def counts_beside(compiled: Compiled) -> list[exp.Expr]:
    """결과와 함께 알리는, 빠진 대상과 빈 값의 수를 세는 질의."""
    return [item.query for item in (*compiled.left_out, *compiled.without_values)]


def compare(client: bigquery.Client, asked: Asked) -> Compared:
    started = time.monotonic()
    config = bigquery.QueryJobConfig(use_query_cache=False)
    try:
        job = client.query(asked.written[0], job_config=config)
        there = asked.compiled.shown([row.values() for row in job.result()])[1]
        seconds = time.monotonic() - started
        jobs = [client.query(sql) for sql in asked.written[1:]]
        found = tuple(row.values() for each in jobs for row in each.result())
    except GoogleAPICallError as error:
        return Compared(asked.name, f"오류 {error}")
    problem = difference(asked.here, there) or (
        None if found == asked.beside else f"함께 알리는 수 {asked.beside} / {found}")
    return Compared(asked.name, problem, sum(each.total_bytes_billed or 0 for each in (job, *jobs)), seconds)


def asked_of(named: Named, con: duckdb.DuckDBPyConnection, ontology: Ontology) -> Asked:
    name, raw, before = named
    compiled = compile_ir(gold_ir(raw, before, ontology), ontology)
    beside = counts_beside(compiled)
    return Asked(
        name, compiled, [compiled.sql("bigquery"), *map(bigquery_sql, beside)],
        compiled.shown(con.execute(compiled.sql()).fetchall())[1],
        tuple(row for query in beside for row in con.execute(query.sql(dialect=DIALECT)).fetchall()),
    )


def all_asked(named: Sequence[Named], con: duckdb.DuckDBPyConnection, ontology: Ontology) -> Iterator[Asked]:
    """BigQuery의 SQL로 옮기지 못한 것은 이름을 알리고 뺀다."""
    for each in named:
        try:
            yield asked_of(each, con, ontology)
        except UnsupportedError as error:
            print(f"{each[0]}: BigQuery의 SQL로 옮기지 못함 {error}")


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
    parser.add_argument("wanted", nargs="*")
    parser.add_argument("--neighbors", action="store_true")
    parser.add_argument("--count", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    ontology = load_ontology()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        named = [item for item in irs() if any(part in item[0] for part in args.wanted or [""]) and is_answered(item, ontology)]
        if args.neighbors:
            near = [each for item in named if item[0].startswith("eval/") for each in neighbors_of(item, con, ontology)]
            named = [item for item in near if is_answered(item, ontology)]
        asked = {item.mark(): item for item in all_asked(named, con, ontology)}
    matched = set(MATCHED.read_text().split()) if MATCHED.exists() else set()
    changed = {mark: item for mark, item in asked.items() if mark not in matched}
    print(f"{len(named)}개 가운데 물을 것 {len(changed)}개(같은 SQL은 한 번만 묻는다)")
    if args.count or not changed:
        return
    if len(changed) > MOST_ASKED and not args.all:
        raise SystemExit(f"{MOST_ASKED}개를 넘어 묻지 않았다. 새로 더한 문항의 이름을 적어 좁힌다. 모두 물으려면 --all을 붙인다.")
    client = client_from_environment()
    with ThreadPoolExecutor(16) as pool:
        found = list(pool.map(lambda item: compare(client, item), changed.values()))
    matched |= {mark for mark, item in zip(changed, found, strict=True) if item.problem is None}
    MATCHED.write_text("".join(f"{mark}\n" for mark in sorted(matched)))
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
