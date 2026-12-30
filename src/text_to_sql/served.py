"""서버가 뜰 때 LLM에 알려 줄 차원의 값을 파일로 뽑는다. Docker 이미지를 만들기 전에 돌린다.

    uv run python -m text_to_sql.served
"""

import json

import duckdb

from text_to_sql.catalog import dimension_values
from text_to_sql.config import DB_PATH, VALUES_PATH
from text_to_sql.ontology import load_ontology

if __name__ == "__main__":
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        found = dimension_values(con, load_ontology())
    VALUES_PATH.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    print(f"{VALUES_PATH}: 차원 {len(found)}개")
