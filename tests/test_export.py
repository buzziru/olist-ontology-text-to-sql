from pathlib import Path

import duckdb

from text_to_sql.config import DB_PATH
from text_to_sql.export import export_gold

TABLES = "SELECT table_name FROM duckdb_tables() WHERE database_name = '{}' AND schema_name = 'gold' ORDER BY 1"


def test_every_gold_table_is_copied_as_it_is(tmp_path: Path) -> None:
    target = tmp_path / "served.duckdb"
    target.write_text("앞서 만든 파일")
    export_gold(DB_PATH, target)
    with duckdb.connect() as con:
        con.execute(f"ATTACH '{DB_PATH}' AS made (READ_ONLY)")
        con.execute(f"ATTACH '{target}' AS served (READ_ONLY)")
        tables = con.execute(TABLES.format("made")).fetchall()
        assert tables and tables == con.execute(TABLES.format("served")).fetchall()
        for (table,) in tables:
            for one, other in (("made", "served"), ("served", "made")):
                rows = f"SELECT * FROM {one}.gold.{table} EXCEPT ALL SELECT * FROM {other}.gold.{table}"
                assert con.execute(f"SELECT count(*) FROM ({rows})").fetchall() == [(0,)], table
