"""silver와 gold를 만든 SQL의 버전. 테이블이 서버의 코드와 같은 SQL에서 나왔는지 대조할 때 쓴다."""

import hashlib
from pathlib import Path

from text_to_sql.config import SQL_DIR

BUILT = "main.built"
MARKER = "gold._version"


def sql_version(sql_dir: Path = SQL_DIR) -> str:
    """`sql/silver`와 `sql/gold`의 파일 이름과 내용으로 정해지는 값."""
    found = hashlib.sha256()
    for layer in ("silver", "gold"):
        for path in sorted((sql_dir / layer).glob("*.sql")):
            found.update(f"{layer}/{path.name}\0{path.read_text(encoding='utf-8')}\0".encode())
    return found.hexdigest()[:16]
