"""배포할 때 함께 싣는, gold 테이블만 담은 DB를 만든다.

    uv run python -m text_to_sql.export
"""

from pathlib import Path

import duckdb

from text_to_sql.config import DB_PATH, SERVED_DB_PATH


def export_gold(source: Path, target: Path) -> None:
    """`source`의 gold 테이블을 모두 옮긴 새 DB를 `target`에 둔다. 다 만든 뒤에 있던 파일과 바꾼다."""
    unfinished = target.with_suffix(".new")
    unfinished.unlink(missing_ok=True)
    with duckdb.connect(str(unfinished)) as con:
        con.execute(f"ATTACH '{source}' AS source (READ_ONLY)")
        con.execute("CREATE SCHEMA gold")
        tables = con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'source' AND schema_name = 'gold'"
        ).fetchall()
        for (table,) in tables:
            con.execute(f'CREATE TABLE gold."{table}" AS FROM source.gold."{table}"')
    unfinished.replace(target)


if __name__ == "__main__":
    export_gold(DB_PATH, SERVED_DB_PATH)
    print(f"{SERVED_DB_PATH}: {SERVED_DB_PATH.stat().st_size / 1_000_000:.0f}MB")
