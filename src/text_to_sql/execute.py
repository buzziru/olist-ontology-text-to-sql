"""시간 상한을 두고 SQL을 실행한다."""

import threading

import duckdb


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
