"""시간 상한을 두고 SQL을 실행한다."""

import threading
from dataclasses import dataclass
from typing import Literal, Protocol

import duckdb

from text_to_sql.aggregate import DIALECT


class TooSlow(Exception):
    """정한 시간 안에 조회가 끝나지 않았다."""


class QueryFailed(Exception):
    """DB가 조회를 실행하지 못했다."""


class OverBudget(Exception):
    """조회량의 상한을 넘어 실행하지 않았다. `limit`은 조회 하나의 상한인지 하루의 상한인지다."""

    def __init__(self, limit: Literal["query", "daily"]) -> None:
        super().__init__(limit)
        self.limit = limit


class Database(Protocol):
    """서버가 답을 조회하는 DB. 실패는 `TooSlow`, `OverBudget`, `QueryFailed`로만 낸다."""

    @property
    def dialect(self) -> str: ...

    def fetch(self, sql: str, seconds: float) -> list[tuple[object, ...]]: ...


@dataclass(frozen=True)
class DuckDatabase:
    """`con`은 읽기 전용이고 `enable_external_access`를 끈 연결이어야 한다."""

    con: duckdb.DuckDBPyConnection
    dialect: str = DIALECT

    def fetch(self, sql: str, seconds: float) -> list[tuple[object, ...]]:
        try:
            with self.con.cursor() as cursor:
                return fetch_within(cursor, sql, seconds)
        except duckdb.InterruptException as error:
            raise TooSlow(f"{seconds:.0f}초를 넘김") from error
        except duckdb.Error as error:
            raise QueryFailed(str(error)) from error


def fetch_within(
    con: duckdb.DuckDBPyConnection, statement: str | duckdb.Statement, seconds: float
) -> list[tuple[object, ...]]:
    """결과의 모든 행. `seconds`를 넘기면 `duckdb.InterruptException`을 낸다."""
    timer = threading.Timer(seconds, con.interrupt)
    timer.start()
    try:
        return con.execute(statement).fetchall()
    finally:
        timer.cancel()
